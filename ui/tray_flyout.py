"""
DisplayFlow — Twinkle Tray Style Quick Flyout
Frameless rounded Windows 11 popup triggered by left-clicking the tray icon.
Features unified sliders, wrapping capsule profile pills, multi-monitor footer,
ambient/dim/lock/settings toggles with hotkey-synced tooltips, and a smooth
right-to-left slide-in entrance animation.
"""

import math
import time
from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QParallelAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLayout,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    FlowLayout,
    FluentIcon as FIF,
    IconWidget,
    Slider,
    StrongBodyLabel,
    TransparentToolButton,
    isDarkTheme,
    qconfig,
)
import activity_log
import display
from hotkeys import format_hotkey_display
from i18n import t, t_profile
from ui.fluent_components import (
    DebugBanner,
    SmoothSliderAnimator,
    make_divider,
    set_slider_value_silently,
)
from ui.workers import HardwareDispatcher, run_async


_SHADOW_MARGIN = 10
_CORNER_RADIUS = 10
_SLIDE_OFFSET_PX = 28
_CT_MIN = 1200
_CT_MAX = 6500
_CT_STEP = 50
_CT_MAX_TICK = (_CT_MAX - _CT_MIN) // _CT_STEP


def _kelvin_to_tick(kelvin):
    return max(0, min(_CT_MAX_TICK, round((int(kelvin) - _CT_MIN) / _CT_STEP)))


def _tick_to_kelvin(tick):
    return max(_CT_MIN, min(_CT_MAX, _CT_MIN + int(tick) * _CT_STEP))


class _MonitorOutlineIcon(QWidget):
    """Crisp vector monitor outline icon matching Twinkle Tray."""

    def __init__(self, parent=None, size=16):
        super().__init__(parent)
        self.setFixedSize(size, size)
        qconfig.themeChanged.connect(lambda _: self.update())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        color = QColor("#D0D0D0") if isDarkTheme() else QColor("#4A4A4A")
        painter.setPen(QPen(color, 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)

        w, h = self.width(), self.height()
        painter.drawRoundedRect(QRectF(1.5, 2.0, w - 3.0, h - 7.0), 1.8, 1.8)
        cx = w / 2.0
        painter.drawLine(QPointF(cx, h - 5.0), QPointF(cx, h - 2.2))
        painter.drawLine(QPointF(cx - 3.4, h - 2.2), QPointF(cx + 3.4, h - 2.2))
        painter.end()


class _ProfilePillButton(QToolButton):
    """Borderless capsule pill button for sleek wrapping profile selection."""

    def __init__(self, text, active=False, parent=None):
        super().__init__(parent)
        self._text = text
        self._active = bool(active)
        self._hovered = False
        self.setFixedHeight(28)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)

        font = QFont(self.font())
        font.setPointSize(9)
        font.setWeight(QFont.Weight.DemiBold if self._active else QFont.Weight.Normal)
        self.setFont(font)

        qconfig.themeChanged.connect(lambda _: self.update())

    def set_active(self, active):
        active = bool(active)
        if self._active != active:
            self._active = active
            font = QFont(self.font())
            font.setWeight(QFont.Weight.DemiBold if self._active else QFont.Weight.Normal)
            self.setFont(font)
            self.updateGeometry()
            self.update()

    def sizeHint(self):
        fm = self.fontMetrics()
        w = max(56, fm.horizontalAdvance(self._text) + 26)
        return QSize(w, 28)

    def minimumSizeHint(self):
        return self.sizeHint()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        radius = rect.height() / 2.0
        dark = isDarkTheme()

        if self._active:
            bg = QColor("#106EBE") if self._hovered else QColor("#0078D4")
            fg = QColor("#FFFFFF")
        elif self._hovered:
            bg = QColor(255, 255, 255, 30) if dark else QColor(0, 0, 0, 22)
            fg = QColor("#FFFFFF") if dark else QColor("#111111")
        else:
            bg = QColor(255, 255, 255, 16) if dark else QColor(0, 0, 0, 11)
            fg = QColor("#E4E4E4") if dark else QColor("#242424")

        painter.setPen(Qt.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, radius, radius)

        painter.setFont(self.font())
        painter.setPen(fg)
        painter.drawText(rect, Qt.AlignCenter, self._text)
        painter.end()


