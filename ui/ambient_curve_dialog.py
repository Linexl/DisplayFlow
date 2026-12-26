"""
DisplayFlow — Interactive 24-Hour Ambient Colour Temperature Curve Dialog
Visualizes and edits the 24-hour colour temperature curve (X: 00:00–24:00,
Y: 1200K–6500K in 50K steps) with top-right presets and a persistent 'Custom'
profile (initialized to all 6500K). Dragging any node switches to 'Custom'.
"""

import datetime
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    CaptionLabel,
    CardWidget,
    ComboBox,
    MessageBoxBase,
    SubtitleLabel,
    isDarkTheme,
    qconfig,
)

import display
from i18n import t
from scheduler import (
    AMBIENT_CT_MAX,
    AMBIENT_CT_MIN,
    AMBIENT_CT_STEP,
    AMBIENT_CURVE_PRESETS,
    AMBIENT_PRESET_ORDER,
    DEFAULT_AMBIENT_CUSTOM_POINTS,
    build_solar_curve_points,
    evaluate_ambient_curve,
    normalize_curve_points,
    snap_kelvin,
)


def _kelvin_qcolor(kelvin, alpha=255):
    r, g, b = display.kelvin_to_rgb(max(AMBIENT_CT_MIN, min(AMBIENT_CT_MAX, float(kelvin))))
    # Slightly boost warmth saturation so the curve reads vividly against dark & light surfaces
    return QColor(int(r * 255), int(g * 255), int(b * 255), int(alpha))


