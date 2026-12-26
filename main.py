"""
DisplayFlow — Main Entry Point
PySide6 + PySide6-Fluent-Widgets application orchestrating tray, flyout,
settings window, hotkeys, scheduler, app detection, watchdog, and debug mode.
"""

import argparse
import atexit
import ctypes
import gc
import sys
import threading
from pathlib import Path

if sys.platform == "win32":
    import winreg

# Ensure project directory is on path (for PyInstaller and direct running)
sys.path.insert(0, str(Path(__file__).parent))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

import activity_log
import autostart
import display
import i18n
from activity_log import ActivityLogger
from appdetect import AppDetector
from config import Config
from hotkeys import HotkeyManager
from power_monitor import (
    DisplayStateReconciler,
    PowerEventMonitor,
    is_foreground_fullscreen_window,
)
from profiles import ProfileManager
from scheduler import ScheduleManager
from tray import TrayApp, get_app_icon_path, render_app_icon
from ui.dialogs import FirstRunDialog, UpdateDialog
from ui.settings_window import SettingsWindow, apply_global_theme
from ui.tray_flyout import TrayFlyout
from ui.workers import HardwareDispatcher, LiveDisplayBus, run_async
from updater import check_for_update


def _run_watchdog(reconciler, stop_event):
    """Watchdog thread:
    - Detects fullscreen exit (HWND-only, ACE-safe) and reconciles brightness/colour temp.
    - Retries pending failed brightness writes and resets broken gamma ramps every 10s."""
    tick = 0
    was_fullscreen = False
    while not stop_event.is_set():
        stop_event.wait(2)
        if stop_event.is_set():
            break
        if display.is_debug_mode():
            continue
        tick += 1

        is_fs = is_foreground_fullscreen_window()
        if was_fullscreen and not is_fs:
            reconciler.schedule_reconcile(reason="fullscreen_exit")
        was_fullscreen = is_fs

        if tick % 5 == 0:
            if reconciler.is_pending_sync():
                reconciler.schedule_reconcile(reason="pending_retry", initial_delay_s=0.0)
            elif not display.check_gamma_ramp_intact():
                reconciler.schedule_reconcile(reason="gamma_watchdog", initial_delay_s=0.0)


def _parse_args(argv):
    parser = argparse.ArgumentParser(description="DisplayFlow")
    parser.add_argument(
        "--debug",
        "--dry-run",
        dest="debug",
        action="store_true",
        help="Run in debug mode (UI preview only, do not modify real monitors).",
    )
    parser.add_argument(
        "--show",
        dest="show",
        action="store_true",
        help="Open the main settings window on startup.",
    )
    args, qt_args = parser.parse_known_args(argv[1:])
    return args, [argv[0]] + qt_args


APP_USER_MODEL_ID = "Linexl.DisplayFlow"