class _FlyoutToggleButton(QToolButton):
    """Unified footer toggle button with crisp vector ambient/moon/padlock icons.
    Active state highlights the icon stroke in accent blue with a subtle tinted pill."""

    def __init__(self, icon_kind="moon", parent=None, size=32):
        super().__init__(parent)
        self._icon_kind = icon_kind
        self._active = False
        self._hovered = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        qconfig.themeChanged.connect(lambda _: self.update())

    def set_active(self, active):
        active = bool(active)
        if self._active != active:
            self._active = active
            self.update()

    def is_active(self):
        return self._active

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        dark = isDarkTheme()

        if self._active:
            bg = QColor(76, 194, 255, 42) if dark else QColor(0, 120, 212, 26)
            if self._hovered:
                bg = QColor(76, 194, 255, 62) if dark else QColor(0, 120, 212, 42)
            painter.setPen(Qt.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(rect, 6, 6)
        elif self._hovered:
            bg = QColor(255, 255, 255, 22) if dark else QColor(0, 0, 0, 15)
            painter.setPen(Qt.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(rect, 6, 6)

        if self._active:
            fg = QColor("#4CC2FF") if dark else QColor("#0078D4")
        else:
            fg = QColor("#E8E8E8") if dark else QColor("#242424")

        pen = QPen(fg, 1.45, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)

        cx = self.width() / 2.0
        cy = self.height() / 2.0

        if self._icon_kind == "ambient":
            # Crisp sun outline representing Ambient Mode
            painter.drawEllipse(QPointF(cx, cy), 3.6, 3.6)
            for i in range(8):
                ang = i * (math.pi / 4.0)
                dx = math.cos(ang)
                dy = math.sin(ang)
                painter.drawLine(
                    QPointF(cx + dx * 5.8, cy + dy * 5.8),
                    QPointF(cx + dx * 7.6, cy + dy * 7.6),
                )
        elif self._icon_kind == "moon":
            outer = QPainterPath()
            outer.addEllipse(QPointF(cx, cy), 6.2, 6.2)
            cut = QPainterPath()
            cut.addEllipse(QPointF(cx + 3.0, cy - 2.3), 5.3, 5.3)
            painter.drawPath(outer.subtracted(cut))
        elif self._icon_kind == "lock":
            body = QRectF(cx - 5.2, cy - 0.8, 10.4, 7.6)
            painter.drawRoundedRect(body, 1.8, 1.8)
            shackle = QPainterPath()
            if self._active:
                shackle.moveTo(cx - 3.3, cy - 0.8)
                shackle.lineTo(cx - 3.3, cy - 3.5)
                shackle.arcTo(QRectF(cx - 3.3, cy - 6.8, 6.6, 6.6), 180, -180)
                shackle.lineTo(cx + 3.3, cy - 0.8)
            else:
                shackle.moveTo(cx - 3.3, cy - 0.8)
                shackle.lineTo(cx - 3.3, cy - 4.2)
                shackle.arcTo(QRectF(cx - 3.3, cy - 7.5, 6.6, 6.6), 180, -180)
                shackle.lineTo(cx + 3.3, cy - 2.6)
            painter.drawPath(shackle)
            painter.setBrush(fg)
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPointF(cx, cy + 3.0), 1.1, 1.1)

        painter.end()


class _FlyoutTipBubble(QWidget):
    """Atomic self-painted tooltip bubble that draws background and text together
    on the very first frame (avoids Windows QToolTip blank-flash delay)."""

    _SHADOW_PAD = 6
    _PAD_X = 10
    _PAD_Y = 5
    _RADIUS = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ""
        self._font = QFont(self.font())
        self._font.setPointSize(9)
        self.setWindowFlags(
            Qt.ToolTip
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowDoesNotAcceptFocus
            | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        qconfig.themeChanged.connect(lambda _: self.update())

    def text(self):
        return self._text

    def show_for_widget(self, target_widget, text):
        if not text or target_widget is None or not target_widget.isVisible():
            self.hide()
            return
        self._text = str(text)
        fm = QFontMetrics(self._font)
        w = max(40, fm.horizontalAdvance(self._text) + self._PAD_X * 2 + self._SHADOW_PAD * 2)
        h = fm.height() + self._PAD_Y * 2 + self._SHADOW_PAD * 2

        top_center = target_widget.mapToGlobal(QPoint(target_widget.width() // 2, 0))
        x = top_center.x() - w // 2
        y = top_center.y() - h + self._SHADOW_PAD - 4

        screen = QApplication.screenAt(top_center) or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 4, min(x, avail.right() - w - 4))
            if y < avail.top() + 4:
                bottom_center = target_widget.mapToGlobal(
                    QPoint(target_widget.width() // 2, target_widget.height())
                )
                y = bottom_center.y() - self._SHADOW_PAD + 4

        self.setGeometry(x, y, w, h)
        self.show()
        self.raise_()
        self.repaint()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)

        dark = isDarkTheme()
        card_rect = QRectF(
            self._SHADOW_PAD,
            self._SHADOW_PAD,
            self.width() - self._SHADOW_PAD * 2,
            self.height() - self._SHADOW_PAD * 2,
        )

        # Subtle layered shadow inside widget bounds
        base_alpha = 26 if dark else 16
        for step in range(3, 0, -1):
            spread = step * 1.4
            s_rect = card_rect.adjusted(-spread, -spread + 1.0, spread, spread + 1.4)
            alpha = int(base_alpha * (4 - step) / 3)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(s_rect, self._RADIUS + spread * 0.4, self._RADIUS + spread * 0.4)

        bg = QColor("#2D2D2D") if dark else QColor("#FBFBFB")
        border = QColor(255, 255, 255, 42) if dark else QColor(0, 0, 0, 36)
        fg = QColor("#F2F2F2") if dark else QColor("#1A1A1A")

        painter.setBrush(bg)
        painter.setPen(QPen(border, 1.0))
        painter.drawRoundedRect(card_rect, self._RADIUS, self._RADIUS)

        painter.setFont(self._font)
        painter.setPen(fg)
        painter.drawText(card_rect, Qt.AlignCenter, self._text)
        painter.end()


class TrayFlyout(QWidget):
    """Floating Twinkle Tray style panel for quick unified display adjustments."""

    settingsRequested = Signal()
    dimStateChanged = Signal(bool)
    lockStateChanged = Signal(bool)
    ambientStateChanged = Signal(bool, bool)  # enabled, restore_profile_colour

    def __init__(self, profile_manager, config, dispatcher=None, live_bus=None, parent=None):
        super().__init__(parent)
        self.pm = profile_manager
        self.config = config
        self._dispatcher = dispatcher or HardwareDispatcher(
            debounce_ms=40, source="flyout", config=config, parent=self
        )
        self._live_bus = live_bus
        self._last_hide_time = 0.0
        self._profile_buttons = {}
        self._profile_order = []
        self._profile_labels = {}
        self._cached_monitor = None
        self._refreshing = False
        self._monitor_fetch_gen = 0
        self._open_ani = None
        self._button_tips = {}
        self._tip_target = None
        self._tip_bubble = _FlyoutTipBubble()
        self._tip_timer = QTimer(self)
        self._tip_timer.setSingleShot(True)
        self._tip_timer.setInterval(180)
        self._tip_timer.timeout.connect(self._show_pending_tip)
        self._tip_buttons = ()

        self.setWindowFlags(
            Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(368 + _SHADOW_MARGIN * 2)

        self._build_ui()
        self._br_ani = SmoothSliderAnimator(
            self._br_slider,
            label=self._br_value,
            fmt=lambda v: f"{int(v)}%",
            parent=self,
        )
        self._ct_ani = SmoothSliderAnimator(
            self._ct_slider,
            label=self._ct_value,
            fmt=lambda v: f"{int(v)}K",
            to_slider=_kelvin_to_tick,
            from_slider=_tick_to_kelvin,
            parent=self,
        )
        self._br_slider.sliderPressed.connect(self._br_ani.stop)
        self._ct_slider.sliderPressed.connect(self._ct_ani.stop)

        if self._live_bus is not None:
            self._live_bus.targetChanged.connect(self._on_live_target)
            self._live_bus.profileActivated.connect(self._on_live_profile)

        self._tip_buttons = (
            self._ambient_btn,
            self._dim_btn,
            self._lock_btn,
            self._settings_btn,
        )
        for btn in self._tip_buttons:
            btn.installEventFilter(self)
        self.destroyed.connect(self._cleanup_tip)
        qconfig.themeChanged.connect(lambda _: self._apply_theme())
        self._apply_theme()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(_SHADOW_MARGIN, _SHADOW_MARGIN, _SHADOW_MARGIN, _SHADOW_MARGIN)
        outer.setSpacing(0)
        outer.setSizeConstraint(QLayout.SetNoConstraint)

        self._card = QWidget(self)
        self._card.setObjectName("flyoutCard")
        outer.addWidget(self._card)

        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)

        # Main body
        self._body = QWidget(self._card)
        self._body_layout = QVBoxLayout(self._body)
        self._body_layout.setContentsMargins(18, 16, 18, 14)
        self._body_layout.setSpacing(12)
        card_layout.addWidget(self._body)

        # Debug mode banner (only visible when launched with --debug CLI flag)
        self._debug_banner = DebugBanner(self._body)
        self._debug_banner.setVisible(display.is_debug_mode())
        self._body_layout.addWidget(self._debug_banner)

        # Unified Brightness block (value readout top-right)
        br_box = QVBoxLayout()
        br_box.setContentsMargins(0, 0, 0, 0)
        br_box.setSpacing(6)
        br_top = QHBoxLayout()
        br_top.setSpacing(8)
        br_ico = IconWidget(FIF.BRIGHTNESS, self._body)
        br_ico.setFixedSize(16, 16)
        br_top.addWidget(br_ico)
        self._br_title = BodyLabel(t("displays.brightness"), self._body)
        br_top.addWidget(self._br_title, 1)
        self._br_value = StrongBodyLabel("70%", self._body)
        br_top.addWidget(self._br_value)
        br_box.addLayout(br_top)

        self._br_slider = Slider(Qt.Horizontal, self._body)
        self._br_slider.setRange(0, 100)
        set_slider_value_silently(self._br_slider, 70)
        self._br_slider.valueChanged.connect(self._on_brightness_slider)
        br_box.addWidget(self._br_slider)
        self._body_layout.addLayout(br_box)

        # Divider before colour temp
        self._body_layout.addWidget(make_divider(self._body))

        # Unified Colour Temp block (value readout top-right)
        ct_box = QVBoxLayout()
        ct_box.setContentsMargins(0, 0, 0, 0)
        ct_box.setSpacing(6)
        ct_top = QHBoxLayout()
        ct_top.setSpacing(8)
        ct_ico = IconWidget(FIF.CONSTRACT, self._body)
        ct_ico.setFixedSize(16, 16)
        ct_top.addWidget(ct_ico)
        self._ct_title = BodyLabel(t("tray.colour_temp"), self._body)
        ct_top.addWidget(self._ct_title, 1)
        self._ct_value = StrongBodyLabel(f"{int(display.get_colour_temperature())}K", self._body)
        ct_top.addWidget(self._ct_value)
        ct_box.addLayout(ct_top)

        self._ct_ambient_hint = CaptionLabel(t("general.ambient_override_hint"), self._body)
        self._ct_ambient_hint.setWordWrap(True)
        self._ct_ambient_hint.setTextColor("#0078D4", "#4CC2FF")
        self._ct_ambient_hint.setVisible(bool(self.config.get("ambient_mode", False)))
        ct_box.addWidget(self._ct_ambient_hint)

        self._ct_slider = Slider(Qt.Horizontal, self._body)
        self._ct_slider.setRange(0, _CT_MAX_TICK)
        self._ct_slider.setSingleStep(1)
        self._ct_slider.setPageStep(2)
        set_slider_value_silently(self._ct_slider, _kelvin_to_tick(display.get_colour_temperature()))
        self._ct_slider.valueChanged.connect(self._on_colour_slider)
        ct_box.addWidget(self._ct_slider)
        self._body_layout.addLayout(ct_box)

        # Wrapping capsule profile pills (supports unlimited profiles)
        self._chips_widget = QWidget(self._body)
        self._chips_layout = FlowLayout(self._chips_widget, needAni=False)
        self._chips_layout.setContentsMargins(0, 2, 0, 0)
        self._chips_layout.setHorizontalSpacing(6)
        self._chips_layout.setVerticalSpacing(6)
        self._body_layout.addWidget(self._chips_widget)
        self._rebuild_profile_chips()

        # Footer divider + tinted footer bar (monitor names left, action toggles right)
        card_layout.addWidget(make_divider(self._card))
        self._footer = QFrame(self._card)
        self._footer.setObjectName("flyoutFooter")
        footer_layout = QHBoxLayout(self._footer)
        footer_layout.setContentsMargins(18, 9, 12, 9)
        footer_layout.setSpacing(6)

        mon_col = QHBoxLayout()
        mon_col.setContentsMargins(0, 0, 0, 0)
        mon_col.setSpacing(7)
        self._mon_icon = _MonitorOutlineIcon(self._footer, size=16)
        mon_col.addWidget(self._mon_icon, 0, Qt.AlignVCenter)
        self._monitor_names_label = CaptionLabel(t("flyout.no_monitors"), self._footer)
        self._monitor_names_label.setWordWrap(True)
        mon_col.addWidget(self._monitor_names_label, 1, Qt.AlignVCenter)
        footer_layout.addLayout(mon_col, 1)

        btns_row = QHBoxLayout()
        btns_row.setContentsMargins(0, 0, 0, 0)
        btns_row.setSpacing(3)

        self._ambient_btn = _FlyoutToggleButton("ambient", self._footer, size=32)
        self._ambient_btn.clicked.connect(self._on_ambient_clicked)
        btns_row.addWidget(self._ambient_btn)

        self._dim_btn = _FlyoutToggleButton("moon", self._footer, size=32)
        self._dim_btn.clicked.connect(self._on_dim_clicked)
        btns_row.addWidget(self._dim_btn)

        self._lock_btn = _FlyoutToggleButton("lock", self._footer, size=32)
        self._lock_btn.clicked.connect(self._on_lock_clicked)
        btns_row.addWidget(self._lock_btn)

        self._settings_btn = TransparentToolButton(FIF.SETTING, self._footer)
        self._settings_btn.setFixedSize(32, 32)
        self._settings_btn.clicked.connect(self._on_settings_clicked)
        btns_row.addWidget(self._settings_btn)

        footer_layout.addLayout(btns_row, 0)
        card_layout.addWidget(self._footer)

        self._update_tooltips()

    def paintEvent(self, event):
        """Draw soft layered shadow + rounded Fluent card strictly inside window rect."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        card_rect = QRectF(
            _SHADOW_MARGIN,
            _SHADOW_MARGIN,
            self.width() - _SHADOW_MARGIN * 2,
            self.height() - _SHADOW_MARGIN * 2,
        )

        shadow_alpha_base = 22 if isDarkTheme() else 14
        for step in range(4, 0, -1):
            spread = step * 1.8
            s_rect = card_rect.adjusted(-spread, -spread + 1.5, spread, spread + 2.0)
            alpha = int(shadow_alpha_base * (5 - step) / 4)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(s_rect, _CORNER_RADIUS + spread * 0.4, _CORNER_RADIUS + spread * 0.4)

        bg_color = QColor(40, 40, 40, 250) if isDarkTheme() else QColor(249, 249, 249, 252)
        border_color = QColor(255, 255, 255, 32) if isDarkTheme() else QColor(0, 0, 0, 28)
        painter.setBrush(bg_color)
        painter.setPen(QPen(border_color, 1.0))
        painter.drawRoundedRect(card_rect, _CORNER_RADIUS, _CORNER_RADIUS)

        if self._footer.height() > 0:
            clip_path = QPainterPath()
            clip_path.addRoundedRect(
                card_rect.adjusted(0.5, 0.5, -0.5, -0.5),
                _CORNER_RADIUS - 0.5,
                _CORNER_RADIUS - 0.5,
            )
            painter.setClipPath(clip_path)
            footer_top = card_rect.bottom() - self._footer.height()
            footer_rect = QRectF(
                card_rect.left(),
                footer_top,
                card_rect.width(),
                self._footer.height() + 1,
            )
            footer_color = QColor(30, 30, 30, 255) if isDarkTheme() else QColor(238, 238, 238, 255)
            painter.setPen(Qt.NoPen)
            painter.setBrush(footer_color)
            painter.drawRect(footer_rect)

        painter.end()

    def _apply_theme(self):
        try:
            self._card.setStyleSheet("QWidget#flyoutCard { background: transparent; }")
            self._footer.setStyleSheet("QFrame#flyoutFooter { background: transparent; border: none; }")
            self.update()
            if self._tip_bubble is not None:
                self._tip_bubble.update()
        except RuntimeError:
            pass

    def _cleanup_tip(self):
        if self._tip_bubble is not None:
            try:
                self._tip_bubble.hide()
                self._tip_bubble.deleteLater()
            except RuntimeError:
                pass
            self._tip_bubble = None

    def _show_pending_tip(self):
        if not self.isVisible() or self._tip_target is None or self._tip_bubble is None:
            return
        text = self._button_tips.get(self._tip_target, "")
        if text:
            self._tip_bubble.show_for_widget(self._tip_target, text)
        else:
            self._tip_bubble.hide()

    def _hide_tip(self):
        self._tip_timer.stop()
        self._tip_target = None
        if self._tip_bubble is not None:
            self._tip_bubble.hide()

    def get_button_tooltip(self, btn):
        """Return the hotkey-synced custom tooltip text configured for a footer button."""
        return self._button_tips.get(btn, "")

    def eventFilter(self, obj, event):
        if obj in self._tip_buttons:
            etype = event.type()
            if etype == QEvent.Enter:
                self._tip_target = obj
                if self._tip_bubble is not None and self._tip_bubble.isVisible():
                    self._show_pending_tip()
                else:
                    self._tip_timer.start()
            elif etype in (QEvent.Leave, QEvent.MouseButtonPress, QEvent.Hide):
                if self._tip_target is obj or etype != QEvent.Leave:
                    self._hide_tip()
            elif etype == QEvent.ToolTip:
                return True
        return super().eventFilter(obj, event)

    def _format_tooltip(self, base_text, hotkey_key=None):
        """Append formatted hotkey ONLY when global hotkeys are enabled and key is bound."""
        if hotkey_key and bool(self.config.get("hotkeys_enabled", True)):
            hk_cfg = self.config.get("hotkeys", {}) or {}
            formatted = format_hotkey_display(hk_cfg.get(hotkey_key, ""))
            if formatted:
                return f"{base_text} ({formatted})"
        return base_text

    def _update_tooltips(self):
        locked = self.pm.is_locked()
        lock_base = t("flyout.unlock_tooltip") if locked else t("flyout.lock_tooltip")
        self._button_tips = {
            self._ambient_btn: self._format_tooltip(t("flyout.ambient_tooltip"), "ambient"),
            self._dim_btn: self._format_tooltip(t("flyout.dim_tooltip"), "quick_dim"),
            self._lock_btn: self._format_tooltip(lock_base, "lock"),
            self._settings_btn: t("flyout.settings_tooltip"),
        }
        if (
            self._tip_bubble is not None
            and self._tip_bubble.isVisible()
            and self._tip_target in self._button_tips
        ):
            self._tip_bubble.show_for_widget(
                self._tip_target, self._button_tips[self._tip_target]
            )

    @staticmethod
    def _clear_flow_layout(flow_layout):
        while flow_layout.count():
            item = flow_layout.takeAt(0)
            w = item.widget() if hasattr(item, "widget") else item
            if isinstance(w, QWidget):
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _rebuild_profile_chips(self):
        self._clear_flow_layout(self._chips_layout)
        self._profile_buttons.clear()

        names = self.pm.get_profile_names()
        active = self.pm.get_active()
        self._profile_order = list(names)
        self._profile_labels = {n: t_profile(n) for n in names}
        for name in names:
            btn = _ProfilePillButton(self._profile_labels[name], active=(name == active), parent=self._chips_widget)
            btn.clicked.connect(lambda checked=False, n=name: self._on_profile_chip_clicked(n))
            self._chips_layout.addWidget(btn)
            btn.show()
            self._profile_buttons[name] = btn

    def _sync_profile_chips(self):
        """Update pill active states in-place to avoid flicker; rebuild only when list/labels change."""
        names = self.pm.get_profile_names()
        labels = {n: t_profile(n) for n in names}
        active = self.pm.get_active()
        if names == self._profile_order and labels == self._profile_labels and len(self._profile_buttons) == len(names):
            for n, btn in self._profile_buttons.items():
                btn.set_active(n == active)
            return False
        self._rebuild_profile_chips()
        return True

    @classmethod
    def _invalidate_layout_tree(cls, layout):
        if layout is None:
            return
        for i in range(layout.count()):
            item = layout.itemAt(i)
            sub = item.layout() if hasattr(item, "layout") else None
            if sub is not None:
                cls._invalidate_layout_tree(sub)
        layout.invalidate()

    def _target_height(self):
        """Compute exact height for fixed width, including wrapped pills and multi-line monitor names."""
        self.ensurePolished()
        w = self.width()
        inner_w = max(1, w - _SHADOW_MARGIN * 2)
        body_content_w = max(1, inner_w - 36)

        chips_h = self._chips_layout.heightForWidth(body_content_w)
        if chips_h <= 0:
            chips_h = 28
        self._chips_widget.setFixedHeight(max(28, chips_h))

        self._invalidate_layout_tree(self._body_layout)
        self._invalidate_layout_tree(self._footer.layout())
        self._invalidate_layout_tree(self._card.layout())
        self._invalidate_layout_tree(self.layout())

        if self._body_layout is not None:
            self._body_layout.activate()
        if self._footer.layout() is not None:
            self._footer.layout().activate()
        if self._card.layout() is not None:
            self._card.layout().activate()
        if self.layout() is not None:
            self.layout().activate()

        body_h = self._body_layout.totalHeightForWidth(inner_w) if self._body_layout is not None else -1
        footer_h = self._footer.layout().totalHeightForWidth(inner_w) if self._footer.layout() is not None else 48
        footer_h = max(48, footer_h)

        if body_h > 0:
            h = body_h + 1 + footer_h + _SHADOW_MARGIN * 2
        else:
            h = self.sizeHint().height()
        return max(h, self.minimumSizeHint().height())

    def _stop_open_animation(self):
        if self._open_ani is not None:
            try:
                self._open_ani.stop()
                self._open_ani.deleteLater()
            except RuntimeError:
                pass
            self._open_ani = None

    def _compute_anchor_rect(self, tray_rect=None):
        w = self.width()
        h = self._target_height()
        anchor = tray_rect.center() if (tray_rect and not tray_rect.isNull()) else QCursor.pos()
        screen = QApplication.screenAt(anchor) or QApplication.primaryScreen()
        avail = screen.availableGeometry()
        x = avail.right() - w - 4
        y = avail.bottom() - h - 4
        return x, y, w, h

    def _refit(self):
        """Recalculate layout and snap popup size + bottom-right anchor only if geometry actually changed."""
        if not self.isVisible():
            return
        x, y, w, h = self._compute_anchor_rect()
        if (x, y, w, h) != (self.x(), self.y(), self.width(), self.height()):
            self._stop_open_animation()
            self.setWindowOpacity(1.0)
            self.setGeometry(x, y, w, h)
        self.update()

    def _on_live_target(self, brightness, colour_temp, duration_ms, origin):
        if origin == "flyout_slider":
            return
        self._monitor_fetch_gen += 1
        if brightness is not None:
            self._br_ani.animate_to(int(brightness), duration_ms)
        if colour_temp is not None:
            self._ct_ani.animate_to(int(colour_temp), duration_ms)

    def _on_live_profile(self, profile_name, locked):
        for n, btn in self._profile_buttons.items():
            btn.set_active(n == profile_name)
        self._lock_btn.set_active(bool(locked))
        self._update_tooltips()

    def _on_brightness_slider(self, value):
        self._br_ani.stop()
        self._monitor_fetch_gen += 1
        val = int(value)
        self._br_value.setText(f"{val}%")
        self._dispatcher.schedule_brightness(val)
        if self._live_bus is not None:
            self._live_bus.emit_target(brightness=val, duration_ms=0, origin="flyout_slider")

    def _on_colour_slider(self, tick):
        self._ct_ani.stop()
        self._monitor_fetch_gen += 1
        kelvin = _tick_to_kelvin(tick)
        self._ct_value.setText(f"{kelvin}K")
        if self.config.get("ambient_mode", False):
            self.config.set("ambient_mode", False)
            self._ct_ambient_hint.setVisible(False)
            self._ambient_btn.set_active(False)
            self._refit()
            self.ambientStateChanged.emit(False, False)
        self._dispatcher.schedule_colour_temp(kelvin)
        if self._live_bus is not None:
            self._live_bus.emit_target(colour_temp=kelvin, duration_ms=0, origin="flyout_slider")

    def _on_profile_chip_clicked(self, name):
        self._monitor_fetch_gen += 1
        t_ms = int(self.config.get("transition_ms", 400))
        profile = self.config.get_profile(name)
        b = int(profile.get("brightness", 70)) if profile else None
        k = int(profile.get("colour_temp", 6500)) if profile else None
        if b is not None:
            self._br_ani.animate_to(b, t_ms)
        if k is not None:
            self._ct_ani.animate_to(k, t_ms)
        for n, btn in self._profile_buttons.items():
            btn.set_active(n == name)
        hint_was_vis = self._ct_ambient_hint.isVisible()
        self._lock_btn.set_active(True)
        self._dim_btn.set_active(False)
        self._ambient_btn.set_active(False)
        self._ct_ambient_hint.setVisible(False)
        self._update_tooltips()
        if hint_was_vis:
            self._refit()
        if self._live_bus is not None:
            self._live_bus.emit_profile(name, True)
            self._live_bus.emit_target(
                brightness=b, colour_temp=k, duration_ms=t_ms, origin="profile_switch"
            )
        run_async(lambda: self.pm.switch(name, force=True, source="flyout", rule=f"profile:{name}"))

    def _on_ambient_clicked(self):
        enable = not bool(self.config.get("ambient_mode", False))
        self.config.set("ambient_mode", enable)
        self._ambient_btn.set_active(enable)
        hint_changed = self._ct_ambient_hint.isVisible() != enable
        self._ct_ambient_hint.setVisible(enable)
        if enable:
            self.config.set("profile_lock", False)
            self._lock_btn.set_active(False)
            self.lockStateChanged.emit(False)
            if display.is_dimmed():
                t_ms = int(self.config.get("transition_ms", 400))
                run_async(
                    lambda: display.toggle_quick_dim(transition_ms=t_ms),
                    on_result=lambda _: self.dimStateChanged.emit(False),
                )
        self._update_tooltips()
        if hint_changed:
            self._refit()
        self.ambientStateChanged.emit(enable, True)

    def _on_dim_clicked(self):
        self._monitor_fetch_gen += 1
        next_dimmed = not display.is_dimmed()
        target_b = int(display.get_quick_dim_target())
        t_ms = int(self.config.get("transition_ms", 400))
        self._dim_btn.set_active(next_dimmed)
        self._br_ani.animate_to(target_b, t_ms)
        if self._live_bus is not None:
            self._live_bus.emit_target(brightness=target_b, duration_ms=t_ms, origin="dim")

        my_gen = self._monitor_fetch_gen

        def do_dim():
            dimmed = display.toggle_quick_dim(transition_ms=t_ms)
            info = display.get_monitor_info()
            res_b = (
                info.get("brightness")
                if info and info.get("brightness") is not None
                else (display.QUICK_DIM_LEVEL if dimmed else target_b)
            )
            activity_log.log_event(
                source="flyout",
                rule="dim:on" if dimmed else "dim:off",
                brightness=res_b,
                status="success",
                detail="debug" if display.is_debug_mode() else "",
            )
            return dimmed, info

        def on_done(payload):
            if payload is None:
                return
            dimmed, info = payload
            self._dim_btn.set_active(dimmed)
            self.apply_monitor_snapshot(info, fetch_gen=my_gen)
            self.dimStateChanged.emit(dimmed)

        run_async(do_dim, on_result=on_done)

    def _on_lock_clicked(self):
        locked = self.pm.toggle_lock()
        self._lock_btn.set_active(locked)
        self._update_tooltips()
        self.lockStateChanged.emit(locked)

    def sync_toggles(self):
        """Sync ambient, moon (dim), padlock (lock) states and dynamic tooltips."""
        ambient_on = bool(self.config.get("ambient_mode", False))
        locked = self.pm.is_locked()
        dimmed = display.is_dimmed()
        self._ambient_btn.set_active(ambient_on)
        self._lock_btn.set_active(locked)
        self._dim_btn.set_active(dimmed)
        self._update_tooltips()

    def _on_settings_clicked(self):
        self.hide()
        self.settingsRequested.emit()

    def apply_monitor_snapshot(self, info, fetch_gen=None):
        self._cached_monitor = info
        if info is None:
            new_names = t("flyout.no_monitors")
        else:
            names = info.get("names") or [info.get("name", "Display")]
            new_names = "\n".join(str(n) for n in names)
        names_changed = new_names != self._monitor_names_label.text()
        if names_changed:
            self._monitor_names_label.setText(new_names)
        if (
            info is not None
            and info.get("brightness") is not None
            and (fetch_gen is None or fetch_gen == self._monitor_fetch_gen)
            and not self._br_ani.is_running()
        ):
            val = int(max(0, min(100, info["brightness"])))
            set_slider_value_silently(self._br_slider, val)
            self._br_value.setText(f"{val}%")
        if names_changed:
            self._refit()

    def refresh_state(self):
        """Refresh labels, sliders, ambient hint, toggles, tooltips, and profile pills in-place."""
        layout_changed = False
        new_dbg = display.is_debug_mode()
        if self._debug_banner.isVisible() != new_dbg:
            self._debug_banner.setVisible(new_dbg)
            layout_changed = True
        self._debug_banner.label.setText(t("debug.banner"))
        self._br_title.setText(t("displays.brightness"))
        self._ct_title.setText(t("tray.colour_temp"))

        ambient_on = bool(self.config.get("ambient_mode", False))
        self._ct_ambient_hint.setText(t("general.ambient_override_hint"))
        if self._ct_ambient_hint.isVisible() != ambient_on:
            self._ct_ambient_hint.setVisible(ambient_on)
            layout_changed = True

        self.sync_toggles()

        kelvin = int(display.get_colour_temperature())
        if not self._ct_ani.is_running():
            if self._live_bus is not None and self._live_bus.last_colour_temp is not None:
                k_disp = int(self._live_bus.last_colour_temp)
            else:
                k_disp = kelvin
            set_slider_value_silently(self._ct_slider, _kelvin_to_tick(k_disp))
            self._ct_value.setText(f"{k_disp}K")

        if not self._br_ani.is_running():
            if self._live_bus is not None and self._live_bus.last_brightness is not None:
                b_val = int(max(0, min(100, self._live_bus.last_brightness)))
                set_slider_value_silently(self._br_slider, b_val)
                self._br_value.setText(f"{b_val}%")
            else:
                mon = display.get_cached_monitor_info()
                if mon is not None and mon.get("brightness") is not None:
                    b_val = int(max(0, min(100, mon["brightness"])))
                    set_slider_value_silently(self._br_slider, b_val)
                    self._br_value.setText(f"{b_val}%")

        if self._sync_profile_chips():
            layout_changed = True
        if layout_changed:
            self._refit()

    def refresh_monitors_async(self):
        """Fetch latest monitor names and brightness asynchronously (ignoring stale results)."""
        if self._refreshing:
            return
        self._refreshing = True
        my_gen = self._monitor_fetch_gen

        def on_done(info):
            self._refreshing = False
            self.apply_monitor_snapshot(info, fetch_gen=my_gen)

        def on_err(_):
            self._refreshing = False

        run_async(display.get_monitor_info, on_result=on_done, on_error=on_err)

    def toggle_popup(self, tray_rect=None):
        """Show flyout sliding smoothly in from right-to-left with 250ms dismiss debounce."""
        if self.isVisible():
            self.hide()
            return
        if time.monotonic() - self._last_hide_time < 0.25:
            return

        self.refresh_state()
        if self._cached_monitor is not None:
            self.apply_monitor_snapshot(self._cached_monitor)
        elif display.is_debug_mode():
            self.apply_monitor_snapshot(display.get_monitor_info())
        self.refresh_monitors_async()

        self._stop_open_animation()
        end_x, end_y, w, h = self._compute_anchor_rect(tray_rect)
        start_pos = QPoint(end_x + _SLIDE_OFFSET_PX, end_y)
        end_pos = QPoint(end_x, end_y)

        self.setGeometry(start_pos.x(), start_pos.y(), w, h)
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()

        group = QParallelAnimationGroup(self)
        pos_ani = QPropertyAnimation(self, b"pos", group)
        pos_ani.setDuration(200)
        pos_ani.setStartValue(start_pos)
        pos_ani.setEndValue(end_pos)
        pos_ani.setEasingCurve(QEasingCurve.OutCubic)
        group.addAnimation(pos_ani)

        fade_ani = QPropertyAnimation(self, b"windowOpacity", group)
        fade_ani.setDuration(180)
        fade_ani.setStartValue(0.0)
        fade_ani.setEndValue(1.0)
        fade_ani.setEasingCurve(QEasingCurve.OutCubic)
        group.addAnimation(fade_ani)

        def _on_done():
            try:
                self.move(end_pos)
                self.setWindowOpacity(1.0)
            except RuntimeError:
                pass
            if self._open_ani is group:
                self._open_ani = None

        group.finished.connect(_on_done)
        self._open_ani = group
        group.start()

    def showEvent(self, event):
        super().showEvent(event)
        for s in (self._br_slider, self._ct_slider):
            if hasattr(s, "_adjustHandlePos"):
                s._adjustHandlePos()

    def hideEvent(self, event):
        self._hide_tip()
        self._stop_open_animation()
        self._last_hide_time = time.monotonic()
        super().hideEvent(event)
