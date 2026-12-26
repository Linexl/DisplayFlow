"""
DisplayFlow — Reusable Twinkle Tray Style Fluent Components
Built on PySide6-Fluent-Widgets (WinUI 3 / Windows 11 aesthetic).
"""

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QObject,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    ComboBox,
    FluentIcon as FIF,
    FluentIconBase,
    IconWidget,
    IndicatorPosition,
    MessageBoxBase,
    PushButton,
    Slider,
    StrongBodyLabel,
    SubtitleLabel,
    SwitchButton,
    Theme,
    TransparentToolButton,
    isDarkTheme,
    qconfig,
)
from qfluentwidgets.common.icon import SvgIconEngine, drawSvgIcon
from hotkeys import format_hotkey_display, normalize_hotkey
from i18n import t


class InlineSvgFluentIcon(FluentIconBase):
    """Theme-aware inline 16x16 SVG icon compatible with FluentIconBase."""

    def __init__(self, svg_template):
        self._svg_template = svg_template

    def _resolve_color(self, theme=Theme.AUTO, color=None):
        if color is not None:
            return QColor(color).name()
        if theme == Theme.DARK or (theme == Theme.AUTO and isDarkTheme()):
            return "#FFFFFF"
        return "#000000"

    def svg_str(self, theme=Theme.AUTO, color=None):
        return self._svg_template.format(color=self._resolve_color(theme, color))

    def path(self, theme=Theme.AUTO):
        return ""

    def icon(self, theme=Theme.AUTO, color=None):
        return QIcon(SvgIconEngine(self.svg_str(theme, color)))

    def render(self, painter, rect, theme=Theme.AUTO, indexes=None, **attributes):
        svg_bytes = self.svg_str(theme, attributes.get("fill")).encode("utf-8")
        drawSvgIcon(svg_bytes, painter, rect)


DISPLAY_ICON = InlineSvgFluentIcon(
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16" fill="none">'
    '<rect x="1.5" y="2.25" width="13" height="9" rx="1.6" stroke="{color}" stroke-width="1.25" stroke-linejoin="round"/>'
    '<line x1="8" y1="11.25" x2="8" y2="13.75" stroke="{color}" stroke-width="1.25" stroke-linecap="round"/>'
    '<line x1="5" y1="13.75" x2="11" y2="13.75" stroke="{color}" stroke-width="1.25" stroke-linecap="round"/>'
    '</svg>'
)

KEYBOARD_ICON = InlineSvgFluentIcon(
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16" fill="none">'
    '<rect x="1.25" y="3.25" width="13.5" height="9.5" rx="1.75" stroke="{color}" stroke-width="1.25" stroke-linejoin="round"/>'
    '<circle cx="4.1" cy="6.1" r="0.65" fill="{color}"/>'
    '<circle cx="6.7" cy="6.1" r="0.65" fill="{color}"/>'
    '<circle cx="9.3" cy="6.1" r="0.65" fill="{color}"/>'
    '<circle cx="11.9" cy="6.1" r="0.65" fill="{color}"/>'
    '<circle cx="4.1" cy="8.3" r="0.65" fill="{color}"/>'
    '<circle cx="6.7" cy="8.3" r="0.65" fill="{color}"/>'
    '<circle cx="9.3" cy="8.3" r="0.65" fill="{color}"/>'
    '<circle cx="11.9" cy="8.3" r="0.65" fill="{color}"/>'
    '<line x1="5.0" y1="10.4" x2="11.0" y2="10.4" stroke="{color}" stroke-width="1.25" stroke-linecap="round"/>'
    '</svg>'
)

CHEVRON_DOWN_ICON = InlineSvgFluentIcon(
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none">'
    '<polyline points="6 9 12 15 18 9" stroke="{color}" stroke-width="1.65" '
    'stroke-linecap="round" stroke-linejoin="round"/>'
    '</svg>'
)

CHEVRON_UP_ICON = InlineSvgFluentIcon(
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none">'
    '<polyline points="6 15 12 9 18 15" stroke="{color}" stroke-width="1.65" '
    'stroke-linecap="round" stroke-linejoin="round"/>'
    '</svg>'
)


