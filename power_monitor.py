"""
DisplayFlow — Power Event Monitor & Display State Reconciler
Listens for Windows display-on and sleep/hibernate resume events, calculates
the expected display state from existing rules (app-aware, lock, schedule,
ambient mode), and reconciles any hardware mismatch with progressive DDC/CI
handshake retries.
"""

import ctypes
import ctypes.wintypes as wt
import sys
import threading

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget

import activity_log
import display


# Win32 power broadcast constants
WM_POWERBROADCAST = 0x0218
PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_POWERSETTINGCHANGE = 0x8013
DEVICE_NOTIFY_WINDOW_HANDLE = 0x00000000


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _POWERBROADCAST_SETTING(ctypes.Structure):
    _fields_ = [
        ("PowerSetting", _GUID),
        ("DataLength", wt.DWORD),
        ("Data", ctypes.c_ubyte * 1),
    ]


# {6FE69556-704A-47A0-8F24-C28D936FDA47}
_GUID_CONSOLE_DISPLAY_STATE = _GUID(
    0x6FE69556,
    0x704A,
    0x47A0,
    (ctypes.c_ubyte * 8)(0x8F, 0x24, 0xC2, 0x8D, 0x93, 0x6F, 0xDA, 0x47),
)


def _guids_equal(a, b):
    return (
        a.Data1 == b.Data1
        and a.Data2 == b.Data2
        and a.Data3 == b.Data3
        and bytes(a.Data4) == bytes(b.Data4)
    )


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", wt.RECT),
        ("rcWork", wt.RECT),
        ("dwFlags", wt.DWORD),
    ]


_IGNORED_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
_WIN_USER32 = ctypes.WinDLL("user32", use_last_error=True) if sys.platform == "win32" else None


def is_foreground_fullscreen_window():
    """Return True if the foreground window covers the entire monitor without a caption bar.
    Uses pure HWND calls (no OpenProcess), safe with anti-cheat protected games."""
    if _WIN_USER32 is None:
        return False
    try:
        user32 = _WIN_USER32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False

        cls_buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls_buf, 64)
        if cls_buf.value in _IGNORED_SHELL_CLASSES:
            return False

        rect = wt.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False

        monitor = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(mi)):
            return False

        screen = mi.rcMonitor
        covers = (
            rect.left <= screen.left
            and rect.top <= screen.top
            and rect.right >= screen.right
            and rect.bottom >= screen.bottom
        )
        if not covers:
            return False

        gwl_style = -16
        ws_caption = 0x00C00000
        style = user32.GetWindowLongW(hwnd, gwl_style)
        return not (style & ws_caption)
    except Exception:
        return False


