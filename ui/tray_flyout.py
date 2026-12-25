"""
DisplayPal — Twinkle Tray Style Quick Flyout
Frameless rounded Windows 11 popup triggered by left-clicking the tray icon.
"""

import time
from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    FluentIcon as FIF,
    IconWidget,
    PrimaryPushButton,
    PushButton,
    Slider,
    StrongBodyLabel,
    TransparentToolButton,
    isDarkTheme,
    qconfig,
)
import display
from i18n import t, t_profile
from ui.fluent_components import DebugBanner, make_divider, safe_icon
from ui.workers import HardwareDispatcher, run_async


class _MonitorSliderRow(QWidget):
    """Twinkle Tray style monitor row: icon + name, slider, large numeric value."""

    brightnessChanged = Signal(int, int)  # (monitor_index, value)

    def __init__(self, index, name, brightness=70, parent=None):
        super().__init__(parent)
        self.monitor_index = index

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        # Header row: monitor icon + monitor name
        top = QHBoxLayout()
        top.setSpacing(8)
        ico = IconWidget(safe_icon("DESKTOP", FIF.VIDEO), self)
        ico.setFixedSize(18, 18)
        top.addWidget(ico)

        self.name_label = BodyLabel(name, self)
        self.name_label.setTextColor("#1A1A1A", "#F2F2F2")
        top.addWidget(self.name_label, 1)
        layout.addLayout(top)

        # Slider + big numeric readout
        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        self.slider = Slider(Qt.Horizontal, self)
        self.slider.setRange(0, 100)
        val = 70 if brightness is None else int(max(0, min(100, brightness)))
        self.slider.setValue(val)
        bottom.addWidget(self.slider, 1)

        self.value_label = QLabel(str(val), self)
        font = QFont()
        font.setPointSize(16)
        font.setWeight(QFont.Weight.DemiBold)
        self.value_label.setFont(font)
        self.value_label.setFixedWidth(40)
        self.value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        bottom.addWidget(self.value_label)

        layout.addLayout(bottom)

        self.slider.valueChanged.connect(self._on_value)
        self._apply_theme()

    def _on_value(self, value):
        self.value_label.setText(str(int(value)))
        self.brightnessChanged.emit(self.monitor_index, int(value))

    def set_brightness(self, value):
        if value is None:
            return
        v = int(max(0, min(100, value)))
        self.slider.blockSignals(True)
        self.slider.setValue(v)
        self.value_label.setText(str(v))
        self.slider.blockSignals(False)

    def _apply_theme(self):
        color = "#F2F2F2" if isDarkTheme() else "#1A1A1A"
        self.value_label.setStyleSheet(f"color: {color}; background: transparent;")