class SpinningPushButton(PushButton):
    """PushButton whose icon smoothly rotates in full 360-degree cycles while refreshing."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._spin_angle = 0.0
        self._spinning = False
        self._stop_requested = False

        self._spin_ani = QPropertyAnimation(self, b"spinAngle", self)
        self._spin_ani.setStartValue(0.0)
        self._spin_ani.setEndValue(360.0)
        self._spin_ani.setDuration(600)
        self._spin_ani.setEasingCurve(QEasingCurve.Linear)
        self._spin_ani.finished.connect(self._on_spin_cycle_finished)

    def get_spin_angle(self):
        return self._spin_angle

    def set_spin_angle(self, angle):
        self._spin_angle = float(angle)
        self.update()

    spinAngle = Property(float, get_spin_angle, set_spin_angle)

    def start_spinning(self):
        self._stop_requested = False
        self._spinning = True
        if self._spin_ani.state() != QPropertyAnimation.Running:
            self._spin_ani.start()

    def stop_spinning(self):
        self._stop_requested = True
        if self._spin_ani.state() != QPropertyAnimation.Running:
            self._spinning = False
            self._spin_angle = 0.0
            self.update()

    def is_spinning(self):
        return bool(self._spinning)

    def _on_spin_cycle_finished(self):
        if self._stop_requested:
            self._spinning = False
            self._spin_angle = 0.0
            self.update()
        else:
            self._spin_ani.start()

    def _drawIcon(self, icon, painter, rect, state=QIcon.Off):
        if self._spin_angle:
            painter.save()
            center = QRectF(rect).center()
            painter.translate(center)
            painter.rotate(self._spin_angle)
            painter.translate(-center)
            super()._drawIcon(icon, painter, rect, state)
            painter.restore()
        else:
            super()._drawIcon(icon, painter, rect, state)


def set_slider_value_silently(slider, value):
    """Update a qfluentwidgets Slider without emitting valueChanged while keeping handle aligned."""
    slider.blockSignals(True)
    slider.setValue(int(value))
    slider.blockSignals(False)
    if hasattr(slider, "_adjustHandlePos"):
        slider._adjustHandlePos()
    slider.update()


class SmoothSliderAnimator(QObject):
    """Smoothly animates a Slider and optional value label using ease-out cubic interpolation."""

    valueUpdated = Signal(int)

    def __init__(self, slider, label=None, fmt=None, to_slider=None, from_slider=None, parent=None):
        super().__init__(parent)
        self._slider = slider
        self._label = label
        self._fmt = fmt or str
        self._to_slider = to_slider or int
        self._from_slider = from_slider or int
        self._target = None

        self._ani = QVariantAnimation(self)
        self._ani.setEasingCurve(QEasingCurve.OutCubic)
        self._ani.valueChanged.connect(self._on_step)
        self._ani.finished.connect(self._on_finished)

    def target(self):
        return self._target

    def is_running(self):
        return self._ani.state() == QVariantAnimation.Running

    def stop(self):
        if self._ani.state() == QVariantAnimation.Running:
            self._ani.stop()
        self._target = None

    def _apply_real(self, real_val):
        tick = self._to_slider(real_val)
        disp = self._from_slider(tick)
        try:
            set_slider_value_silently(self._slider, tick)
            if self._label is not None:
                self._label.setText(self._fmt(disp))
            self.valueUpdated.emit(int(disp))
        except RuntimeError:
            pass

    def _on_step(self, val):
        try:
            real_val = int(round(float(val)))
        except (TypeError, ValueError):
            return
        self._apply_real(real_val)

    def _on_finished(self):
        tgt = self._target
        self._target = None
        if tgt is not None:
            self._apply_real(tgt)

    def animate_to(self, target_real, duration_ms=0):
        target_real = int(target_real)
        if self.is_running() and self._target == target_real:
            return
        self._ani.stop()
        try:
            start_real = int(self._from_slider(self._slider.value()))
            visible = self._slider.isVisible()
        except RuntimeError:
            return
        if duration_ms <= 0 or start_real == target_real or not visible:
            self._target = None
            self._apply_real(target_real)
            return
        self._target = target_real
        self._ani.setDuration(max(120, min(700, int(duration_ms))))
        self._ani.setStartValue(float(start_real))
        self._ani.setEndValue(float(target_real))
        self._ani.start()


def safe_icon(name, fallback=FIF.SETTING):
    """Safely look up a FluentIcon enum member across library versions."""
    return getattr(FIF, name, fallback)


def _bind_theme_changed(widget, callback):
    """Connect callback to qconfig.themeChanged and auto-disconnect on widget destruction."""
    qconfig.themeChanged.connect(callback)

    def _cleanup(*_):
        try:
            qconfig.themeChanged.disconnect(callback)
        except (RuntimeError, TypeError):
            pass

    widget.destroyed.connect(_cleanup)


def make_divider(parent=None):
    """Create a subtle hairline divider matching WinUI 3 cards."""
    line = QFrame(parent)
    line.setFixedHeight(1)
    _apply_divider_style(line)
    _bind_theme_changed(line, lambda _: _apply_divider_style(line))
    return line


def _apply_divider_style(line):
    try:
        color = "rgba(255, 255, 255, 0.08)" if isDarkTheme() else "rgba(0, 0, 0, 0.07)"
        line.setStyleSheet(f"background-color: {color}; border: none;")
    except RuntimeError:
        pass


class SettingRowCard(CardWidget):
    """Twinkle Tray style rounded settings card with title, subtitle, and right control."""

    def __init__(self, title, description="", parent=None):
        super().__init__(parent)
        self.setBorderRadius(8)

        self._outer = QHBoxLayout(self)
        self._outer.setContentsMargins(20, 14, 20, 14)
        self._outer.setSpacing(16)

        self._text_col = QVBoxLayout()
        self._text_col.setSpacing(2)

        self.title_label = BodyLabel(title, self)
        self._text_col.addWidget(self.title_label)

        self.desc_label = None
        if description:
            self.desc_label = CaptionLabel(description, self)
            self.desc_label.setWordWrap(True)
            self.desc_label.setTextColor("#666666", "#B0B0B0")
            self._text_col.addWidget(self.desc_label)

        self._outer.addLayout(self._text_col, 1)

        self.control_layout = QHBoxLayout()
        self.control_layout.setSpacing(8)
        self._outer.addLayout(self.control_layout)

    def add_control(self, widget):
        """Place a control widget on the right side of the card."""
        self.control_layout.addWidget(widget)


class SwitchRowCard(SettingRowCard):
    """Settings card with a right-aligned Fluent SwitchButton ('启用'/'关闭')."""

    toggled = Signal(bool)

    def __init__(self, title, description="", checked=False, parent=None):
        super().__init__(title, description, parent)
        self.switch = SwitchButton(
            t("common.on") if checked else t("common.off"),
            self,
            IndicatorPosition.RIGHT,
        )
        self.switch.setOnText(t("common.on"))
        self.switch.setOffText(t("common.off"))
        self.switch.setChecked(bool(checked))
        self.switch.checkedChanged.connect(self._on_changed)
        self.add_control(self.switch)

    def _on_changed(self, checked):
        self.switch.setText(t("common.on") if checked else t("common.off"))
        self.toggled.emit(checked)

    def isChecked(self):
        return self.switch.isChecked()

    def setChecked(self, checked):
        self.switch.blockSignals(True)
        self.switch.setChecked(bool(checked))
        self.switch.setText(t("common.on") if checked else t("common.off"))
        self.switch.blockSignals(False)


class ComboRowCard(SettingRowCard):
    """Settings card with a right-aligned Fluent ComboBox."""

    def __init__(self, title, description="", items=None, current=None, width=180, parent=None):
        super().__init__(title, description, parent)
        self.combo = ComboBox(self)
        self.combo.setFixedWidth(width)
        if items:
            self.combo.addItems(items)
        if current is not None and items and current in items:
            self.combo.setCurrentText(current)
        self.add_control(self.combo)


class SliderRowCard(CardWidget):
    """Card containing icon/title, bold numeric readout, and horizontal Fluent Slider."""

    valueChanged = Signal(int)

    def __init__(self, title, minimum=0, maximum=100, value=50, suffix="", icon=None, step=1, parent=None):
        super().__init__(parent)
        self.setBorderRadius(8)
        self._suffix = suffix
        self._min = int(minimum)
        self._max = int(maximum)
        self._step = max(1, int(step))
        self._max_tick = max(1, (self._max - self._min) // self._step)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        if icon is not None:
            ico = IconWidget(icon, self)
            ico.setFixedSize(16, 16)
            header.addWidget(ico)

        self.title_label = BodyLabel(title, self)
        header.addWidget(self.title_label)
        header.addStretch(1)

        snapped = self._from_slider(self._to_slider(value))
        self.value_label = StrongBodyLabel(f"{snapped}{self._suffix}", self)
        header.addWidget(self.value_label)
        layout.addLayout(header)

        self.slider = Slider(Qt.Horizontal, self)
        if self._step > 1:
            self.slider.setRange(0, self._max_tick)
            self.slider.setSingleStep(1)
            self.slider.setPageStep(2)
            self.slider.setValue(self._to_slider(value))
        else:
            self.slider.setRange(self._min, self._max)
            self.slider.setValue(int(value))
        self.slider.valueChanged.connect(self._on_value_changed)
        layout.addWidget(self.slider)

        self._animator = SmoothSliderAnimator(
            self.slider,
            label=self.value_label,
            fmt=lambda v: f"{int(v)}{self._suffix}",
            to_slider=self._to_slider,
            from_slider=self._from_slider,
            parent=self,
        )
        self.slider.sliderPressed.connect(self.stop_animation)

    def _to_slider(self, value):
        if self._step > 1:
            return max(0, min(self._max_tick, round((int(value) - self._min) / self._step)))
        return max(self._min, min(self._max, int(value)))

    def _from_slider(self, slider_val):
        if self._step > 1:
            return max(self._min, min(self._max, self._min + int(slider_val) * self._step))
        return int(slider_val)

    def _on_value_changed(self, slider_val):
        self._animator.stop()
        real_val = self._from_slider(slider_val)
        self.value_label.setText(f"{real_val}{self._suffix}")
        self.valueChanged.emit(real_val)

    def value(self):
        return self._from_slider(self.slider.value())

    def stop_animation(self):
        self._animator.stop()

    def animate_to(self, value, duration_ms=0):
        self._animator.animate_to(int(value), duration_ms)

    def setValue(self, value):
        self._animator.stop()
        tick = self._to_slider(value)
        real_val = self._from_slider(tick)
        set_slider_value_silently(self.slider, tick)
        self.value_label.setText(f"{real_val}{self._suffix}")

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self.slider, "_adjustHandlePos"):
            self.slider._adjustHandlePos()


class ExpandableRowCard(CardWidget):
    """Collapsible settings card matching Twinkle Tray's '太阳位置坐标' section."""

    def __init__(self, title, description="", expanded=False, parent=None):
        super().__init__(parent)
        self.setBorderRadius(8)
        self._expanded = expanded

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(0)

        # Clickable header
        self._header = QWidget(self)
        self._header.setCursor(Qt.PointingHandCursor)
        h_layout = QHBoxLayout(self._header)
        h_layout.setContentsMargins(20, 14, 16, 14)
        h_layout.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        self.title_label = BodyLabel(title, self._header)
        text_col.addWidget(self.title_label)
        if description:
            self.desc_label = CaptionLabel(description, self._header)
            self.desc_label.setWordWrap(True)
            self.desc_label.setTextColor("#666666", "#B0B0B0")
            text_col.addWidget(self.desc_label)
        h_layout.addLayout(text_col, 1)

        self._chevron = TransparentToolButton(
            CHEVRON_UP_ICON if expanded else CHEVRON_DOWN_ICON,
            self._header,
        )
        self._chevron.setFixedSize(28, 28)
        self._chevron.clicked.connect(self.toggle_expand)
        h_layout.addWidget(self._chevron)

        self._header.mousePressEvent = lambda e: self.toggle_expand()
        self._root_layout.addWidget(self._header)

        # Divider + body
        self._divider = make_divider(self)
        self._divider.setVisible(expanded)
        self._root_layout.addWidget(self._divider)

        self.body_widget = QWidget(self)
        self.body_layout = QVBoxLayout(self.body_widget)
        self.body_layout.setContentsMargins(20, 14, 20, 16)
        self.body_layout.setSpacing(10)
        self.body_widget.setVisible(expanded)
        self._root_layout.addWidget(self.body_widget)

    def toggle_expand(self):
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded):
        self._expanded = bool(expanded)
        self._divider.setVisible(self._expanded)
        self.body_widget.setVisible(self._expanded)
        self._chevron.setIcon(CHEVRON_UP_ICON if self._expanded else CHEVRON_DOWN_ICON)


