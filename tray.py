"""
DisplayPal — Fluent System Tray
QSystemTrayIcon + qfluentwidgets SystemTrayMenu with Twinkle Tray style left-click flyout.
"""

from pathlib import Path
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QSystemTrayIcon
from qfluentwidgets import Action, FluentIcon as FIF, RoundMenu, SystemTrayMenu
import display
from i18n import t, t_profile
from ui.fluent_components import safe_icon
from ui.workers import run_async


# Profile icon colours (R, G, B)
PROFILE_COLOURS = {
    "Work": (80, 140, 255),    # Blue
    "Code": (255, 180, 50),    # Amber
    "Game": (50, 200, 80),     # Green
    "Cinema": (180, 60, 180),  # Purple
}
DEFAULT_COLOUR = (100, 180, 255)
LOCK_COLOUR = (220, 50, 50)
DEBUG_COLOUR = (255, 185, 0)


def _render_tray_icon(colour, size=64, locked=False, debug_mode=False):
    """Render a crisp HiDPI tray icon with coloured ring, logo, and status dots."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)

    margin = size // 16
    ring_width = max(3, size // 10)

    # Outer coloured ring
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(*colour))
    painter.drawEllipse(margin, margin, size - margin * 2, size - margin * 2)

    # Dark inner circle
    inner_margin = margin + ring_width
    painter.setBrush(QColor(20, 25, 35))
    painter.drawEllipse(
        inner_margin,
        inner_margin,
        size - inner_margin * 2,
        size - inner_margin * 2,
    )

    # MouseWheel logo in center
    logo_path = Path(__file__).parent / "assets" / "mousewheel_logo.png"
    if logo_path.exists():
        logo = QPixmap(str(logo_path))
        if not logo.isNull():
            logo_size = int(size * 0.6)
            scaled = logo.scaled(
                logo_size, logo_size, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            lx = (size - scaled.width()) // 2
            ly = (size - scaled.height()) // 2
            painter.drawPixmap(lx, ly, scaled)

    # Lock indicator (red dot, bottom-right)
    if locked:
        d = int(size * 0.28)
        x = size - margin - d
        y = size - margin - d
        painter.setBrush(QColor(*LOCK_COLOUR))
        painter.setPen(QPen(QColor(255, 255, 255, 220), max(1, size // 32)))
        painter.drawEllipse(x, y, d, d)

    # Debug mode indicator (amber dot, top-right)
    if debug_mode:
        d = int(size * 0.26)
        x = size - margin - d
        y = margin
        painter.setBrush(QColor(*DEBUG_COLOUR))
        painter.setPen(QPen(QColor(20, 20, 20, 220), max(1, size // 32)))
        painter.drawEllipse(x, y, d, d)

    painter.end()
    return QIcon(pixmap)


class TrayApp(QObject):
    """Fluent system tray controller with thread-safe signals for background threads."""

    profile_switched_signal = Signal(str)
    lock_changed_signal = Signal(bool)
    notify_signal = Signal(str, str)
    update_available_signal = Signal(str, str)

    def __init__(self, profile_manager, config, flyout=None, on_settings=None, on_quit=None, parent=None):
        super().__init__(parent)
        self.pm = profile_manager
        self.config = config
        self.flyout = flyout
        self._on_settings = on_settings
        self._on_quit = on_quit

        self._tray = QSystemTrayIcon(self)
        self._icon_cache = {}
        self._cached_display_info = []  # list of (dev_name, dev_desc, cur_res, native_res, avail_res)
        self._menu = None

        self.profile_switched_signal.connect(self._handle_profile_switched)
        self.lock_changed_signal.connect(self._handle_lock_changed)
        self.notify_signal.connect(self._handle_notify)

        self._tray.activated.connect(self._on_activated)

    def start(self):
        """Show tray icon and warm up display resolution cache asynchronously."""
        self._update_icon()
        self._tray.show()
        self.refresh_displays_async()

    def stop(self):
        """Hide tray icon immediately (avoids ghost icons on exit)."""
        self._tray.hide()

    def refresh_profiles(self):
        """Called when profiles are added/removed/renamed."""
        self._icon_cache.clear()
        self._update_icon()
        if self.flyout:
            self.flyout.refresh_state()

    def refresh_language(self):
        """Refresh tooltip and flyout labels after a live language change."""
        self._update_icon()
        if self.flyout:
            self.flyout.refresh_state()

    def refresh_debug_state(self):
        """Refresh icon badge, tooltip, and flyout after debug mode toggles."""
        self._icon_cache.clear()
        self._update_icon()
        self.refresh_displays_async()
        if self.flyout:
            self.flyout.refresh_state()
            self.flyout.refresh_monitors_async()

    def refresh_displays_async(self, notify=False):
        """Refresh cached displays & resolutions off the UI thread."""
        def collect():
            devices = display.get_active_display_devices()
            result = []
            for dev_name, dev_desc in devices:
                cur = display.get_resolution(dev_name)
                native = display.get_native_resolution(dev_name)
                avail = display.get_available_resolutions(dev_name, min_height=720)
                result.append((dev_name, dev_desc, cur, native, avail))
            monitors = display.refresh_monitors()
            return result, monitors

        def on_done(payload):
            if payload is None:
                return
            res_info, monitors = payload
            self._cached_display_info = res_info
            if self.flyout:
                self.flyout._apply_monitor_snapshot(monitors)
            if notify:
                self.notify_signal.emit(t("app.name"), t("tray.monitors_refreshed"))

        run_async(collect, on_result=on_done)

    def update_tooltip(self, profile_name):
        """Thread-safe entrypoint invoked from ProfileManager.on_switch."""
        self.profile_switched_signal.emit(profile_name)

    def _get_icon(self, profile_name):
        locked = self.pm.is_locked()
        debug_on = display.is_debug_mode()
        key = (profile_name, locked, debug_on)
        if key not in self._icon_cache:
            colour = PROFILE_COLOURS.get(profile_name, DEFAULT_COLOUR)
            self._icon_cache[key] = _render_tray_icon(
                colour, size=64, locked=locked, debug_mode=debug_on
            )
        return self._icon_cache[key]

    def _build_title(self, profile_name):
        flags = []
        if self.pm.is_locked():
            flags.append(t("general.locked"))
        if display.is_debug_mode():
            flags.append("DEBUG")
        suffix = f" [{' | '.join(flags)}]" if flags else ""
        return f"{t('app.name')} - {t_profile(profile_name)}{suffix}"

    def _update_icon(self):
        active = self.pm.get_active()
        self._tray.setIcon(self._get_icon(active))
        self._tray.setToolTip(self._build_title(active))

    def _handle_profile_switched(self, profile_name):
        self._update_icon()
        if self.flyout:
            self.flyout.refresh_state()
        if self.config.get("notifications_enabled", True):
            self._tray.showMessage(
                t("app.name"),
                t("first_run.notification_switch", name=t_profile(profile_name)),
                QSystemTrayIcon.Information,
                2500,
            )

    def _handle_lock_changed(self, _locked):
        self._update_icon()
        if self.flyout:
            self.flyout.refresh_state()

    def _handle_notify(self, title, message):
        self._tray.showMessage(title, message, QSystemTrayIcon.Information, 3000)

    def _on_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.flyout:
                self.flyout.toggle_popup(self._tray.geometry())
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            if self._on_settings:
                self._on_settings()
        elif reason == QSystemTrayIcon.ActivationReason.Context:
            self._show_context_menu()

    def _show_context_menu(self):
        menu = SystemTrayMenu(title="")
        menu.setObjectName("trayContextMenu")

        # Profiles submenu
        active = self.pm.get_active()
        profiles_menu = RoundMenu(t("tray.profiles"), menu)
        profiles_menu.setIcon(safe_icon("PALETTE", FIF.HOME))
        for name in self.pm.get_profile_names():
            label = f"●  {t_profile(name)}" if name == active else f"    {t_profile(name)}"
            act = Action(label, profiles_menu)
            act.triggered.connect(lambda checked=False, n=name: run_async(lambda: self.pm.switch(n, force=True)))
            profiles_menu.addAction(act)
        menu.addMenu(profiles_menu)

        # Ambient toggle
        ambient_on = bool(self.config.get("ambient_mode", False))
        ambient_label = f"✓  {t('tray.ambient')}" if ambient_on else t("tray.ambient")
        ambient_act = Action(safe_icon("BRIGHTNESS", FIF.BRIGHTNESS), ambient_label, menu)
        ambient_act.triggered.connect(self._on_ambient_click)
        menu.addAction(ambient_act)

        # Brightness submenu
        b_menu = RoundMenu(t("tray.brightness"), menu)
        b_menu.setIcon(safe_icon("BRIGHTNESS", FIF.BRIGHTNESS))
        for key, delta in (
            ("nudge.brightness_up_coarse", 15),
            ("nudge.brightness_up_fine", 5),
            ("nudge.brightness_down_fine", -5),
            ("nudge.brightness_down_coarse", -15),
        ):
            act = Action(t(key), b_menu)
            act.triggered.connect(lambda checked=False, d=delta: self._nudge_brightness(d))
            b_menu.addAction(act)
        menu.addMenu(b_menu)

        # Colour temp submenu
        c_menu = RoundMenu(t("tray.colour_temp"), menu)
        c_menu.setIcon(safe_icon("CONSTRACT", FIF.CONSTRACT))
        for key, delta in (
            ("nudge.colour_warmer_coarse", -500),
            ("nudge.colour_warmer_fine", -200),
            ("nudge.colour_cooler_fine", 200),
            ("nudge.colour_cooler_coarse", 500),
        ):
            act = Action(t(key), c_menu)
            act.triggered.connect(lambda checked=False, d=delta: self._nudge_colour(d))
            c_menu.addAction(act)
        menu.addMenu(c_menu)

        # Resolution submenu (from cached data so menu opens instantaneously)
        if self._cached_display_info:
            res_menu = RoundMenu(t("tray.resolution"), menu)
            res_menu.setIcon(safe_icon("DESKTOP", FIF.VIDEO))
            if len(self._cached_display_info) == 1:
                dev_name, _desc, cur, native, avail = self._cached_display_info[0]
                self._populate_resolution_menu(res_menu, dev_name, cur, native, avail)
            else:
                for dev_name, dev_desc, cur, native, avail in self._cached_display_info:
                    sub_title = dev_desc or dev_name
                    if cur:
                        sub_title += f" ({cur[0]}x{cur[1]})"
                    sub = RoundMenu(sub_title, res_menu)
                    self._populate_resolution_menu(sub, dev_name, cur, native, avail)
                    res_menu.addMenu(sub)
            menu.addMenu(res_menu)

        menu.addSeparator()

        # Panic & Lock
        panic_act = Action(safe_icon("SPEED_HIGH", FIF.HOME), t("tray.panic"), menu)
        panic_act.triggered.connect(lambda: run_async(lambda: self.pm.switch("Work", force=True)))
        menu.addAction(panic_act)

        lock_text = t("tray.unlock_profile") if self.pm.is_locked() else t("tray.lock_profile")
        lock_icon = safe_icon("UNLOCK", FIF.PIN) if self.pm.is_locked() else safe_icon("LOCK", FIF.PIN)
        lock_act = Action(lock_icon, lock_text, menu)
        lock_act.triggered.connect(self._on_lock_click)
        menu.addAction(lock_act)

        menu.addSeparator()

        # Refresh displays + Settings (matches Twinkle Tray screenshot 1)
        refresh_act = Action(safe_icon("SYNC", FIF.SYNC), t("tray.refresh_monitors"), menu)
        refresh_act.triggered.connect(lambda: self.refresh_displays_async(notify=True))
        menu.addAction(refresh_act)

        settings_act = Action(safe_icon("SETTING", FIF.SETTING), t("tray.settings"), menu)
        settings_act.triggered.connect(lambda: self._on_settings() if self._on_settings else None)
        menu.addAction(settings_act)

        menu.addSeparator()

        quit_act = Action(safe_icon("POWER_BUTTON", FIF.CLOSE), t("tray.quit"), menu)
        quit_act.triggered.connect(lambda: self._on_quit() if self._on_quit else None)
        menu.addAction(quit_act)

        self._menu = menu
        from PySide6.QtGui import QCursor
        menu.exec(QCursor.pos())

    def _populate_resolution_menu(self, menu, device_name, cur_res, native_res, avail_res):
        for w, h in avail_res:
            label = f"{w} x {h}"
            if native_res and (w, h) == native_res:
                label += t("tray.recommended")
            if cur_res == (w, h):
                label = f"●  {label}"
            act = Action(label, menu)
            act.triggered.connect(
                lambda checked=False, rw=w, rh=h, dn=device_name: self._set_resolution_async(rw, rh, dn)
            )
            menu.addAction(act)

    def _set_resolution_async(self, width, height, device_name):
        def do_set():
            ok = display.set_resolution(width, height, device_name)
            return ok

        run_async(do_set, on_result=lambda ok: self.refresh_displays_async() if ok else None)

    def _nudge_brightness(self, delta):
        def do_nudge():
            return display.nudge_brightness(delta)

        def on_done(val):
            if val is not None:
                active = self.pm.get_active()
                self._tray.setToolTip(
                    t("tray.tooltip_brightness", profile=t_profile(active), brightness=val)
                )
                if self.flyout:
                    self.flyout.refresh_monitors_async()

        run_async(do_nudge, on_result=on_done)

    def _nudge_colour(self, delta):
        def do_nudge():
            return display.nudge_colour_temperature(delta)

        def on_done(val):
            if val is not None:
                active = self.pm.get_active()
                self._tray.setToolTip(
                    t("tray.tooltip_colour_temp", profile=t_profile(active), kelvin=val)
                )
                if self.flyout:
                    self.flyout.refresh_state()

        run_async(do_nudge, on_result=on_done)

    def _on_ambient_click(self):
        current = self.config.get("ambient_mode", False)
        self.config.set("ambient_mode", not current)
        if not current:
            self.config.set("profile_lock", False)
            self._update_icon()

    def _on_lock_click(self):
        self.pm.toggle_lock()
        self._update_icon()
        if self.flyout:
            self.flyout.refresh_state()