class TrayFlyout(QWidget):
    """Floating Twinkle Tray style panel for quick display adjustments."""

    settingsRequested = Signal()

    def __init__(self, profile_manager, config, dispatcher=None, parent=None):
        super().__init__(parent)
        self.pm = profile_manager
        self.config = config
        self._dispatcher = dispatcher or HardwareDispatcher(debounce_ms=40, parent=self)
        self._last_hide_time = 0.0
        self._monitor_rows = {}
        self._profile_buttons = {}
        self._cached_monitors = []
        self._refreshing = False

        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(364)

        self._build_ui()
        qconfig.themeChanged.connect(lambda _: self._apply_theme())
        self._apply_theme()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)

        # Rounded surface container with shadow
        self._surface = QFrame(self)
        self._surface.setObjectName("flyoutSurface")
        shadow = QGraphicsDropShadowEffect(self._surface)
        shadow.setBlurRadius(22)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 75))
        self._surface.setGraphicsEffect(shadow)
        outer.addWidget(self._surface)

        surface_layout = QVBoxLayout(self._surface)
        surface_layout.setContentsMargins(0, 0, 0, 0)
        surface_layout.setSpacing(0)

        # Main body
        self._body = QWidget(self._surface)
        self._body_layout = QVBoxLayout(self._body)
        self._body_layout.setContentsMargins(18, 16, 18, 14)
        self._body_layout.setSpacing(12)
        surface_layout.addWidget(self._body)

        # Debug mode banner
        self._debug_banner = DebugBanner(self._body)
        self._debug_banner.setVisible(display.is_debug_mode())
        self._body_layout.addWidget(self._debug_banner)

        # Dynamic monitor brightness rows container
        self._monitors_container = QVBoxLayout()
        self._monitors_container.setSpacing(12)
        self._body_layout.addLayout(self._monitors_container)

        self._no_monitors_label = CaptionLabel(t("flyout.no_monitors"), self._body)
        self._no_monitors_label.setAlignment(Qt.AlignCenter)
        self._no_monitors_label.setVisible(False)
        self._body_layout.addWidget(self._no_monitors_label)

        # Divider before colour temp
        self._body_layout.addWidget(make_divider(self._body))

        # Colour Temperature slider
        ct_box = QVBoxLayout()
        ct_box.setSpacing(6)
        ct_top = QHBoxLayout()
        ct_top.setSpacing(8)
        ct_ico = IconWidget(safe_icon("BRIGHTNESS", FIF.BRIGHTNESS), self._body)
        ct_ico.setFixedSize(16, 16)
        ct_top.addWidget(ct_ico)
        self._ct_title = BodyLabel(t("tray.colour_temp"), self._body)
        ct_top.addWidget(self._ct_title, 1)
        self._ct_value = StrongBodyLabel(f"{display.get_colour_temperature()}K", self._body)
        ct_top.addWidget(self._ct_value)
        ct_box.addLayout(ct_top)

        self._ct_slider = Slider(Qt.Horizontal, self._body)
        self._ct_slider.setRange(1200, 6500)
        self._ct_slider.setValue(int(display.get_colour_temperature()))
        self._ct_slider.valueChanged.connect(self._on_colour_slider)
        ct_box.addWidget(self._ct_slider)
        self._body_layout.addLayout(ct_box)

        # Profile chips row
        self._chips_layout = QHBoxLayout()
        self._chips_layout.setSpacing(6)
        self._body_layout.addLayout(self._chips_layout)
        self._rebuild_profile_chips()

        # Footer bar (Twinkle Tray style tinted bottom strip)
        surface_layout.addWidget(make_divider(self._surface))
        self._footer = QFrame(self._surface)
        self._footer.setObjectName("flyoutFooter")
        footer_layout = QHBoxLayout(self._footer)
        footer_layout.setContentsMargins(18, 10, 12, 10)
        footer_layout.setSpacing(4)

        self._footer_title = CaptionLabel(t("flyout.title"), self._footer)
        footer_layout.addWidget(self._footer_title, 1)

        self._dim_btn = TransparentToolButton(safe_icon("QUIET_HOURS", FIF.CONSTRACT), self._footer)
        self._dim_btn.setFixedSize(32, 32)
        self._dim_btn.setToolTip(t("flyout.dim_tooltip"))
        self._dim_btn.clicked.connect(self._on_dim_clicked)
        footer_layout.addWidget(self._dim_btn)

        self._lock_btn = TransparentToolButton(safe_icon("LOCK", FIF.PIN), self._footer)
        self._lock_btn.setFixedSize(32, 32)
        self._lock_btn.setToolTip(t("flyout.lock_tooltip"))
        self._lock_btn.clicked.connect(self._on_lock_clicked)
        footer_layout.addWidget(self._lock_btn)

        self._settings_btn = TransparentToolButton(safe_icon("SETTING", FIF.SETTING), self._footer)
        self._settings_btn.setFixedSize(32, 32)
        self._settings_btn.setToolTip(t("flyout.settings_tooltip"))
        self._settings_btn.clicked.connect(self._on_settings_clicked)
        footer_layout.addWidget(self._settings_btn)

        surface_layout.addWidget(self._footer)

    def _apply_theme(self):
        try:
            if isDarkTheme():
                self._surface.setStyleSheet(
                    "#flyoutSurface { background-color: rgba(36, 36, 36, 248); "
                    "border: 1px solid rgba(255, 255, 255, 0.12); border-radius: 10px; }"
                )
                self._footer.setStyleSheet(
                    "#flyoutFooter { background-color: rgba(28, 28, 28, 250); "
                    "border-bottom-left-radius: 10px; border-bottom-right-radius: 10px; }"
                )
            else:
                self._surface.setStyleSheet(
                    "#flyoutSurface { background-color: rgba(248, 248, 248, 250); "
                    "border: 1px solid rgba(0, 0, 0, 0.10); border-radius: 10px; }"
                )
                self._footer.setStyleSheet(
                    "#flyoutFooter { background-color: rgba(238, 238, 238, 252); "
                    "border-bottom-left-radius: 10px; border-bottom-right-radius: 10px; }"
                )
            for row in self._monitor_rows.values():
                row._apply_theme()
        except RuntimeError:
            pass

    def _rebuild_monitor_rows(self, monitors):
        # Clear existing rows
        while self._monitors_container.count():
            item = self._monitors_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._monitor_rows.clear()

        if not monitors:
            self._no_monitors_label.setVisible(True)
            self.adjustSize()
            return

        self._no_monitors_label.setVisible(False)
        for info in monitors:
            idx = info.get("index", 0)
            name = info.get("name", f"Display {idx + 1}")
            b = info.get("brightness")
            row = _MonitorSliderRow(idx, name, b, self._body)
            row.brightnessChanged.connect(self._on_monitor_brightness)
            self._monitors_container.addWidget(row)
            self._monitor_rows[idx] = row

        self.adjustSize()

    def _rebuild_profile_chips(self):
        while self._chips_layout.count():
            item = self._chips_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._profile_buttons.clear()

        active = self.pm.get_active()
        names = self.pm.get_profile_names()
        # Show up to 5 profile chips cleanly
        for name in names[:5]:
            btn_cls = PrimaryPushButton if name == active else PushButton
            btn = btn_cls(t_profile(name), self._body)
            btn.setFixedHeight(28)
            btn.clicked.connect(lambda checked=False, n=name: self._on_profile_chip_clicked(n))
            self._chips_layout.addWidget(btn)
            self._profile_buttons[name] = btn

        self._chips_layout.addStretch(1)

    def _on_monitor_brightness(self, monitor_index, value):
        self._dispatcher.schedule_brightness(value, monitor_index=monitor_index)

    def _on_colour_slider(self, value):
        self._ct_value.setText(f"{int(value)}K")
        self._dispatcher.schedule_colour_temp(int(value))

    def _on_profile_chip_clicked(self, name):
        profile = self.config.get_profile(name)
        if profile:
            b = profile.get("brightness", 70)
            k = profile.get("colour_temp", 6500)
            for row in self._monitor_rows.values():
                row.set_brightness(b)
            self._ct_slider.blockSignals(True)
            self._ct_slider.setValue(int(k))
            self._ct_value.setText(f"{int(k)}K")
            self._ct_slider.blockSignals(False)
        run_async(lambda: self.pm.switch(name, force=True))

    def _on_dim_clicked(self):
        def do_dim():
            display.toggle_quick_dim()
            return display.get_monitors_info()

        run_async(do_dim, on_result=lambda infos: self._apply_monitor_snapshot(infos))

    def _on_lock_clicked(self):
        self.pm.toggle_lock()
        self.refresh_state()

    def _on_settings_clicked(self):
        self.hide()
        self.settingsRequested.emit()

    def _apply_monitor_snapshot(self, infos):
        if infos is None:
            return
        self._cached_monitors = infos
        same_keys = (
            len(infos) == len(self._monitor_rows)
            and all(
                i.get("index") in self._monitor_rows
                and self._monitor_rows[i.get("index")].name_label.text() == i.get("name", "")
                for i in infos
            )
        )
        if same_keys:
            for info in infos:
                row = self._monitor_rows.get(info.get("index"))
                if row is not None:
                    row.set_brightness(info.get("brightness"))
        else:
            self._rebuild_monitor_rows(infos)

    def refresh_state(self):
        """Refresh UI labels, debug banner, lock state, and profile chips from config/state."""
        self._debug_banner.setVisible(display.is_debug_mode())
        self._debug_banner.label.setText(t("debug.banner"))
        self._no_monitors_label.setText(t("flyout.no_monitors"))
        self._ct_title.setText(t("tray.colour_temp"))
        self._dim_btn.setToolTip(t("flyout.dim_tooltip"))
        self._lock_btn.setToolTip(t("flyout.lock_tooltip"))
        self._settings_btn.setToolTip(t("flyout.settings_tooltip"))

        locked = self.pm.is_locked()
        footer_text = t("flyout.title")
        if locked:
            footer_text += f"  [{t('general.locked')}]"
        self._footer_title.setText(footer_text)
        lock_icon = safe_icon("LOCK", FIF.PIN) if locked else safe_icon("UNLOCK", FIF.PIN)
        self._lock_btn.setIcon(lock_icon)

        kelvin = int(display.get_colour_temperature())
        self._ct_slider.blockSignals(True)
        self._ct_slider.setValue(kelvin)
        self._ct_value.setText(f"{kelvin}K")
        self._ct_slider.blockSignals(False)

        self._rebuild_profile_chips()
        self.adjustSize()

    def refresh_monitors_async(self):
        """Fetch latest monitor list and brightness asynchronously."""
        if self._refreshing:
            return
        self._refreshing = True

        def on_done(infos):
            self._refreshing = False
            self._apply_monitor_snapshot(infos)

        def on_err(_):
            self._refreshing = False

        run_async(display.get_monitors_info, on_result=on_done, on_error=on_err)

    def toggle_popup(self, tray_rect=None):
        """Toggle flyout visibility with 250ms debounce against tray click deactivate."""
        if self.isVisible():
            self.hide()
            return
        if time.monotonic() - self._last_hide_time < 0.25:
            return

        self.refresh_state()
        if self._cached_monitors and not self._monitor_rows:
            self._rebuild_monitor_rows(self._cached_monitors)
        elif not self._cached_monitors:
            self._rebuild_monitor_rows(display.get_monitors_info() if display.is_debug_mode() else [])
        self.refresh_monitors_async()

        self._position_near_tray(tray_rect)
        self.show()
        self.raise_()
        self.activateWindow()

    def _position_near_tray(self, tray_rect=None):
        """Anchor popup above the taskbar near tray icon/cursor, clamped to screen bounds."""
        self.adjustSize()
        w = self.width()
        h = self.height()

        anchor = tray_rect.center() if (tray_rect and not tray_rect.isNull()) else QCursor.pos()
        screen = QApplication.screenAt(anchor) or QApplication.primaryScreen()
        avail = screen.availableGeometry()

        x = anchor.x() - w // 2
        y = avail.bottom() - h - 4

        # Clamp horizontally and vertically inside available geometry
        x = max(avail.left() + 6, min(x, avail.right() - w - 6))
        y = max(avail.top() + 6, min(y, avail.bottom() - h - 4))
        self.move(QPoint(x, y))

    def hideEvent(self, event):
        self._last_hide_time = time.monotonic()
        super().hideEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.WindowDeactivate and self.isVisible():
            QTimer.singleShot(0, self.hide)
        super().changeEvent(event)