class DebugBanner(QFrame):
    """Subtle amber banner indicating Debug / Dry-Run Mode is active."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("debugBanner")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        ico = IconWidget(safe_icon("DEVELOPER_TOOLS", FIF.INFO), self)
        ico.setFixedSize(16, 16)
        layout.addWidget(ico)

        self.label = CaptionLabel(t("debug.banner"), self)
        self.label.setWordWrap(True)
        layout.addWidget(self.label, 1)

        self._apply_style()
        _bind_theme_changed(self, lambda _: self._apply_style())

    def _apply_style(self):
        try:
            if isDarkTheme():
                self.setStyleSheet(
                    "#debugBanner { background-color: rgba(255, 185, 0, 0.16); "
                    "border: 1px solid rgba(255, 185, 0, 0.45); border-radius: 6px; }"
                )
            else:
                self.setStyleSheet(
                    "#debugBanner { background-color: rgba(255, 185, 0, 0.18); "
                    "border: 1px solid rgba(200, 140, 0, 0.45); border-radius: 6px; }"
                )
        except RuntimeError:
            pass


_QT_KEY_NAMES = {
    Qt.Key_Up: "up",
    Qt.Key_Down: "down",
    Qt.Key_Left: "left",
    Qt.Key_Right: "right",
    Qt.Key_PageUp: "page up",
    Qt.Key_PageDown: "page down",
    Qt.Key_Home: "home",
    Qt.Key_End: "end",
    Qt.Key_Insert: "insert",
    Qt.Key_Delete: "delete",
    Qt.Key_Backspace: "backspace",
    Qt.Key_Space: "space",
    Qt.Key_Return: "enter",
    Qt.Key_Enter: "enter",
    Qt.Key_Tab: "tab",
}


class _HotkeyCaptureDialog(MessageBoxBase):
    """Modal dialog capturing a new key combination; Delete unbinds, Esc cancels."""

    def __init__(self, current_combo="", parent=None):
        super().__init__(parent)
        self.result_combo = None
        self.widget.setMinimumWidth(360)

        self.viewLayout.addWidget(SubtitleLabel(t("hotkeys.dialog_title"), self))
        hint = CaptionLabel(t("hotkeys.dialog_hint"), self)
        hint.setWordWrap(True)
        hint.setTextColor("#666666", "#B0B0B0")
        self.viewLayout.addWidget(hint)

        preview_card = CardWidget(self)
        preview_card.setBorderRadius(8)
        p_layout = QHBoxLayout(preview_card)
        p_layout.setContentsMargins(16, 18, 16, 18)
        self.preview_label = StrongBodyLabel(
            format_hotkey_display(current_combo) or t("hotkeys.not_set"),
            preview_card,
        )
        self.preview_label.setAlignment(Qt.AlignCenter)
        p_layout.addWidget(self.preview_label)
        self.viewLayout.addWidget(preview_card)

        self.yesButton.hide()
        self.cancelButton.setText(t("common.cancel"))
        self.setFocusPolicy(Qt.StrongFocus)

    def showEvent(self, event):
        super().showEvent(event)
        self.setFocus(Qt.OtherFocusReason)

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()

        if key == Qt.Key_Escape:
            self.reject()
            event.accept()
            return

        # Plain Delete key clears/unbinds the hotkey
        if key == Qt.Key_Delete and not (mods & (Qt.ControlModifier | Qt.AltModifier | Qt.ShiftModifier)):
            self.result_combo = ""
            self.accept()
            event.accept()
            return

        # Ignore bare modifier keys
        if key in (
            Qt.Key_Control,
            Qt.Key_Shift,
            Qt.Key_Alt,
            Qt.Key_Meta,
            Qt.Key_AltGr,
            Qt.Key_Super_L,
            Qt.Key_Super_R,
        ):
            event.accept()
            return

        parts = []
        if mods & Qt.ControlModifier:
            parts.append("ctrl")
        if mods & Qt.AltModifier:
            parts.append("alt")
        if mods & Qt.ShiftModifier:
            parts.append("shift")
        if mods & Qt.MetaModifier:
            parts.append("win")

        key_name = _QT_KEY_NAMES.get(key)
        if not key_name:
            if Qt.Key_F1 <= key <= Qt.Key_F24:
                key_name = f"f{key - Qt.Key_F1 + 1}"
            else:
                vk = event.nativeVirtualKey()
                if 0x30 <= vk <= 0x39:
                    key_name = chr(vk)
                elif 0x41 <= vk <= 0x5A:
                    key_name = chr(vk).lower()
                else:
                    key_name = QKeySequence(key).toString().lower()

        if key_name:
            parts.append(key_name)
            self.result_combo = normalize_hotkey("+".join(parts))
            self.accept()
        event.accept()


class HotkeyEditWidget(QWidget):
    """Single clickable keycap button displaying Title Case shortcut.
    Click to open capture dialog (press Delete inside to unbind)."""

    hotkeyChanged = Signal(str)

    def __init__(self, combo="", parent=None, width=185):
        super().__init__(parent)
        self._combo = normalize_hotkey(combo)
        self._disabled_mode = False
        self._min_width = width

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.btn = PushButton(self)
        self.btn.clicked.connect(self._open_capture_dialog)
        layout.addWidget(self.btn)
        self._update_label()

    def _adjust_button_width(self, text):
        text_w = self.btn.fontMetrics().horizontalAdvance(text) + 32
        hint_w = self.btn.sizeHint().width()
        target_w = max(self._min_width, text_w, hint_w)
        self.btn.setFixedWidth(target_w)
        self.btn.updateGeometry()
        self.updateGeometry()

    def _update_label(self):
        if self._disabled_mode:
            text = t("hotkeys.disabled")
        elif self._combo:
            text = format_hotkey_display(self._combo)
        else:
            text = t("hotkeys.not_set")
        self.btn.setText(text)
        self._adjust_button_width(text)

    def hotkey(self):
        return self._combo

    def set_hotkey(self, combo):
        """Update displayed hotkey silently (no signal emitted)."""
        self._combo = normalize_hotkey(combo)
        self._update_label()

    def set_disabled_mode(self, disabled):
        """Show '已禁用' and disable interaction when global hotkeys are turned off."""
        self._disabled_mode = bool(disabled)
        self.btn.setEnabled(not self._disabled_mode)
        self._update_label()

    def _open_capture_dialog(self):
        if self._disabled_mode:
            return
        dlg = _HotkeyCaptureDialog(self._combo, self.window())
        if dlg.exec() and dlg.result_combo is not None:
            new_combo = normalize_hotkey(dlg.result_combo)
            if new_combo != self._combo:
                self._combo = new_combo
                self._update_label()
                self.hotkeyChanged.emit(new_combo)


class NotificationToast(QWidget):
    """Minimal non-focus-stealing Windows 11 Fluent mini-toast with 2s auto-dismiss."""

    _SHADOW_MARGIN = 10
    _CORNER_RADIUS = 10

    def __init__(self, icon_pixmap=None, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.ToolTip
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowDoesNotAcceptFocus
            | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(
            self._SHADOW_MARGIN,
            self._SHADOW_MARGIN,
            self._SHADOW_MARGIN,
            self._SHADOW_MARGIN,
        )
        outer.setSpacing(0)

        card = QWidget(self)
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 12, 16, 12)
        row.setSpacing(12)

        self.icon_label = QLabel(card)
        self.icon_label.setFixedSize(26, 26)
        self.icon_label.setScaledContents(True)
        if icon_pixmap is not None and not icon_pixmap.isNull():
            self.icon_label.setPixmap(icon_pixmap)
        row.addWidget(self.icon_label, 0, Qt.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        self.title_label = StrongBodyLabel("", card)
        text_col.addWidget(self.title_label)

        self.subtitle_label = CaptionLabel("", card)
        self.subtitle_label.setTextColor("#666666", "#B0B0B0")
        text_col.addWidget(self.subtitle_label)

        row.addLayout(text_col, 1)
        outer.addWidget(card)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._fade_out)

        self._fade_ani = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_ani.finished.connect(self._on_fade_finished)
        self._fading_out = False

        qconfig.themeChanged.connect(lambda _: self.update())

    def set_icon_pixmap(self, pixmap):
        if pixmap is not None and not pixmap.isNull():
            self.icon_label.setPixmap(pixmap)

    def show_message(self, title, subtitle="", duration_ms=2000):
        self._hide_timer.stop()
        self._fade_ani.stop()
        self._fading_out = False

        self.title_label.setText(str(title))
        sub_text = str(subtitle or "")
        self.subtitle_label.setText(sub_text)
        self.subtitle_label.setVisible(bool(sub_text))

        self.layout().activate()
        hint = self.sizeHint()
        w = max(210, min(360, hint.width()))
        h = hint.height()

        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = avail.right() - w - 12
            y = avail.bottom() - h - 12
            self.setGeometry(x, y, w, h)
        else:
            self.resize(w, h)

        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
            self._fade_ani.setDuration(140)
            self._fade_ani.setStartValue(0.0)
            self._fade_ani.setEndValue(1.0)
            self._fade_ani.setEasingCurve(QEasingCurve.OutCubic)
            self._fade_ani.start()
        else:
            self.setWindowOpacity(1.0)
            self.update()

        self._hide_timer.start(int(duration_ms))

    def _fade_out(self):
        if not self.isVisible():
            return
        self._fade_ani.stop()
        self._fading_out = True
        self._fade_ani.setDuration(160)
        self._fade_ani.setStartValue(self.windowOpacity())
        self._fade_ani.setEndValue(0.0)
        self._fade_ani.setEasingCurve(QEasingCurve.InCubic)
        self._fade_ani.start()

    def _on_fade_finished(self):
        if self._fading_out:
            self._fading_out = False
            self.hide()

    def dismiss_immediately(self):
        self._hide_timer.stop()
        self._fade_ani.stop()
        self._fading_out = False
        self.hide()

    def mousePressEvent(self, event):
        self._hide_timer.stop()
        self._fade_out()
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        dark = isDarkTheme()
        card_rect = QRectF(self.rect()).adjusted(
            self._SHADOW_MARGIN,
            self._SHADOW_MARGIN,
            -self._SHADOW_MARGIN,
            -self._SHADOW_MARGIN,
        )

        # Layered soft shadow drawn within widget bounds (no QGraphicsDropShadowEffect)
        for i in range(1, 5):
            alpha = (22 if dark else 14) - i * 3
            if alpha <= 0:
                continue
            shadow_rect = card_rect.adjusted(-i * 1.6, -i * 1.1 + 1.5, i * 1.6, i * 1.9 + 1.5)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(shadow_rect, self._CORNER_RADIUS + i, self._CORNER_RADIUS + i)

        # Card surface + subtle border
        bg = QColor("#2C2C2C") if dark else QColor("#F9F9F9")
        border = QColor(255, 255, 255, 24) if dark else QColor(0, 0, 0, 22)
        path = QPainterPath()
        path.addRoundedRect(card_rect, self._CORNER_RADIUS, self._CORNER_RADIUS)
        painter.fillPath(path, bg)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)
        painter.end()
