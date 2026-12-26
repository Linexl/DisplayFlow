"""
DisplayFlow — Fluent System Tray
QSystemTrayIcon + qfluentwidgets SystemTrayMenu with Twinkle Tray style left-click flyout.
"""

import sys
from pathlib import Path
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QSystemTrayIcon
from qfluentwidgets import Action, FluentIcon as FIF, RoundMenu, SystemTrayMenu, Theme
import display
from i18n import t, t_profile
from ui.fluent_components import NotificationToast
from ui.workers import run_async

try:
    from PySide6.QtSvg import QSvgRenderer
    _HAS_SVG = True
except ImportError:
    _HAS_SVG = False


AMBIENT_COLOUR = (255, 175, 0)   # Top-right amber dot: Ambient Mode
DIM_COLOUR = (68, 72, 80)        # Bottom-left dark gray dot: Quick Dim
LOCK_COLOUR = (225, 60, 60)      # Bottom-right red dot: Profile Lock


def _render_brightness_svg(painter, target_rect):
    """Render qfluentwidgets' exact white Brightness sun SVG crisply into target_rect."""
    if _HAS_SVG:
        renderer = QSvgRenderer(FIF.BRIGHTNESS.path(Theme.DARK))
        if renderer.isValid():
            renderer.render(painter, target_rect)
            return
    pm = FIF.BRIGHTNESS.icon(Theme.DARK).pixmap(int(target_rect.width()), int(target_rect.height()))
    painter.drawPixmap(target_rect.toRect(), pm)


def _render_tray_pixmap(size=64, ambient=False, dimmed=False, locked=False):
    """Render a crisp transparent-background Fluent white sun tray icon pixmap
    with corner status dots mapped to Ambient, Quick Dim, and Lock modes."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)

    _render_brightness_svg(painter, QRectF(0, 0, size, size))

    d = max(4.5, size * 0.24)
    r = d / 2.0
    pad = 0.5
    outline = QPen(QColor(0, 0, 0, 160), max(0.8, size * 0.03))

    def _draw_dot(cx, cy, rgb, pen=None):
        painter.setPen(outline if pen is None else pen)
        painter.setBrush(QColor(*rgb))
        painter.drawEllipse(QPointF(cx, cy), r, r)

    # Top-right amber dot: Ambient Mode
    if ambient:
        _draw_dot(size - r - pad, r + pad, AMBIENT_COLOUR)

    # Bottom-left dark gray dot: Quick Dim (light rim for visibility on dark taskbars)
    if dimmed:
        light_outline = QPen(QColor(240, 240, 240, 220), max(1.0, size * 0.045))
        _draw_dot(r + pad, size - r - pad, DIM_COLOUR, pen=light_outline)

    # Bottom-right red dot: Profile Lock
    if locked:
        _draw_dot(size - r - pad, size - r - pad, LOCK_COLOUR)

    painter.end()
    return pixmap


def _render_tray_icon(ambient=False, dimmed=False, locked=False):
    """Build a multi-resolution HiDPI QIcon including 20px (125%) and 24px (150%)."""
    icon = QIcon()
    for sz in (16, 20, 24, 28, 32, 40, 48, 64):
        icon.addPixmap(_render_tray_pixmap(size=sz, ambient=ambient, dimmed=dimmed, locked=locked))
    return icon


def get_app_icon_path():
    """Return path to assets/icon.png (supports source tree and PyInstaller)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return base / "assets" / "icon.png"


