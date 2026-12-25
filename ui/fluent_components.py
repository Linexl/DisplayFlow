"""
DisplayPal — Reusable Twinkle Tray Style Fluent Components
Built on PySide6-Fluent-Widgets (WinUI 3 / Windows 11 aesthetic).
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    ComboBox,
    FluentIcon as FIF,
    IconWidget,
    IndicatorPosition,
    Slider,
    StrongBodyLabel,
    SwitchButton,
    TransparentToolButton,
    isDarkTheme,
    qconfig,
)
from i18n import t


def safe_icon(name, fallback=FIF.SETTING):
    """Safely look up a FluentIcon enum member across library versions."""
    return getattr(FIF, name, fallback)


def make_divider(parent=None):
    """Create a subtle hairline divider matching WinUI 3 cards."""
    line = QFrame(parent)
    line.setFixedHeight(1)
    _apply_divider_style(line)
    qconfig.themeChanged.connect(lambda _: _apply_divider_style(line))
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

    def __init__(self, title, minimum=0, maximum=100, value=50, suffix="", icon=None, parent=None):
        super().__init__(parent)
        self.setBorderRadius(8)
        self._suffix = suffix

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

        self.value_label = StrongBodyLabel(f"{int(value)}{self._suffix}", self)
        header.addWidget(self.value_label)
        layout.addLayout(header)

        self.slider = Slider(Qt.Horizontal, self)
        self.slider.setRange(int(minimum), int(maximum))
        self.slider.setValue(int(value))
        self.slider.valueChanged.connect(self._on_value_changed)
        layout.addWidget(self.slider)

    def _on_value_changed(self, value):
        self.value_label.setText(f"{int(value)}{self._suffix}")
        self.valueChanged.emit(int(value))

    def value(self):
        return int(self.slider.value())

    def setValue(self, value):
        self.slider.blockSignals(True)
        self.slider.setValue(int(value))
        self.value_label.setText(f"{int(value)}{self._suffix}")
        self.slider.blockSignals(False)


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
            safe_icon("CHEVRON_DOWN_MED", FIF.ARROW_DOWN),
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
        icon_name = "CHEVRON_UP_MED" if self._expanded else "CHEVRON_DOWN_MED"
        fallback = FIF.CARE_UP_SOLID if hasattr(FIF, "CARE_UP_SOLID") else FIF.SETTING
        self._chevron.setIcon(safe_icon(icon_name, fallback))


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
        qconfig.themeChanged.connect(lambda _: self._apply_style())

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