class PowerEventMonitor(QWidget):
    """Hidden Win32 message receiver emitting wakeDetected on display-on or sleep resume."""

    wakeDetected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._reg_handle = None
        self._last_display_state = None
        self._user32 = _WIN_USER32
        if self._user32 is not None:
            self._user32.RegisterPowerSettingNotification.argtypes = [
                wt.HANDLE,
                ctypes.POINTER(_GUID),
                wt.DWORD,
            ]
            self._user32.RegisterPowerSettingNotification.restype = wt.HANDLE
            self._user32.UnregisterPowerSettingNotification.argtypes = [wt.HANDLE]
            self._user32.UnregisterPowerSettingNotification.restype = wt.BOOL

    def start(self):
        """Register for GUID_CONSOLE_DISPLAY_STATE notifications without showing the widget."""
        if sys.platform != "win32" or self._reg_handle is not None or self._user32 is None:
            return
        hwnd = int(self.winId())
        handle = self._user32.RegisterPowerSettingNotification(
            hwnd,
            ctypes.byref(_GUID_CONSOLE_DISPLAY_STATE),
            DEVICE_NOTIFY_WINDOW_HANDLE,
        )
        if handle:
            self._reg_handle = handle

    def stop(self):
        """Unregister power notifications cleanly."""
        if self._reg_handle is not None and self._user32 is not None:
            try:
                self._user32.UnregisterPowerSettingNotification(self._reg_handle)
            except Exception:
                pass
            self._reg_handle = None

    def nativeEvent(self, eventType, message):
        if sys.platform == "win32" and eventType in (
            b"windows_generic_MSG",
            b"windows_dispatcher_MSG",
        ):
            try:
                msg = wt.MSG.from_address(int(message))
                if msg.message == WM_POWERBROADCAST:
                    if msg.wParam in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
                        self.wakeDetected.emit("sleep_resume")
                    elif msg.wParam == PBT_POWERSETTINGCHANGE and msg.lParam:
                        pbs = _POWERBROADCAST_SETTING.from_address(msg.lParam)
                        if _guids_equal(pbs.PowerSetting, _GUID_CONSOLE_DISPLAY_STATE):
                            if pbs.DataLength >= 4:
                                state = ctypes.c_uint32.from_address(
                                    msg.lParam + _POWERBROADCAST_SETTING.Data.offset
                                ).value
                            else:
                                state = pbs.Data[0]
                            prev = self._last_display_state
                            self._last_display_state = state
                            # 0=Off, 1=On, 2=Dimmed; ignore initial notification (prev is None)
                            if prev in (0, 2) and state == 1:
                                self.wakeDetected.emit("display_on")
            except Exception:
                pass
        return super().nativeEvent(eventType, message)