class _AmbientCurveCanvas(QWidget):
    """Interactive 24-hour periodic cubic curve canvas with 50K Y-axis snapping."""

    curveEdited = Signal(list)

    _PAD_LEFT = 58
    _PAD_RIGHT = 24
    _PAD_TOP = 28
    _PAD_BOTTOM = 34
    _Y_TICKS = (6500, 5500, 4500, 3500, 2500, 1500)
    _X_TICKS = (0, 4, 8, 12, 16, 20, 24)

    def __init__(self, points, parent=None):
        super().__init__(parent)
        self._points = normalize_curve_points(points)
        self._drag_hour = None
        self._hover_idx = None  # 0..24 (24 mirrors 0)
        self._active_idx = None
        self.setMinimumSize(600, 280)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        qconfig.themeChanged.connect(self._on_theme_changed)
        self.destroyed.connect(self._disconnect_theme)

    def _on_theme_changed(self, _):
        try:
            self.update()
        except RuntimeError:
            pass

    def _disconnect_theme(self, *_):
        try:
            qconfig.themeChanged.disconnect(self._on_theme_changed)
        except (RuntimeError, TypeError):
            pass

    def points(self):
        return list(self._points)

    def set_points(self, points):
        self._points = normalize_curve_points(points)
        self.update()

    def _plot_rect(self):
        return QRectF(
            self._PAD_LEFT,
            self._PAD_TOP,
            max(10.0, self.width() - self._PAD_LEFT - self._PAD_RIGHT),
            max(10.0, self.height() - self._PAD_TOP - self._PAD_BOTTOM),
        )

    def _hour_to_x(self, hour_float, plot=None):
        plot = plot or self._plot_rect()
        return plot.left() + (float(hour_float) / 24.0) * plot.width()

    def _kelvin_to_y(self, kelvin, plot=None):
        plot = plot or self._plot_rect()
        ratio = (float(kelvin) - AMBIENT_CT_MIN) / float(AMBIENT_CT_MAX - AMBIENT_CT_MIN)
        ratio = max(0.0, min(1.0, ratio))
        return plot.bottom() - ratio * plot.height()

    def _x_to_nearest_idx(self, x, plot=None):
        plot = plot or self._plot_rect()
        ratio = max(0.0, min(1.0, (float(x) - plot.left()) / plot.width()))
        return int(round(ratio * 24.0))

    def _y_to_kelvin_snapped(self, y, plot=None):
        plot = plot or self._plot_rect()
        ratio = max(0.0, min(1.0, (plot.bottom() - float(y)) / plot.height()))
        raw_k = AMBIENT_CT_MIN + ratio * (AMBIENT_CT_MAX - AMBIENT_CT_MIN)
        return snap_kelvin(raw_k)

    def _node_pos(self, idx, plot=None):
        plot = plot or self._plot_rect()
        h = int(idx)
        val = self._points[h % 24]
        return QPointF(self._hour_to_x(h, plot), self._kelvin_to_y(val, plot))

    def _apply_node_kelvin(self, idx, kelvin):
        snapped = snap_kelvin(kelvin)
        h_key = int(idx) % 24
        if self._points[h_key] == snapped:
            return
        self._points[h_key] = snapped
        self.update()
        self.curveEdited.emit(list(self._points))

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        plot = self._plot_rect()
        pos = event.position()
        idx = self._x_to_nearest_idx(pos.x(), plot)
        self._drag_hour = idx % 24
        self._active_idx = idx
        self._hover_idx = idx
        self.setCursor(Qt.ClosedHandCursor)
        node_y = self._kelvin_to_y(self._points[self._drag_hour], plot)
        if abs(pos.y() - node_y) > 10.0:
            self._apply_node_kelvin(self._drag_hour, self._y_to_kelvin_snapped(pos.y(), plot))
        else:
            self.update()
        event.accept()

    def mouseMoveEvent(self, event):
        plot = self._plot_rect()
        pos = event.position()
        if self._drag_hour is not None:
            new_k = self._y_to_kelvin_snapped(pos.y(), plot)
            # Keep active_idx on 24 if user started dragging the right endpoint
            if self._active_idx is None:
                self._active_idx = self._drag_hour
            self._hover_idx = self._active_idx
            self._apply_node_kelvin(self._drag_hour, new_k)
            event.accept()
            return

        # Hover hit-testing
        if plot.adjusted(-10, -14, 10, 14).contains(pos):
            idx = self._x_to_nearest_idx(pos.x(), plot)
            if idx != self._hover_idx:
                self._hover_idx = idx
                self.update()
            self.setCursor(Qt.SizeVerCursor)
        else:
            if self._hover_idx is not None:
                self._hover_idx = None
                self.update()
            self.setCursor(Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._drag_hour is not None:
            self._drag_hour = None
            self._active_idx = None
            self.setCursor(Qt.SizeVerCursor)
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        if self._drag_hour is None and self._hover_idx is not None:
            self._hover_idx = None
            self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event):
        if self._hover_idx is not None:
            delta_y = event.angleDelta().y()
            if delta_y != 0:
                step = AMBIENT_CT_STEP if delta_y > 0 else -AMBIENT_CT_STEP
                h_key = self._hover_idx % 24
                self._apply_node_kelvin(h_key, self._points[h_key] + step)
                event.accept()
                return
        super().wheelEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)

        dark = isDarkTheme()
        plot = self._plot_rect()

        grid_color = QColor(255, 255, 255, 22) if dark else QColor(0, 0, 0, 18)
        axis_color = QColor(255, 255, 255, 48) if dark else QColor(0, 0, 0, 42)
        text_color = QColor(205, 205, 205) if dark else QColor(85, 85, 85)
        accent = QColor("#4CC2FF") if dark else QColor("#0078D4")

        label_font = QFont(self.font())
        label_font.setPointSize(8)
        painter.setFont(label_font)

        # Horizontal Y-axis grid + Kelvin labels
        grid_pen = QPen(grid_color, 1.0, Qt.DashLine)
        for k in self._Y_TICKS:
            y = self._kelvin_to_y(k, plot)
            painter.setPen(grid_pen)
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(text_color)
            painter.drawText(
                QRectF(4, y - 9, self._PAD_LEFT - 12, 18),
                Qt.AlignRight | Qt.AlignVCenter,
                f"{k}K",
            )

        # Subtle vertical X-axis grid + time labels
        v_grid_pen = QPen(grid_color, 1.0, Qt.SolidLine)
        for h in self._X_TICKS:
            x = self._hour_to_x(h, plot)
            painter.setPen(v_grid_pen)
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            painter.setPen(text_color)
            lbl_w = 40.0
            lx = max(2.0, min(self.width() - lbl_w - 2.0, x - lbl_w / 2.0))
            painter.drawText(
                QRectF(lx, plot.bottom() + 8, lbl_w, 18),
                Qt.AlignCenter,
                f"{h:02d}:00",
            )

        # Plot border axes
        painter.setPen(QPen(axis_color, 1.0))
        painter.drawLine(plot.bottomLeft(), plot.bottomRight())
        painter.drawLine(plot.topLeft(), plot.bottomLeft())

        # Sample smooth periodic curve (every 15 minutes)
        samples = 96
        curve_path = QPainterPath()
        fill_path = QPainterPath()
        for i in range(samples + 1):
            h = (24.0 * i) / samples
            val = evaluate_ambient_curve(self._points, h)
            x = self._hour_to_x(h, plot)
            y = self._kelvin_to_y(val, plot)
            if i == 0:
                curve_path.moveTo(x, y)
                fill_path.moveTo(x, plot.bottom())
                fill_path.lineTo(x, y)
            else:
                curve_path.lineTo(x, y)
                fill_path.lineTo(x, y)
        fill_path.lineTo(plot.right(), plot.bottom())
        fill_path.closeSubpath()

        # Subtle vertical temperature gradient fill (cool blue top -> warm amber bottom)
        fill_grad = QLinearGradient(0, plot.top(), 0, plot.bottom())
        fill_grad.setColorAt(0.0, QColor(76, 194, 255, 58 if dark else 46))
        fill_grad.setColorAt(0.55, QColor(255, 200, 110, 42 if dark else 34))
        fill_grad.setColorAt(1.0, QColor(255, 130, 50, 26 if dark else 22))
        painter.setPen(Qt.NoPen)
        painter.setBrush(fill_grad)
        painter.drawPath(fill_path)

        # Warm-to-cool colour gradient along the curve stroke
        stroke_grad = QLinearGradient(0, plot.top(), 0, plot.bottom())
        stroke_grad.setColorAt(0.0, QColor("#6BCBFF") if dark else QColor("#0078D4"))
        stroke_grad.setColorAt(0.5, QColor("#FFD08A") if dark else QColor("#E09422"))
        stroke_grad.setColorAt(1.0, QColor("#FF8C3B") if dark else QColor("#C85A17"))
        painter.setPen(QPen(stroke_grad, 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(curve_path)

        # Current-time marker
        now = datetime.datetime.now()
        now_h = now.hour + now.minute / 60.0 + now.second / 3600.0
        now_k = evaluate_ambient_curve(self._points, now_h)
        nx = self._hour_to_x(now_h, plot)
        ny = self._kelvin_to_y(now_k, plot)
        now_pen = QPen(accent, 1.3, Qt.DashLine)
        painter.setPen(now_pen)
        painter.drawLine(QPointF(nx, plot.top()), QPointF(nx, plot.bottom()))

        halo = QColor(accent)
        halo.setAlpha(60)
        painter.setPen(Qt.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(nx, ny), 8.5, 8.5)
        painter.setBrush(accent)
        painter.setPen(QPen(QColor("#1E1E1E") if dark else QColor("#FFFFFF"), 1.6))
        painter.drawEllipse(QPointF(nx, ny), 4.2, 4.2)

        # 24 interactive hourly nodes + mirrored 24:00 endpoint
        focus_idx = self._active_idx if self._active_idx is not None else self._hover_idx
        node_outline = QColor("#1E1E1E") if dark else QColor("#FFFFFF")
        for idx in range(25):
            pt = self._node_pos(idx, plot)
            val = self._points[idx % 24]
            is_focus = focus_idx is not None and (idx == focus_idx or (focus_idx in (0, 24) and idx in (0, 24)))
            radius = 5.8 if is_focus else 3.4
            fill = accent if is_focus else _kelvin_qcolor(val, 240)
            painter.setPen(QPen(node_outline, 1.6 if is_focus else 1.2))
            painter.setBrush(fill)
            painter.drawEllipse(pt, radius, radius)

        # Floating readout pill for hovered/dragged node
        if focus_idx is not None:
            h_disp = int(focus_idx)
            k_disp = self._points[h_disp % 24]
            pt = self._node_pos(h_disp, plot)
            tip_text = f"{h_disp:02d}:00 · {k_disp}K"
            tip_font = QFont(self.font())
            tip_font.setPointSize(9)
            tip_font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(tip_font)
            fm = QFontMetrics(tip_font)
            pw = fm.horizontalAdvance(tip_text) + 18
            ph = fm.height() + 8
            px = max(plot.left(), min(plot.right() - pw, pt.x() - pw / 2.0))
            py = pt.y() - ph - 12
            if py < 2:
                py = pt.y() + 12
            pill_rect = QRectF(px, py, pw, ph)
            pill_bg = QColor("#2D2D2D") if dark else QColor("#FFFFFF")
            pill_border = QColor(255, 255, 255, 45) if dark else QColor(0, 0, 0, 36)
            pill_fg = QColor("#F5F5F5") if dark else QColor("#1A1A1A")
            painter.setBrush(pill_bg)
            painter.setPen(QPen(pill_border, 1.0))
            painter.drawRoundedRect(pill_rect, 6, 6)
            painter.setPen(pill_fg)
            painter.drawText(pill_rect, Qt.AlignCenter, tip_text)

        painter.end()


class AmbientCurveDialog(MessageBoxBase):
    """Modal editor for the 24-hour ambient colour temperature curve."""

    def __init__(self, config, sm=None, parent=None):
        super().__init__(parent)
        self.config = config
        self.sm = sm
        self.widget.setMinimumWidth(690)

        cfg = config.get("ambient_curve", {}) or {}
        preset = str(cfg.get("preset", "standard") or "standard").strip().lower()
        if preset not in AMBIENT_PRESET_ORDER:
            preset = "standard"
        self._preset = preset
        self._custom_points = normalize_curve_points(
            cfg.get("custom_points"),
            DEFAULT_AMBIENT_CUSTOM_POINTS,
        )

        # Header: title + live target on left, preset dropdown on top-right
        header = QHBoxLayout()
        header.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_col.addWidget(SubtitleLabel(t("ambient_curve.title"), self))
        self.current_target_label = CaptionLabel("", self)
        self.current_target_label.setTextColor("#0078D4", "#4CC2FF")
        title_col.addWidget(self.current_target_label)
        header.addLayout(title_col, 1)

        self.preset_keys = list(AMBIENT_PRESET_ORDER)
        self.preset_combo = ComboBox(self)
        self.preset_combo.setFixedWidth(155)
        self.preset_combo.addItems([self._preset_label(k) for k in self.preset_keys])
        self.preset_combo.setCurrentIndex(self.preset_keys.index(self._preset))
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        header.addWidget(self.preset_combo, 0, Qt.AlignTop)
        self.viewLayout.addLayout(header)

        # Curve canvas inside rounded Fluent card
        canvas_card = CardWidget(self)
        canvas_card.setBorderRadius(8)
        c_layout = QVBoxLayout(canvas_card)
        c_layout.setContentsMargins(10, 10, 14, 10)
        self._canvas = _AmbientCurveCanvas(self._points_for_preset(self._preset), canvas_card)
        self._canvas.curveEdited.connect(self._on_curve_edited)
        c_layout.addWidget(self._canvas)
        self.viewLayout.addWidget(canvas_card)

        self.yesButton.setText(t("common.ok"))
        self.cancelButton.setText(t("common.cancel"))

        self._update_current_target_label()

    @staticmethod
    def _preset_label(key):
        return t(f"ambient_curve.preset_{key}")

    def _points_for_preset(self, preset):
        if preset == "custom":
            return list(self._custom_points)
        if self.sm is not None and hasattr(self.sm, "get_curve_points_for_preset"):
            return self.sm.get_curve_points_for_preset(preset, custom_points=self._custom_points)
        if preset == "solar":
            return build_solar_curve_points()
        return list(AMBIENT_CURVE_PRESETS.get(preset, AMBIENT_CURVE_PRESETS["standard"]))

    def _on_preset_changed(self, idx):
        if idx < 0 or idx >= len(self.preset_keys):
            return
        self._preset = self.preset_keys[idx]
        self._canvas.set_points(self._points_for_preset(self._preset))
        self._update_current_target_label()

    def _on_curve_edited(self, edited_points):
        self._custom_points = normalize_curve_points(edited_points)
        if self._preset != "custom":
            self._preset = "custom"
            self.preset_combo.blockSignals(True)
            self.preset_combo.setCurrentIndex(self.preset_keys.index("custom"))
            self.preset_combo.blockSignals(False)
        self._update_current_target_label()

    def _update_current_target_label(self):
        now = datetime.datetime.now()
        hour_float = now.hour + now.minute / 60.0 + now.second / 3600.0
        target_k = evaluate_ambient_curve(self._canvas.points(), hour_float)
        self.current_target_label.setText(
            t("ambient_curve.current_target", time=now.strftime("%H:%M"), kelvin=target_k)
        )

    def selected_preset(self):
        return self._preset

    def custom_points(self):
        return list(self._custom_points)