def render_app_pixmap(size=256):
    """Render a crisp Fluent white-sun-on-rounded-blue icon pixmap at exact size."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)

    path = QPainterPath()
    radius = size * 0.22
    path.addRoundedRect(0, 0, size, size, radius, radius)
    painter.fillPath(path, QColor(0, 120, 212))

    pad = size * 0.16
    _render_brightness_svg(painter, QRectF(pad, pad, size - pad * 2, size - pad * 2))
    painter.end()
    return pixmap


def render_app_icon(size=64):
    """Build a multi-resolution Fluent white-sun-on-rounded-blue icon for windows & toasts."""
    icon = QIcon()
    for sz in (16, 20, 24, 28, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(render_app_pixmap(sz))
    return icon


class TrayApp(QObject):
    """Fluent system tray controller with thread-safe signals for background threads."""

    profile_switched_signal = Signal(str)
    lock_changed_signal = Signal(bool)
    dim_changed_signal = Signal(bool)
    ambient_changed_signal = Signal(bool, bool)  # enabled, restore_profile_colour
    ambient_synced_signal = Signal(bool)         # UI/icon-only sync (no hardware write)
    state_synced_signal = Signal()
    notify_signal = Signal(str, str)
    update_available_signal = Signal(str, str, str)

    def __init__(self, profile_manager, config, flyout=None, on_settings=None, on_quit=None, parent=None):
        super().__init__(parent)
        self.pm = profile_manager
        self.config = config
        self.flyout = flyout
        self._on_settings = on_settings
        self._on_quit = on_quit

        self._tray = QSystemTrayIcon(self)
        self._app_icon = render_app_icon()
        toast_pm = render_app_pixmap(52)
        toast_pm.setDevicePixelRatio(2.0)
        self._toast = NotificationToast(icon_pixmap=toast_pm)
        self._icon_cache = {}
        self._menu = None

        self.profile_switched_signal.connect(self._handle_profile_switched)
        self.lock_changed_signal.connect(self._handle_lock_changed)
        self.dim_changed_signal.connect(self._handle_dim_changed)
        self.ambient_changed_signal.connect(self._handle_ambient_changed)
        self.ambient_synced_signal.connect(self._handle_ambient_changed)
        self.state_synced_signal.connect(self._handle_state_synced)
        self.notify_signal.connect(self._handle_notify)

        self._tray.activated.connect(self._on_activated)

    def start(self):
        """Show tray icon."""
        self._update_icon()
        self._tray.show()

    def stop(self):
        """Hide tray icon and active toast immediately (avoids ghost icons on exit)."""
        self._toast.dismiss_immediately()
        self._tray.hide()

    def refresh_profiles(self):
        """Called when profiles are added/removed/renamed."""
        self._update_icon()
        if self.flyout:
            self.flyout.refresh_state()

    def refresh_language(self):
        """Refresh tooltip and flyout labels after a live language change."""
        self._update_icon()
        if self.flyout:
            self.flyout.refresh_state()

    def update_tooltip(self, profile_name):
        """Thread-safe entrypoint invoked from ProfileManager.on_switch."""
        self.profile_switched_signal.emit(profile_name)

    def _get_icon(self):
        ambient = bool(self.config.get("ambient_mode", False))
        dimmed = display.is_dimmed()
        locked = self.pm.is_locked()
        key = (ambient, dimmed, locked)
        if key not in self._icon_cache:
            self._icon_cache[key] = _render_tray_icon(
                ambient=ambient, dimmed=dimmed, locked=locked
            )
        return self._icon_cache[key]

    def _build_title(self, profile_name):
        flags = []
        if bool(self.config.get("ambient_mode", False)):
            flags.append(t("general.ambient_label"))
        if display.is_dimmed():
            flags.append(t("general.dimmed"))
        if self.pm.is_locked():
            flags.append(t("general.locked"))
        if display.is_debug_mode():
            flags.append("DEBUG")
        suffix = f" [{' | '.join(flags)}]" if flags else ""
        return f"{t('app.name')} - {t_profile(profile_name)}{suffix}"

    def _update_icon(self):
        active = self.pm.get_active()
        self._tray.setIcon(self._get_icon())
        self._tray.setToolTip(self._build_title(active))

    def _handle_profile_switched(self, profile_name):
        self._update_icon()
        if self.flyout:
            self.flyout.refresh_state()
        if self.config.get("notifications_enabled", True):
            title = t("first_run.notification_switch", name=t_profile(profile_name))
            profile = self.config.get_profile(profile_name)
            if profile:
                shown_k = (
                    int(display.get_colour_temperature())
                    if self.config.get("ambient_mode", False)
                    else profile.get("colour_temp", 6500)
                )
                subtitle = f"{profile.get('brightness', 70)}%  ·  {shown_k}K"
            else:
                subtitle = ""
            self._toast.show_message(title, subtitle, duration_ms=2000)

    def _handle_lock_changed(self, _locked):
        self._update_icon()
        if self.flyout:
            self.flyout.refresh_state()

    def _handle_dim_changed(self, _dimmed):
        self._update_icon()
        if self.flyout:
            self.flyout.sync_toggles()

    def _handle_ambient_changed(self, _ambient, _restore=False):
        self._update_icon()
        if self.flyout:
            self.flyout.refresh_state()

    def _handle_state_synced(self):
        self._update_icon()
        if self.flyout and self.flyout.isVisible():
            self.flyout.refresh_state()
            self.flyout.refresh_monitors_async()

    def _handle_notify(self, title, message):
        self._toast.show_message(title, message, duration_ms=2000)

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
        profiles_menu.setIcon(FIF.PALETTE)
        for name in self.pm.get_profile_names():
            label = f"●  {t_profile(name)}" if name == active else f"    {t_profile(name)}"
            act = Action(label, profiles_menu)
            act.triggered.connect(lambda checked=False, n=name: run_async(lambda: self.pm.switch(n, force=True, source="tray", rule=f"profile:{n}")))
            profiles_menu.addAction(act)
        menu.addMenu(profiles_menu)

        # Ambient toggle
        ambient_on = bool(self.config.get("ambient_mode", False))
        ambient_label = f"✓  {t('tray.ambient')}" if ambient_on else t("tray.ambient")
        ambient_act = Action(FIF.BRIGHTNESS, ambient_label, menu)
        ambient_act.triggered.connect(self._on_ambient_click)
        menu.addAction(ambient_act)

        # Lock
        lock_text = t("tray.unlock_profile") if self.pm.is_locked() else t("tray.lock_profile")
        lock_icon = FIF.UNPIN if self.pm.is_locked() else FIF.PIN
        lock_act = Action(lock_icon, lock_text, menu)
        lock_act.triggered.connect(self._on_lock_click)
        menu.addAction(lock_act)

        menu.addSeparator()

        settings_act = Action(FIF.SETTING, t("tray.settings"), menu)
        settings_act.triggered.connect(lambda: self._on_settings() if self._on_settings else None)
        menu.addAction(settings_act)

        menu.addSeparator()

        quit_act = Action(FIF.POWER_BUTTON, t("tray.quit"), menu)
        quit_act.triggered.connect(lambda: self._on_quit() if self._on_quit else None)
        menu.addAction(quit_act)

        self._menu = menu
        menu.exec(QCursor.pos())

    def _on_ambient_click(self):
        enable = not bool(self.config.get("ambient_mode", False))
        self.config.set("ambient_mode", enable)
        if enable and display.is_dimmed():
            t_ms = int(self.config.get("transition_ms", 400))
            run_async(
                lambda: display.toggle_quick_dim(transition_ms=t_ms),
                on_result=lambda _: self.dim_changed_signal.emit(False),
            )
        self.ambient_changed_signal.emit(enable, True)

    def _on_lock_click(self):
        locked = self.pm.toggle_lock()
        self.lock_changed_signal.emit(locked)