class DisplayStateReconciler:
    """Computes expected display state from existing rules and reconciles mismatches
    with progressive DDC/CI handshake retries (cancelling stale in-flight attempts)."""

    DEFAULT_RETRY_DELAYS = (0.0, 1.5, 2.5, 4.0, 5.0)

    def __init__(self, config, pm, sm, appdet, on_state_synced=None, retry_delays=None):
        self.config = config
        self.pm = pm
        self.sm = sm
        self.appdet = appdet
        self.on_state_synced = on_state_synced
        self._retry_delays = (
            tuple(retry_delays) if retry_delays is not None else self.DEFAULT_RETRY_DELAYS
        )
        self._stop_event = threading.Event()
        self._pending_sync = threading.Event()
        self._running_worker = threading.Event()
        self._lock = threading.Lock()
        self._active_cancel = None

    def mark_pending_sync(self):
        """Flag that a hardware brightness/profile write failed and should be retried."""
        self._pending_sync.set()

    def is_pending_sync(self):
        """Return True if a previous hardware write failed and awaits retry."""
        return self._pending_sync.is_set()

    def is_reconciling(self):
        """Return True while a reconciliation worker is currently executing."""
        return self._running_worker.is_set()

    def compute_expected_state(self, now=None, fallback_profile=None):
        """Calculate what profile, brightness, colour temp, and refresh rate should apply now.
        If `fallback_profile` is supplied (e.g., exiting a game rule), it is used when no
        schedule rule applies or when locked, instead of staying stuck on the game profile."""
        if self.appdet:
            if hasattr(self.appdet, "get_expected_match"):
                prio, app_prof, app_exe = self.appdet.get_expected_match()
            else:
                prio, app_prof = self.appdet.get_expected_profile()
                app_exe = None
        else:
            prio, app_prof, app_exe = 0, None, None
        locked = bool(self.config.get("profile_lock", False))
        pause_ambient = False
        valid_fallback = (
            fallback_profile
            if (fallback_profile and self.config.get_profile(fallback_profile) is not None)
            else None
        )

        if prio > 0 and app_prof and self.config.get_profile(app_prof) is not None:
            desired_profile = app_prof
            pause_ambient = True
            if app_exe:
                from appdetect import format_app_rule
                matched_rule = format_app_rule(prio, app_exe, desired_profile)
            else:
                matched_rule = f"app_aware:{desired_profile}"
        elif locked:
            desired_profile = valid_fallback or self.config.get_active_profile()
            matched_rule = f"locked:{desired_profile}"
        else:
            if self.sm and hasattr(self.sm, "get_scheduled_rule_now"):
                sched_prof, sched_rule = self.sm.get_scheduled_rule_now(now=now)
            elif self.sm:
                sched_prof, sched_rule = self.sm.get_scheduled_profile_now(now=now), None
            else:
                sched_prof, sched_rule = None, None
            if sched_prof:
                desired_profile = sched_prof
                matched_rule = sched_rule or f"schedule:{desired_profile}"
            elif valid_fallback:
                desired_profile = valid_fallback
                matched_rule = f"fallback:{desired_profile}"
            else:
                desired_profile = self.config.get_active_profile()
                matched_rule = f"current:{desired_profile}"

        profile = self.config.get_profile(desired_profile)
        if profile is None:
            desired_profile = self.config.get_active_profile()
            profile = self.config.get_profile(desired_profile) or {}

        profile_changed = desired_profile != self.pm.get_active()
        keep_dim = bool(display.is_dimmed() and not profile_changed)
        target_brightness = (
            display.QUICK_DIM_LEVEL if keep_dim else int(profile.get("brightness", 70))
        )

        ambient_active = bool(
            self.config.get("ambient_mode", False) and not pause_ambient
        )
        ambient_k = (
            self.sm.get_ambient_temp_now(now=now)
            if (ambient_active and self.sm)
            else None
        )
        target_colour = (
            int(ambient_k) if ambient_k is not None else int(profile.get("colour_temp", 6500))
        )

        if ambient_k is not None:
            matched_rule = f"{matched_rule}+ambient"
        if keep_dim:
            matched_rule = f"{matched_rule}+dim"

        rr = int(profile.get("refresh_rate", 0) or 0)
        target_rate = rr if rr > 0 else display.get_max_refresh_rate()

        return {
            "profile": desired_profile,
            "brightness": target_brightness,
            "colour_temp": target_colour,
            "refresh_rate": target_rate,
            "pause_ambient": pause_ambient,
            "keep_dim": keep_dim,
            "matched_rule": matched_rule,
        }

    def schedule_reconcile(self, reason="wake", initial_delay_s=None, fallback_profile=None):
        """Cancel any in-flight reconciliation and launch a fresh one on a daemon thread.
        Periodic watchdog triggers skip if a reconciliation worker is already running."""
        if self._stop_event.is_set():
            return
        if reason in ("gamma_watchdog", "pending_retry") and self.is_reconciling():
            return
        if initial_delay_s is None:
            if display.is_debug_mode():
                initial_delay_s = 0.0
            elif reason in ("display_on", "sleep_resume"):
                initial_delay_s = 2.0
            elif reason == "fullscreen_exit":
                initial_delay_s = 1.0
            elif reason in ("startup", "app_exit"):
                initial_delay_s = 0.5
            else:
                initial_delay_s = 0.0

        cancel_event = threading.Event()
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
            self._active_cancel = cancel_event

        threading.Thread(
            target=self._reconcile_worker,
            args=(reason, float(initial_delay_s), cancel_event, fallback_profile),
            daemon=True,
        ).start()

    def _wait_interruptible(self, seconds, cancel_event):
        """Wait for up to `seconds`, returning False if stopped or superseded."""
        if seconds <= 0:
            return not (self._stop_event.is_set() or cancel_event.is_set())
        remaining = float(seconds)
        while remaining > 0:
            if self._stop_event.is_set() or cancel_event.is_set():
                return False
            step = min(0.1, remaining)
            cancel_event.wait(step)
            remaining -= step
        return not (self._stop_event.is_set() or cancel_event.is_set())

    def _reconcile_worker(self, reason, initial_delay_s, cancel_event, fallback_profile=None):
        self._running_worker.set()
        try:
            if not self._wait_interruptible(initial_delay_s, cancel_event):
                return

            delays = (0.0,) if display.is_debug_mode() else self._retry_delays
            last_idx = len(delays) - 1
            brightness_ok = False

            for idx, delay in enumerate(delays):
                if delay > 0 and not self._wait_interruptible(delay, cancel_event):
                    return
                if self._stop_event.is_set() or cancel_event.is_set():
                    return

                expected = self.compute_expected_state(fallback_profile=fallback_profile)
                any_change = False
                colour_ok = True
                colour_applied = False
                brightness_applied = False

                # 1. Reconcile colour temperature (gamma ramp) if drifted or reset
                t_ms = (
                    int(self.config.get("transition_ms", 400))
                    if reason in ("app_exit", "unlock")
                    else 0
                )
                if (
                    abs(display.get_colour_temperature() - expected["colour_temp"]) >= 50
                    or not display.check_gamma_ramp_intact()
                ):
                    c_res = display.transition_colour_temperature(
                        expected["colour_temp"], transition_ms=t_ms
                    )
                    if c_res is None:
                        return
                    colour_ok = bool(c_res)
                    colour_applied = True
                    any_change = True

                # 2. Reconcile refresh rate if mismatched
                target_rate = expected["refresh_rate"]
                if target_rate and target_rate > 0 and display.get_refresh_rate() != target_rate:
                    display.set_refresh_rate(target_rate)

                # 3. Refresh monitors to drop stale pre-sleep handles & check DDC/CI readiness
                mon = display.refresh_monitors()
                ddc_ready = mon is not None and mon.get("brightness") is not None

                if ddc_ready:
                    actual_b = int(mon["brightness"])
                    if abs(actual_b - expected["brightness"]) > 1:
                        any_change = True
                        brightness_applied = True
                        write_ok = display.transition_brightness(
                            expected["brightness"], transition_ms=t_ms
                        )
                        if write_ok is None:
                            return
                        if not write_ok:
                            if idx < last_idx:
                                continue
                        else:
                            brightness_ok = True
                    else:
                        brightness_ok = True
                elif idx < last_idx:
                    # Monitor DDC/CI handshake not ready yet; retry after next backoff delay
                    continue

                if self._stop_event.is_set() or cancel_event.is_set():
                    return

                if brightness_ok:
                    self._pending_sync.clear()
                else:
                    self._pending_sync.set()

                # 4. Sync active profile / dim state and notify UI cleanly
                profile_changed = self.pm.get_active() != expected["profile"]
                if profile_changed:
                    any_change = True
                    if display.is_dimmed() and not expected["keep_dim"]:
                        display.clear_dim_state()
                        if self.pm.on_dim_change:
                            try:
                                self.pm.on_dim_change(False)
                            except Exception:
                                pass
                    self.config.set_active_profile(expected["profile"])
                    if self.pm.on_switch:
                        try:
                            self.pm.on_switch(expected["profile"])
                        except Exception:
                            pass
                if self.on_state_synced:
                    try:
                        self.on_state_synced()
                    except Exception:
                        pass

                overall_ok = bool(brightness_ok and colour_ok)
                if any_change or not overall_ok:
                    detail = (
                        "debug"
                        if display.is_debug_mode()
                        else (
                            ""
                            if overall_ok
                            else ("ddc_not_ready" if not ddc_ready else "ddc_write_failed")
                        )
                    )
                    colour_only = (
                        reason == "gamma_watchdog"
                        and colour_applied
                        and not brightness_applied
                        and not profile_changed
                        and overall_ok
                    )
                    activity_log.log_event(
                        source=reason,
                        rule=expected.get("matched_rule", ""),
                        profile=expected["profile"],
                        brightness=None if colour_only else expected["brightness"],
                        colour_temp=expected["colour_temp"],
                        status="success" if overall_ok else "failed",
                        detail=detail,
                    )
                return
        finally:
            with self._lock:
                if self._active_cancel is cancel_event:
                    self._running_worker.clear()

    def stop(self):
        """Abort any active reconciliation and prevent new runs."""
        self._stop_event.set()
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
                self._active_cancel = None