def _configure_windows_app_identity():
    """Register process AppUserModelID and toast icon so Windows shows DisplayFlow instead of Python."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass
    try:
        icon_path = get_app_icon_path()
        reg_path = rf"Software\Classes\AppUserModelId\{APP_USER_MODEL_ID}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_path) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "DisplayFlow")
            if icon_path.exists():
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(icon_path))
    except OSError:
        pass


def main():
    args, qt_argv = _parse_args(sys.argv)

    # 1. Load config & language ("auto" resolves to OS system language on startup)
    config = Config()
    i18n.load_language(config.get("language", "auto"))
    logger = ActivityLogger(config)
    activity_log.set_logger(logger)

    # 2. Enable debug mode ONLY when launched with --debug / --dry-run CLI flag
    display.set_debug_mode(bool(args.debug))

    # 3. Detach Windows taskbar & toast identity from python.exe, then create Qt app
    _configure_windows_app_identity()
    app = QApplication(qt_argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("DisplayFlow")
    app.setApplicationDisplayName("DisplayFlow")
    app.setWindowIcon(render_app_icon())
    # Disable Windows tooltip fade animation so tooltips render crisply with no blank flash
    QApplication.setEffectEnabled(Qt.UI_AnimateTooltip, False)
    QApplication.setEffectEnabled(Qt.UI_FadeTooltip, False)

    # Apply saved Fluent theme (auto / light / dark)
    apply_global_theme(config.get("theme", "auto"))

    # 4. Core managers
    pm = ProfileManager(config)

    hk = HotkeyManager(pm, config)
    sm = ScheduleManager(pm, config)
    appdet = AppDetector(config, pm)
    watchdog_stop = threading.Event()
    live_bus = LiveDisplayBus()
    dispatcher = HardwareDispatcher(debounce_ms=40, source="flyout", config=config)

    # 5. Twinkle Tray style flyout & system tray
    flyout = TrayFlyout(pm, config, dispatcher=dispatcher, live_bus=live_bus)

    settings_holder = {"win": None}

    def on_settings_closed(closed_win):
        if settings_holder["win"] is closed_win:
            settings_holder["win"] = None
            QTimer.singleShot(250, gc.collect)

    def ensure_settings_window():
        win = settings_holder["win"]
        if win is None:
            win = build_settings_window()
        return win

    def show_settings():
        ensure_settings_window().show_window()

    def quit_app():
        # Hide UI immediately so closing never flashes a window
        flyout.hide()
        tray.stop()
        win = settings_holder["win"]
        if win is not None:
            win._force_quit = True
            win.hide()
            win.close()

        watchdog_stop.set()
        power_monitor.stop()
        reconciler.stop()
        appdet.stop()
        hk.stop()
        sm.stop()
        logger.stop()
        display.reset_colour_temperature()
        app.quit()

    tray = TrayApp(pm, config, flyout=flyout, on_settings=show_settings, on_quit=quit_app)
    flyout.settingsRequested.connect(show_settings)

    reconciler = DisplayStateReconciler(
        config,
        pm,
        sm,
        appdet,
        on_state_synced=lambda: tray.state_synced_signal.emit(),
    )
    power_monitor = PowerEventMonitor()
    power_monitor.wakeDetected.connect(
        lambda reason: reconciler.schedule_reconcile(reason=reason)
    )

    def apply_ambient_curve_now():
        t_ms = int(config.get("transition_ms", 400))
        target_k = sm.get_ambient_temp_now()
        if target_k is not None and not sm.is_ambient_paused():
            live_bus.emit_target(colour_temp=target_k, duration_ms=t_ms, origin="ambient")
        run_async(lambda: sm.apply_ambient_now(transition_ms=t_ms))

    def build_settings_window(pos=None, page_key=None, lang_toast=None):
        old_win = settings_holder["win"]
        new_win = SettingsWindow(
            config, pm, hk=hk, sm=sm, app_detector=appdet, live_bus=live_bus
        )
        new_win._on_profiles_changed = tray.refresh_profiles
        new_win._on_language_changed = on_language_changed
        new_win._on_ambient_toggled = lambda en, restore=True: (
            tray.ambient_changed_signal.emit(en, restore)
        )
        new_win._on_ambient_curve_applied = apply_ambient_curve_now
        new_win._on_quit_for_update = quit_app
        new_win._on_closed = on_settings_closed
        settings_holder["win"] = new_win

        if old_win is not None:
            if pos is not None:
                new_win.move(pos)
            if page_key == "general":
                new_win.switchTo(new_win.general_page)
            new_win.show()
            new_win.raise_()
            new_win.activateWindow()
            if lang_toast:
                new_win.show_info(lang_toast)
            # Close old window cleanly (WA_DeleteOnClose destroys it after hiding)
            old_win._force_quit = True
            old_win.hide()
            old_win.close()
        return new_win

    def on_language_changed(lang_name):
        tray.refresh_language()
        old_win = settings_holder["win"]
        pos = old_win.pos() if old_win is not None else None
        toast = i18n.t("general.language_applied", name=lang_name)
        build_settings_window(pos=pos, page_key="general", lang_toast=toast)

    # SettingsWindow is lazy-loaded on first open / --show / update prompt to keep startup fast & light

    # 6. Wire thread-safe callbacks from background engines
    def on_switch(profile_name):
        tray.update_tooltip(profile_name)

    def on_switch_start(profile_name, brightness, colour_temp, locked):
        t_ms = int(config.get("transition_ms", 400))
        live_bus.emit_profile(profile_name, locked)
        live_bus.emit_target(
            brightness=brightness,
            colour_temp=colour_temp,
            duration_ms=t_ms,
            origin="profile_switch",
        )

    def on_hk_dim_toggle(dimmed):
        tray.dim_changed_signal.emit(dimmed)
        b = display.get_cached_brightness()
        if b is not None:
            live_bus.emit_target(
                brightness=b,
                duration_ms=int(config.get("transition_ms", 400)),
                origin="dim",
            )

    pm.on_switch = on_switch
    pm.on_switch_start = on_switch_start
    pm.on_lock_change = lambda locked: tray.lock_changed_signal.emit(locked)
    pm.on_unlock = lambda: reconciler.schedule_reconcile(reason="unlock", initial_delay_s=0.0)
    pm.on_dim_change = lambda dimmed: tray.dim_changed_signal.emit(dimmed)
    pm.on_ambient_change = lambda amb: tray.ambient_changed_signal.emit(amb, False)
    pm.on_apply_failed = reconciler.mark_pending_sync
    hk.on_dim_toggle = on_hk_dim_toggle
    hk.on_ambient_toggle = lambda en: tray.ambient_changed_signal.emit(en, True)
    sm.set_ambient_pause_check(appdet.is_high_priority_active)
    sm.on_ambient_temp_applied = lambda k: live_bus.emit_target(
        colour_temp=int(k),
        duration_ms=int(config.get("transition_ms", 400)),
        origin="ambient",
    )
    appdet.on_high_priority_exit = (
        lambda fallback=None: reconciler.schedule_reconcile(
            reason="app_exit", fallback_profile=fallback
        )
    )
    appdet.on_ambient_override = lambda en: tray.ambient_synced_signal.emit(en)
    appdet.on_apply_failed = reconciler.mark_pending_sync

    # Sync tray/flyout changes back into SettingsWindow
    flyout.dimStateChanged.connect(lambda d: tray.dim_changed_signal.emit(d))
    flyout.lockStateChanged.connect(lambda l: tray.lock_changed_signal.emit(l))
    flyout.ambientStateChanged.connect(
        lambda amb, restore: tray.ambient_changed_signal.emit(amb, restore)
    )

    def on_ambient_changed_ui(en, restore_profile_colour=False):
        win = settings_holder["win"]
        if win is not None:
            win.sync_ambient_switch(en)
        t_ms = int(config.get("transition_ms", 400))
        if en:
            target_k = sm.get_ambient_temp_now()
            if target_k is not None and not sm.is_ambient_paused():
                live_bus.emit_target(
                    colour_temp=target_k, duration_ms=t_ms, origin="ambient"
                )
            run_async(lambda: sm.apply_ambient_now(transition_ms=t_ms))
        elif restore_profile_colour:
            active_name = pm.get_active()
            prof = config.get_profile(active_name) or {}
            target_k = int(prof.get("colour_temp", 6500))
            live_bus.emit_target(
                colour_temp=target_k, duration_ms=t_ms, origin="ambient_restore"
            )

            def restore_colour():
                ok = display.transition_colour_temperature(target_k, transition_ms=t_ms)
                if ok is None:
                    return
                detail = (
                    "debug"
                    if display.is_debug_mode()
                    else ("" if ok else "gamma_failed")
                )
                activity_log.log_event(
                    source="ambient",
                    rule=f"revert:{active_name}",
                    profile=active_name,
                    colour_temp=target_k,
                    status="success" if ok else "failed",
                    detail=detail,
                )

            run_async(restore_colour)

    def on_state_synced_ui():
        b = display.get_cached_brightness()
        k = int(display.get_colour_temperature())
        live_bus.emit_target(
            brightness=b,
            colour_temp=k,
            duration_ms=int(config.get("transition_ms", 400)),
            origin="reconcile",
        )
        win = settings_holder["win"]
        if win is not None:
            win.displays_page.update_quick_state(skip_sliders=True)

    def on_profile_switched_ui(_name):
        win = settings_holder["win"]
        if win is not None:
            win.profiles_page.update_apply_button_state()
            win.displays_page.update_quick_state(skip_sliders=True)

    tray.ambient_changed_signal.connect(on_ambient_changed_ui)
    tray.ambient_synced_signal.connect(
        lambda en: settings_holder["win"].sync_ambient_switch(en)
        if settings_holder["win"] is not None
        else None
    )
    tray.lock_changed_signal.connect(
        lambda locked: (
            live_bus.emit_profile(pm.get_active(), locked),
            settings_holder["win"].displays_page.update_quick_state(skip_sliders=True)
            if settings_holder["win"] is not None
            else None,
        )
    )
    tray.dim_changed_signal.connect(
        lambda _: settings_holder["win"].displays_page.update_quick_state(skip_sliders=True)
        if settings_holder["win"] is not None
        else None
    )
    tray.profile_switched_signal.connect(on_profile_switched_ui)
    tray.state_synced_signal.connect(on_state_synced_ui)

    def on_update_found(version, url, installer_url):
        if version and url:
            tray.notify_signal.emit(
                i18n.t("update.tray_title"),
                i18n.t("update.tray_message", version=version),
            )
            win = ensure_settings_window()
            if not win.isVisible():
                win.show_window()
            dlg = UpdateDialog(
                version,
                url,
                installer_url=installer_url or None,
                on_quit_for_update=quit_app,
                parent=win,
            )
            dlg.exec()

    tray.update_available_signal.connect(on_update_found)

    # 7. Start tray & background services
    tray.start()
    hk.start()
    sm.start()
    appdet.start()
    power_monitor.start()

    watchdog = threading.Thread(target=_run_watchdog, args=(reconciler, watchdog_stop), daemon=True)
    watchdog.start()

    run_async(lambda: autostart.sync_autostart(config))

    # 8. Reconcile startup state from existing rules (starts unlocked)
    config.set("profile_lock", False)
    reconciler.schedule_reconcile(reason="startup")

    # Open main window on first run or installer relaunch (--show); normal autostart stays in tray
    if args.show or not config.get("first_run_complete", False):
        QTimer.singleShot(150, show_settings)

    # Safety net: reset gamma on exit (no-op in debug mode)
    atexit.register(display.reset_colour_temperature)

    # 9. First-run check dialog (delayed slightly so tray is visible first)
    if not config.get("first_run_complete", False):
        def show_first_run():
            dlg = FirstRunDialog(config, ensure_settings_window())
            dlg.exec()

        QTimer.singleShot(500, show_first_run)

    # 10. Check for updates via thread-safe signal
    check_for_update(
        lambda version, url, installer_url=None: tray.update_available_signal.emit(
            version, url, installer_url or ""
        )
        if (version and url)
        else None
    )

    # 11. Run Qt event loop
    exit_code = app.exec()

    # Final cleanup
    watchdog_stop.set()
    power_monitor.stop()
    reconciler.stop()
    appdet.stop()
    hk.stop()
    sm.stop()
    logger.stop()
    display.reset_colour_temperature()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
