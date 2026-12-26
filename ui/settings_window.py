"""
DisplayFlow — Twinkle Tray Style Settings Window
Built with PySide6-Fluent-Widgets (FluentWindow, WinUI 3 cards, auto-save everywhere).
"""

import datetime
import json
import math
import time
import urllib.request
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QSizePolicy,
    QStackedWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    ComboBox,
    FluentIcon as FIF,
    FluentWindow,
    IndicatorPosition,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    MessageBoxBase,
    NavigationItemPosition,
    PrimaryPushButton,
    PushButton,
    ScrollArea,
    SmoothMode,
    StrongBodyLabel,
    SubtitleLabel,
    SwitchButton,
    TableWidget,
    TitleLabel,
    Theme,
    isDarkTheme,
    qconfig,
    setTheme,
    setThemeColor,
)

import activity_log
import autostart
import display
from config import DEFAULTS
from i18n import get_available_languages, load_language, t, t_profile
from tray import render_app_icon, render_app_pixmap
from ui.ambient_curve_dialog import AmbientCurveDialog
from ui.dialogs import UpdateDialog
from ui.fluent_components import (
    ComboRowCard,
    DISPLAY_ICON,
    DebugBanner,
    ExpandableRowCard,
    HotkeyEditWidget,
    KEYBOARD_ICON,
    SettingRowCard,
    SliderRowCard,
    SpinningPushButton,
    SwitchRowCard,
    make_divider,
)
from ui.workers import HardwareDispatcher, run_async
from updater import CURRENT_VERSION, GITHUB_REPO, RELEASES_PAGE_URL, check_for_update


def apply_global_theme(theme_str):
    """Apply Light, Dark, or Follow System theme with Windows 11 native blue (#0078D4)."""
    mapping = {
        "auto": Theme.AUTO,
        "light": Theme.LIGHT,
        "dark": Theme.DARK,
    }
    setTheme(mapping.get(theme_str, Theme.AUTO))
    setThemeColor("#0078D4")


def _clear_layout_now(layout):
    """Detach and hide child widgets immediately so hover/click state resets cleanly."""
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            _clear_layout_now(item.layout())


class _NewProfileDialog(MessageBoxBase):
    """Fluent modal input dialog for creating a custom profile."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.widget.setMinimumWidth(340)
        self.viewLayout.addWidget(SubtitleLabel(t("profiles.new_profile_title"), self))
        self.viewLayout.addWidget(CaptionLabel(t("profiles.new_profile_prompt"), self))
        self.name_edit = LineEdit(self)
        self.name_edit.setPlaceholderText(t("profiles.new_profile_prompt"))
        self.viewLayout.addWidget(self.name_edit)
        self.yesButton.setText(t("common.ok"))
        self.cancelButton.setText(t("common.cancel"))

    def get_name(self):
        return self.name_edit.text().strip()


class _BaseSettingsPage(ScrollArea):
    """Base scrollable page with fast native scrolling and optional CLI debug banner."""

    def __init__(self, object_name, title_text, subtitle_text="", parent=None):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        if hasattr(self, "enableTransparentBackground"):
            try:
                self.enableTransparentBackground()
            except Exception:
                pass

        # Disable sluggish SmoothScroll animation so mouse wheel feels crisp & native
        if hasattr(self, "scrollDelagate"):
            try:
                self.scrollDelagate.verticalSmoothScroll.setSmoothMode(SmoothMode.NO_SMOOTH)
                self.scrollDelagate.horizonSmoothScroll.setSmoothMode(SmoothMode.NO_SMOOTH)
            except Exception:
                pass
        self.verticalScrollBar().setSingleStep(36)

        self.container = QWidget(self)
        self.v_layout = QVBoxLayout(self.container)
        self.v_layout.setContentsMargins(36, 28, 36, 36)
        self.v_layout.setSpacing(12)
        self.setWidget(self.container)

        self.debug_banner = DebugBanner(self.container)
        self.debug_banner.setVisible(display.is_debug_mode())
        self.v_layout.addWidget(self.debug_banner)

        self.page_title = TitleLabel(title_text, self.container)
        self.v_layout.addWidget(self.page_title)

        if subtitle_text:
            self.page_subtitle = CaptionLabel(subtitle_text, self.container)
            self.page_subtitle.setWordWrap(True)
            self.page_subtitle.setTextColor("#666666", "#B0B0B0")
            self.v_layout.addWidget(self.page_subtitle)

        self.v_layout.addSpacing(4)


class _GeneralPage(_BaseSettingsPage):
    def __init__(self, win):
        super().__init__("generalPage", t("settings.tabs.general"), parent=win)
        self.win = win

        # Autostart
        self.autostart_card = SwitchRowCard(
            t("general.start_windows"),
            t("general.start_windows_desc"),
            checked=win.config.get("auto_start", False),
            parent=self.container,
        )
        self.autostart_card.toggled.connect(self._on_autostart)
        self.v_layout.addWidget(self.autostart_card)

        # Notifications
        self.notif_card = SwitchRowCard(
            t("general.notifications"),
            t("general.notifications_desc"),
            checked=win.config.get("notifications_enabled", True),
            parent=self.container,
        )
        self.notif_card.toggled.connect(lambda v: win.config.set("notifications_enabled", v))
        self.v_layout.addWidget(self.notif_card)

        # Ambient mode (with curve editor button placed before the switch)
        self.ambient_card = SwitchRowCard(
            t("general.ambient"),
            t("general.ambient_desc"),
            checked=win.config.get("ambient_mode", False),
            parent=self.container,
        )
        self.ambient_curve_btn = PushButton(t("general.ambient_curve_btn"), self.ambient_card)
        self.ambient_curve_btn.clicked.connect(self._open_ambient_curve_dialog)
        self.ambient_card.control_layout.insertWidget(0, self.ambient_curve_btn)
        self.ambient_card.toggled.connect(self._on_ambient_toggle)
        self.v_layout.addWidget(self.ambient_card)

        # Language (includes Follow System option, selected by exact code index)
        langs = get_available_languages()
        self._lang_codes = ["auto"] + [code for code, _ in langs]
        self._lang_names = [t("general.language_auto")] + [name for _, name in langs]
        cur_code = win.config.get("language", "auto")
        if cur_code not in self._lang_codes:
            cur_code = "auto"
        cur_idx = self._lang_codes.index(cur_code)
        self.lang_card = ComboRowCard(
            t("general.language"),
            items=self._lang_names,
            current=self._lang_names[cur_idx],
            width=180,
            parent=self.container,
        )
        self.lang_card.combo.setCurrentIndex(cur_idx)
        self.lang_card.combo.currentIndexChanged.connect(self._on_lang_change)
        self.v_layout.addWidget(self.lang_card)

        # Theme (Twinkle Tray style)
        self._theme_items = [
            ("auto", t("general.theme_auto")),
            ("light", t("general.theme_light")),
            ("dark", t("general.theme_dark")),
        ]
        cur_theme = win.config.get("theme", "auto")
        cur_theme_idx = next((i for i, (c, _) in enumerate(self._theme_items) if c == cur_theme), 0)
        self.theme_card = ComboRowCard(
            t("general.theme"),
            items=[lbl for _, lbl in self._theme_items],
            current=self._theme_items[cur_theme_idx][1],
            width=180,
            parent=self.container,
        )
        self.theme_card.combo.setCurrentIndex(cur_theme_idx)
        self.theme_card.combo.currentIndexChanged.connect(self._on_theme_change)
        self.v_layout.addWidget(self.theme_card)

        # Mica blur toggle
        self.mica_card = SwitchRowCard(
            t("general.mica"),
            t("general.mica_desc"),
            checked=win.config.get("mica_enabled", True),
            parent=self.container,
        )
        self.mica_card.toggled.connect(self._on_mica_toggle)
        self.v_layout.addWidget(self.mica_card)

        self.v_layout.addStretch(1)

    def _on_autostart(self, enabled):
        self.win.config.set("auto_start", enabled)
        run_async(lambda: autostart.sync_autostart(self.win.config))

    def _open_ambient_curve_dialog(self):
        dlg = AmbientCurveDialog(self.win.config, sm=self.win.sm, parent=self.win)
        if dlg.exec():
            self.win.config.set(
                "ambient_curve",
                {
                    "preset": dlg.selected_preset(),
                    "custom_points": dlg.custom_points(),
                },
            )
            self.win.show_info(t("ambient_curve.saved"))
            if self.win.config.get("ambient_mode", False):
                if self.win._on_ambient_curve_applied:
                    self.win._on_ambient_curve_applied()
                elif self.win.sm:
                    sm = self.win.sm
                    run_async(sm.apply_ambient_now, on_result=lambda _: self.win.refresh_displays_if_visible())

    def _on_ambient_toggle(self, enabled):
        self.win.config.set("ambient_mode", enabled)
        if enabled:
            self.win.config.set("profile_lock", False)
            if display.is_dimmed():
                t_ms = int(self.win.config.get("transition_ms", 400))
                run_async(lambda: display.toggle_quick_dim(transition_ms=t_ms))
        self.win.sync_ambient_hints(enabled)
        if self.win._on_ambient_toggled:
            try:
                self.win._on_ambient_toggled(enabled, True)
            except TypeError:
                self.win._on_ambient_toggled(enabled)
        elif enabled and self.win.sm:
            sm = self.win.sm
            run_async(sm.apply_ambient_now, on_result=lambda _: self.win.refresh_displays_if_visible())
        elif not enabled:
            prof = self.win.config.get_profile(self.win.pm.get_active()) or {}
            target_k = int(prof.get("colour_temp", 6500))
            t_ms = int(self.win.config.get("transition_ms", 400))
            run_async(
                lambda: display.transition_colour_temperature(target_k, transition_ms=t_ms),
                on_result=lambda _: self.win.refresh_displays_if_visible(),
            )
        self.win.refresh_displays_if_visible()

    def _on_lang_change(self, idx):
        if idx < 0 or idx >= len(self._lang_codes):
            return
        code = self._lang_codes[idx]
        if code == self.win.config.get("language", "auto"):
            return
        self.win.config.set("language", code)
        load_language(code)
        name = self._lang_names[idx]
        if self.win._on_language_changed:
            QTimer.singleShot(10, lambda: self.win._on_language_changed(name))

    def _on_theme_change(self, idx):
        if idx < 0 or idx >= len(self._theme_items):
            return
        code = self._theme_items[idx][0]
        self.win.config.set("theme", code)
        apply_global_theme(code)

    def _on_mica_toggle(self, enabled):
        self.win.config.set("mica_enabled", enabled)
        self.win.apply_mica(enabled)


class _DraggableProfileBar(QWidget):
    """Wrapping horizontal bar of profile buttons supporting drag-to-reorder."""

    profileSelected = Signal(str)
    orderChanged = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._order = []
        self._selected_key = None
        self._buttons = {}
        self._animations = {}
        self._h_spacing = 6
        self._v_spacing = 6
        self._row_height = 32
        self._drag_key = None
        self._drag_btn = None
        self._press_global = None
        self._press_btn_pos = None
        self._dragging = False
        self._initial_order = None

        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(self._row_height)

    def _stop_animation(self, btn):
        ani = self._animations.pop(btn, None)
        if ani is not None:
            ani.stop()
            ani.deleteLater()

    def _stop_all_animations(self):
        for btn in list(self._animations.keys()):
            self._stop_animation(btn)

    def set_profiles(self, keys, selected_key):
        self._stop_all_animations()
        self._drag_key = None
        self._drag_btn = None
        self._press_global = None
        self._press_btn_pos = None
        self._dragging = False
        self._initial_order = None

        for btn in self._buttons.values():
            btn.removeEventFilter(self)
            btn.setParent(None)
            btn.hide()
            btn.deleteLater()
        self._buttons.clear()

        self._order = list(keys)
        self._selected_key = selected_key

        for key in self._order:
            btn_cls = PrimaryPushButton if key == selected_key else PushButton
            btn = btn_cls(t_profile(key), self)
            btn.setFixedHeight(self._row_height)
            btn.setCursor(Qt.OpenHandCursor if len(self._order) > 1 else Qt.PointingHandCursor)
            btn.installEventFilter(self)
            btn.clicked.connect(lambda checked=False, k=key: self.profileSelected.emit(k))
            btn.show()
            self._buttons[key] = btn

        self._relayout(animate=False)

    def _compute_slots(self, order, avail_width):
        avail_width = max(int(avail_width), 120)
        x = 0
        y = 0
        h = self._row_height
        slots = {}
        for k in order:
            btn = self._buttons.get(k)
            if btn is None:
                continue
            w = max(56, btn.sizeHint().width())
            if x > 0 and x + w > avail_width:
                x = 0
                y += h + self._v_spacing
            slots[k] = QRect(x, y, w, h)
            x += w + self._h_spacing
        total_height = (y + h) if order else h
        return slots, total_height

    def _relayout(self, animate=False, skip_key=None):
        avail_w = self.width() or self.sizeHint().width() or 360
        slots, total_height = self._compute_slots(self._order, avail_w)
        if self.height() != total_height or self.minimumHeight() != total_height:
            self.setFixedHeight(total_height)

        for k, rect in slots.items():
            btn = self._buttons.get(k)
            if btn is None:
                continue
            btn.resize(rect.size())
            if k == skip_key:
                continue
            target_pos = rect.topLeft()
            if animate and btn.pos() != target_pos:
                self._stop_animation(btn)
                ani = QPropertyAnimation(btn, b"pos", self)
                ani.setDuration(110)
                ani.setStartValue(btn.pos())
                ani.setEndValue(target_pos)
                ani.setEasingCurve(QEasingCurve.OutCubic)
                ani.finished.connect(lambda b=btn, a=ani: self._on_anim_finished(b, a))
                self._animations[btn] = ani
                ani.start()
            else:
                self._stop_animation(btn)
                btn.move(target_pos)

    def _on_anim_finished(self, btn, ani):
        if self._animations.get(btn) is ani:
            self._animations.pop(btn, None)
        ani.deleteLater()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout(animate=False, skip_key=self._drag_key if self._dragging else None)

    def eventFilter(self, obj, event):
        if obj not in self._buttons.values():
            return super().eventFilter(obj, event)

        etype = event.type()
        if etype == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            if len(self._order) > 1:
                for k, btn in self._buttons.items():
                    if btn is obj:
                        self._drag_key = k
                        self._drag_btn = obj
                        self._press_global = event.globalPosition().toPoint()
                        self._press_btn_pos = obj.pos()
                        self._dragging = False
                        self._initial_order = list(self._order)
                        break
            return False

        if (
            etype == QEvent.MouseMove
            and self._drag_btn is obj
            and (event.buttons() & Qt.LeftButton)
        ):
            delta = event.globalPosition().toPoint() - self._press_global
            if not self._dragging:
                if abs(delta.x()) + abs(delta.y()) < max(6, QApplication.startDragDistance()):
                    return False
                self._dragging = True
                self._stop_animation(obj)
                obj.isPressed = False
                obj.setDown(False)
                obj.update()
                obj.setCursor(Qt.ClosedHandCursor)
                obj.raise_()

            new_x = max(0, min(self._press_btn_pos.x() + delta.x(), max(0, self.width() - obj.width())))
            new_y = max(0, min(self._press_btn_pos.y() + delta.y(), max(0, self.height() - obj.height())))
            obj.move(new_x, new_y)

            cx = new_x + obj.width() / 2.0
            cy = new_y + obj.height() / 2.0
            avail_w = self.width() or self.sizeHint().width() or 360

            cur_slots, _ = self._compute_slots(self._order, avail_w)
            cur_center = cur_slots[self._drag_key].center()
            cur_dist = math.hypot(cx - cur_center.x(), cy - cur_center.y())
            cur_idx = self._order.index(self._drag_key)

            best_idx = cur_idx
            best_dist = cur_dist
            best_order = self._order

            base_without = [k for k in self._order if k != self._drag_key]
            for j in range(len(self._order)):
                if j == cur_idx:
                    continue
                cand = list(base_without)
                cand.insert(j, self._drag_key)
                cand_slots, _ = self._compute_slots(cand, avail_w)
                cand_center = cand_slots[self._drag_key].center()
                d = math.hypot(cx - cand_center.x(), cy - cand_center.y())
                if d < best_dist:
                    best_dist = d
                    best_idx = j
                    best_order = cand

            if best_idx != cur_idx and best_dist < cur_dist - 6.0:
                self._order = best_order
                self._relayout(animate=True, skip_key=self._drag_key)
            return True

        if etype == QEvent.MouseButtonRelease and self._drag_btn is obj:
            if self._dragging:
                was_changed = self._order != self._initial_order
                final_order = list(self._order)
                self._dragging = False
                self._drag_btn = None
                self._drag_key = None
                self._initial_order = None
                obj.setCursor(Qt.OpenHandCursor)
                obj.isPressed = False
                obj.setDown(False)
                obj.update()
                obj.raise_()
                self._relayout(animate=True)
                if was_changed:
                    self.orderChanged.emit(final_order)
                return True
            else:
                self._drag_btn = None
                self._drag_key = None
                self._initial_order = None
                return False

        return super().eventFilter(obj, event)


class _ProfilesPage(_BaseSettingsPage):
    def __init__(self, win):
        super().__init__(
            "profilesPage",
            t("settings.tabs.profiles"),
            t("profiles.subtitle"),
            parent=win,
        )
        self.win = win
        self._current_key = None
        self._loading = False

        # Debounced auto-save timer for slider changes
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(150)
        self._autosave_timer.timeout.connect(self._persist_current_profile)

        # Selector bar using crisp draggable Fluent buttons (no SegmentedWidget hover bug)
        sel_card = CardWidget(self.container)
        sel_card.setBorderRadius(8)
        sel_layout = QHBoxLayout(sel_card)
        sel_layout.setContentsMargins(16, 12, 16, 12)
        sel_layout.setSpacing(8)

        self._profile_bar = _DraggableProfileBar(sel_card)
        self._profile_bar.profileSelected.connect(self._select_profile)
        self._profile_bar.orderChanged.connect(self._on_profiles_reordered)
        sel_layout.addWidget(self._profile_bar, 1)

        add_btn = PushButton(FIF.ADD, t("profiles.add"), sel_card)
        add_btn.clicked.connect(self._add_profile)
        sel_layout.addWidget(add_btn, 0, Qt.AlignTop)

        del_btn = PushButton(FIF.DELETE, t("profiles.delete"), sel_card)
        del_btn.clicked.connect(self._delete_profile)
        sel_layout.addWidget(del_btn, 0, Qt.AlignTop)
        self.v_layout.addWidget(sel_card)

        # Brightness slider card (auto-save)
        self.brightness_card = SliderRowCard(
            t("profiles.brightness"),
            0, 100, 70, suffix="%",
            icon=FIF.BRIGHTNESS,
            parent=self.container,
        )
        self.brightness_card.valueChanged.connect(lambda _: self._schedule_autosave())
        self.v_layout.addWidget(self.brightness_card)

        # Colour temperature slider card (preset value only, auto-save)
        self.temp_card = SliderRowCard(
            t("profiles.colour_temp"),
            1200, 6500, 6500, suffix="K",
            icon=FIF.CONSTRACT,
            step=50,
            parent=self.container,
        )
        self.temp_card.valueChanged.connect(lambda _: self._schedule_autosave())
        self.v_layout.addWidget(self.temp_card)

        # Refresh rate (async populated, auto-save on change; 0 = highest available)
        self._refresh_values = [0]
        self._max_refresh_rate = None
        self.refresh_card = ComboRowCard(
            t("profiles.refresh_rate"),
            items=[t("profiles.highest_refresh_unknown")],
            current=t("profiles.highest_refresh_unknown"),
            width=180,
            parent=self.container,
        )
        self.refresh_card.combo.currentIndexChanged.connect(lambda _: self._on_refresh_changed())
        self.v_layout.addWidget(self.refresh_card)

        # Hotkey card (single keycap button; shows '已禁用' when global hotkeys are off)
        self.hotkey_card = SettingRowCard(t("profiles.hotkey"), parent=self.container)
        self.hotkey_widget = HotkeyEditWidget("", parent=self.hotkey_card)
        self.hotkey_widget.hotkeyChanged.connect(self._on_hotkey_changed)
        self.hotkey_card.add_control(self.hotkey_widget)
        hk_enabled = bool(win.config.get("hotkeys_enabled", True))
        self.hotkey_widget.set_disabled_mode(not hk_enabled)
        self.hotkey_card.setEnabled(hk_enabled)
        self.v_layout.addWidget(self.hotkey_card)

        # Utility buttons (merged single Restore Default Profiles button, auto-save everywhere)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.apply_btn = PrimaryPushButton(t("profiles.apply_now"), self.container)
        self.apply_btn.clicked.connect(self._apply_current_profile)
        actions.addWidget(self.apply_btn)

        actions.addStretch(1)

        self.restore_btn = PushButton(t("profiles.restore_defaults"), self.container)
        self.restore_btn.clicked.connect(self._restore_all_defaults)
        actions.addWidget(self.restore_btn)
        self.v_layout.addLayout(actions)

        self.v_layout.addStretch(1)

        self._rebuild_selector()
        self._load_refresh_rates_async()

    def _load_refresh_rates_async(self):
        def fetch():
            return display.get_available_refresh_rates()

        def apply(rates):
            try:
                self._loading = True
                if rates:
                    max_rate = max(rates)
                    self._max_refresh_rate = max_rate
                    top_label = t("profiles.highest_refresh", rate=max_rate)
                    other_rates = [r for r in rates if r != max_rate]
                else:
                    self._max_refresh_rate = None
                    top_label = t("profiles.highest_refresh_unknown")
                    other_rates = []
                self._refresh_values = [0] + other_rates
                options = [top_label] + [f"{r} Hz" for r in other_rates]
                self.refresh_card.combo.blockSignals(True)
                self.refresh_card.combo.clear()
                self.refresh_card.combo.addItems(options)
                self.refresh_card.combo.blockSignals(False)
                self._loading = False
                if self._current_key:
                    self._load_profile_into_ui(self._current_key)
            except RuntimeError:
                self._loading = False

        run_async(fetch, on_result=apply)

    def _rebuild_selector(self, select_key=None):
        keys = self.win.pm.get_profile_names()
        if not keys:
            return
        target = select_key if (select_key and select_key in keys) else keys[0]
        self._current_key = target

        self._profile_bar.set_profiles(keys, target)
        self._load_profile_into_ui(target)

    def _on_profiles_reordered(self, ordered_keys):
        self.win.config.reorder_profiles(ordered_keys)
        self.win.notify_profiles_changed()

    def update_apply_button_state(self):
        try:
            if not self._current_key:
                return
            is_active = self._current_key == self.win.pm.get_active()
            self.apply_btn.setText(t("profiles.active") if is_active else t("profiles.apply_now"))
            self.apply_btn.setEnabled(not is_active)
        except RuntimeError:
            pass

    def _select_profile(self, key):
        if key == self._current_key:
            return
        if self._autosave_timer.isActive():
            self._autosave_timer.stop()
            self._persist_current_profile()
        self._rebuild_selector(select_key=key)

    def _load_profile_into_ui(self, key):
        profile = self.win.config.get_profile(key)
        if not profile:
            return
        self._loading = True
        self.brightness_card.setValue(profile.get("brightness", 70))
        self.temp_card.setValue(profile.get("colour_temp", 6500))
        self.hotkey_widget.set_hotkey(profile.get("hotkey", ""))
        rr = int(profile.get("refresh_rate", 0) or 0)
        if rr <= 0 or (self._max_refresh_rate and rr == self._max_refresh_rate):
            idx = 0
        elif rr in self._refresh_values:
            idx = self._refresh_values.index(rr)
        else:
            idx = 0
        self.refresh_card.combo.blockSignals(True)
        self.refresh_card.combo.setCurrentIndex(idx)
        self.refresh_card.combo.blockSignals(False)
        self._loading = False
        self.update_apply_button_state()

    def sync_profile_hotkey(self, key, combo):
        """Called by HotkeysPage to keep the displayed hotkey in sync."""
        if key == self._current_key:
            self.hotkey_widget.set_hotkey(combo)

    def set_hotkeys_enabled(self, enabled):
        """Sync global hotkey master switch state to this page's hotkey box."""
        enabled = bool(enabled)
        self.hotkey_widget.set_disabled_mode(not enabled)
        self.hotkey_card.setEnabled(enabled)

    def _schedule_autosave(self):
        if self._loading or not self._current_key:
            return
        self._autosave_timer.start()

    def _on_refresh_changed(self):
        if self._loading or not self._current_key:
            return
        self._persist_current_profile()

    def _on_hotkey_changed(self, combo):
        if self._loading or not self._current_key:
            return
        name = self._current_key
        profile = self.win.config.get_profile(name) or {}
        profile["hotkey"] = combo
        self.win.config.set_profile(name, profile)
        if self.win.hk:
            hk = self.win.hk
            run_async(hk.reload)
        self.win.hotkeys_page.sync_profile_hotkey(name, combo)
        if self.win._on_profiles_changed:
            self.win._on_profiles_changed()

    def _persist_current_profile(self, apply_if_active=True):
        if not self._current_key:
            return
        name = self._current_key
        idx = self.refresh_card.combo.currentIndex()
        rr = self._refresh_values[idx] if 0 <= idx < len(self._refresh_values) else 0
        profile = {
            "brightness": self.brightness_card.value(),
            "colour_temp": self.temp_card.value(),
            "hotkey": self.hotkey_widget.hotkey(),
            "refresh_rate": rr,
        }
        self.win.config.set_profile(name, profile)

        # If editing the currently active profile, apply asynchronously without bogus lock-skip logs
        if apply_if_active and name == self.win.pm.get_active():
            run_async(lambda: self.win.pm.apply_active_edits(name))

    def _apply_current_profile(self):
        if not self._current_key:
            return
        name = self._current_key
        if name == self.win.pm.get_active():
            self.update_apply_button_state()
            return
        if self._autosave_timer.isActive():
            self._autosave_timer.stop()
        self._persist_current_profile(apply_if_active=False)
        self.apply_btn.setEnabled(False)
        self.apply_btn.setText(t("profiles.active"))
        run_async(
            lambda: self.win.pm.switch(name, force=True, source="manual", rule=f"profile:{name}"),
            on_result=lambda _: self.update_apply_button_state(),
        )

    def _add_profile(self):
        dlg = _NewProfileDialog(self.win)
        if not dlg.exec():
            return
        name = dlg.get_name()
        if not name:
            return
        if self.win.config.get_profile(name) or any(
            t_profile(k) == name for k in self.win.pm.get_profile_names()
        ):
            self.win.show_warning(t("profiles.already_exists", name=name))
            return
        new_profile = {"brightness": 70, "colour_temp": 6500, "hotkey": "", "refresh_rate": 0}
        self.win.config.set_profile(name, new_profile)
        # Select newly created profile by default!
        self._rebuild_selector(select_key=name)
        self.win.notify_profiles_changed()
        if self.win.hk:
            hk = self.win.hk
            run_async(hk.reload)
        self.win.show_info(t("profiles.created", name=name))

    def _delete_profile(self):
        if not self._current_key:
            return
        name = self._current_key
        profiles = self.win.config.get_all_profiles()
        if len(profiles) <= 1:
            self.win.show_warning(t("profiles.cannot_delete_last"))
            return
        if name in profiles:
            del profiles[name]
            self.win.config.set("profiles", profiles)

        remaining = list(profiles.keys())
        next_key = remaining[0]
        was_active = (self.win.pm.get_active() == name)
        if was_active:
            self.win.config.set_active_profile(next_key)

        self._rebuild_selector(select_key=next_key)
        self.win.notify_profiles_changed()
        self.win.show_info(t("profiles.deleted", name=t_profile(name)))

        hk = self.win.hk
        def bg_cleanup():
            if was_active:
                self.win.pm.switch(next_key, force=True, source="manual", rule=f"profile:{next_key}")
            if hk:
                hk.reload()
        run_async(bg_cleanup)

    def _restore_all_defaults(self):
        profiles = self.win.config.get_all_profiles()
        for name, default_profile in DEFAULTS["profiles"].items():
            profiles[name] = dict(default_profile)
        self.win.config.set("profiles", profiles)
        self._rebuild_selector(select_key=self._current_key)
        self.win.notify_profiles_changed()
        if self.win.hk:
            hk = self.win.hk
            run_async(hk.reload)
        self.win.show_info(t("profiles.restored"))


class _SchedulePage(_BaseSettingsPage):
    def __init__(self, win):
        super().__init__(
            "schedulePage",
            t("settings.tabs.schedule"),
            t("schedule.subtitle"),
            parent=win,
        )
        self.win = win
        self._rule_rows = []
        sun_cfg = win.config.get("sun_schedule", {})

        self._sun_timer = QTimer(self)
        self._sun_timer.setSingleShot(True)
        self._sun_timer.setInterval(400)
        self._sun_timer.timeout.connect(self._save_sun_schedule)

        self._rules_timer = QTimer(self)
        self._rules_timer.setSingleShot(True)
        self._rules_timer.setInterval(400)
        self._rules_timer.timeout.connect(self._save_schedule)

        # Sunrise / Sunset switch card (auto-save)
        self.sun_card = SwitchRowCard(
            t("schedule.sunrise_sunset"),
            t("schedule.auto_switch_sun"),
            checked=sun_cfg.get("enabled", False),
            parent=self.container,
        )
        self.sun_card.toggled.connect(lambda _: self._save_sun_schedule())
        self.v_layout.addWidget(self.sun_card)

        # Profile mapping card (auto-save)
        map_card = CardWidget(self.container)
        map_card.setBorderRadius(8)
        m_layout = QHBoxLayout(map_card)
        m_layout.setContentsMargins(20, 14, 20, 14)
        m_layout.setSpacing(12)

        disp_names = win._profile_display_names()
        m_layout.addWidget(BodyLabel(t("schedule.sunrise"), map_card))
        self.sunrise_combo = ComboBox(map_card)
        self.sunrise_combo.addItems(disp_names)
        self.sunrise_combo.setCurrentText(t_profile(sun_cfg.get("sunrise_profile", "Work")))
        self.sunrise_combo.setFixedWidth(120)
        self.sunrise_combo.currentTextChanged.connect(lambda _: self._save_sun_schedule())
        m_layout.addWidget(self.sunrise_combo)

        m_layout.addSpacing(12)
        m_layout.addWidget(BodyLabel(t("schedule.sunset"), map_card))
        self.sunset_combo = ComboBox(map_card)
        self.sunset_combo.addItems(disp_names)
        self.sunset_combo.setCurrentText(t_profile(sun_cfg.get("sunset_profile", "Code")))
        self.sunset_combo.setFixedWidth(120)
        self.sunset_combo.currentTextChanged.connect(lambda _: self._save_sun_schedule())
        m_layout.addWidget(self.sunset_combo)

        m_layout.addStretch(1)
        self.sun_times_label = BodyLabel("", map_card)
        m_layout.addWidget(self.sun_times_label)
        self.v_layout.addWidget(map_card)

        # Expandable Solar Coordinates card (auto-save)
        self.coords_card = ExpandableRowCard(
            t("schedule.sun_coords"),
            t("schedule.sun_coords_desc"),
            expanded=False,
            parent=self.container,
        )
        coord_row = QHBoxLayout()
        coord_row.setSpacing(8)
        coord_row.addWidget(BodyLabel(t("schedule.lat"), self.coords_card.body_widget))
        self.lat_edit = LineEdit(self.coords_card.body_widget)
        self.lat_edit.setText(str(sun_cfg.get("latitude", 39.90)))
        self.lat_edit.setFixedWidth(95)
        self.lat_edit.textEdited.connect(lambda _: self._sun_timer.start())
        self.lat_edit.editingFinished.connect(self._save_sun_schedule)
        coord_row.addWidget(self.lat_edit)

        coord_row.addSpacing(8)
        coord_row.addWidget(BodyLabel(t("schedule.lon"), self.coords_card.body_widget))
        self.lon_edit = LineEdit(self.coords_card.body_widget)
        self.lon_edit.setText(str(sun_cfg.get("longitude", 116.40)))
        self.lon_edit.setFixedWidth(95)
        self.lon_edit.textEdited.connect(lambda _: self._sun_timer.start())
        self.lon_edit.editingFinished.connect(self._save_sun_schedule)
        coord_row.addWidget(self.lon_edit)

        detect_btn = PrimaryPushButton(t("schedule.detect"), self.coords_card.body_widget)
        detect_btn.clicked.connect(self._detect_location)
        coord_row.addWidget(detect_btn)
        coord_row.addStretch(1)
        self.coords_card.body_layout.addLayout(coord_row)
        self.v_layout.addWidget(self.coords_card)

        # Fixed Time Rules section (auto-save)
        self.fixed_card = SwitchRowCard(
            t("schedule.fixed_rules"),
            t("schedule.enable_fixed"),
            checked=win.config.get("schedule_enabled", False),
            parent=self.container,
        )
        self.fixed_card.toggled.connect(self._on_schedule_toggle)
        self.v_layout.addWidget(self.fixed_card)

        self._rules_container = QVBoxLayout()
        self._rules_container.setSpacing(8)
        self.v_layout.addLayout(self._rules_container)

        for rule in win.config.get_schedule_rules():
            self._add_rule_row(rule.get("time", ""), rule.get("profile", "Work"), autosave=False)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        add_btn = PushButton(t("schedule.add_rule"), self.container)
        add_btn.clicked.connect(lambda: self._add_rule_row("12:00", "Work", autosave=True))
        btn_row.addWidget(add_btn)
        btn_row.addStretch(1)
        self.v_layout.addLayout(btn_row)

        self.v_layout.addStretch(1)
        self._refresh_sun_times()

    def _add_rule_row(self, time_str, profile_name, autosave=False):
        card = CardWidget(self.container)
        card.setBorderRadius(8)
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(10)

        time_edit = LineEdit(card)
        time_edit.setPlaceholderText("HH:MM")
        time_edit.setText(time_str)
        time_edit.setFixedWidth(95)
        time_edit.textEdited.connect(lambda _: self._rules_timer.start())
        time_edit.editingFinished.connect(self._save_schedule)
        row.addWidget(time_edit)

        combo = ComboBox(card)
        combo.addItems(self.win._profile_display_names())
        combo.setCurrentText(t_profile(profile_name))
        combo.setFixedWidth(130)
        combo.currentTextChanged.connect(lambda _: self._save_schedule())
        row.addWidget(combo)

        row.addStretch(1)
        rm_btn = PushButton(t("schedule.remove_rule"), card)
        row.addWidget(rm_btn)

        entry = (time_edit, combo, card)
        self._rule_rows.append(entry)

        def remove():
            self._rule_rows = [e for e in self._rule_rows if e[2] != card]
            card.hide()
            card.setParent(None)
            card.deleteLater()
            self._save_schedule()

        rm_btn.clicked.connect(remove)
        self._rules_container.addWidget(card)
        if autosave:
            self._save_schedule()

    def _detect_location(self):
        self.win.show_info(t("schedule.detecting"))

        def fetch():
            req = urllib.request.urlopen(
                "http://ip-api.com/json/?fields=lat,lon,city,country", timeout=5
            )
            return json.loads(req.read().decode())

        def on_ok(data):
            lat = data.get("lat", 0)
            lon = data.get("lon", 0)
            city = data.get("city", "")
            country = data.get("country", "")
            self.lat_edit.setText(str(round(lat, 2)))
            self.lon_edit.setText(str(round(lon, 2)))
            self._save_sun_schedule()
            label = f"{city}, {country}" if city else f"{lat}, {lon}"
            self.win.show_info(t("schedule.detected", location=label))

        def on_err(_):
            self.win.show_warning(t("schedule.detect_failed"))

        run_async(fetch, on_result=on_ok, on_error=on_err)

    def _save_sun_schedule(self):
        try:
            lat = float(self.lat_edit.text())
            lon = float(self.lon_edit.text())
        except ValueError:
            return
        sun_cfg = {
            "enabled": self.sun_card.isChecked(),
            "latitude": lat,
            "longitude": lon,
            "sunrise_profile": self.win._display_to_key(self.sunrise_combo.currentText()),
            "sunset_profile": self.win._display_to_key(self.sunset_combo.currentText()),
        }
        self.win.config.set("sun_schedule", sun_cfg)
        if self.win.sm:
            sm = self.win.sm
            run_async(sm.reload, on_result=lambda _: self._refresh_sun_times())

    def _refresh_sun_times(self):
        if self.win.sm:
            sunrise, sunset = self.win.sm.get_sun_times()
            if sunrise and sunset:
                self.sun_times_label.setText(t("schedule.today_sun", sunrise=sunrise, sunset=sunset))

    def _on_schedule_toggle(self, enabled):
        self.win.config.set("schedule_enabled", enabled)
        if self.win.sm:
            sm = self.win.sm
            run_async(sm.reload)

    def _save_schedule(self):
        rules = []
        for time_edit, combo, _card in self._rule_rows:
            tm = time_edit.text().strip()
            p = self.win._display_to_key(combo.currentText())
            if tm and p:
                rules.append({"time": tm, "profile": p})
        self.win.config.set_schedule_rules(rules)
        if self.win.sm:
            sm = self.win.sm
            run_async(sm.reload)

    def refresh_profile_options(self):
        disp = self.win._profile_display_names()
        for combo in (self.sunrise_combo, self.sunset_combo):
            combo.blockSignals(True)
            cur = combo.currentText()
            combo.clear()
            combo.addItems(disp)
            if cur in disp:
                combo.setCurrentText(cur)
            combo.blockSignals(False)
        for _te, combo, _c in self._rule_rows:
            combo.blockSignals(True)
            cur = combo.currentText()
            combo.clear()
            combo.addItems(disp)
            if cur in disp:
                combo.setCurrentText(cur)
            combo.blockSignals(False)


class _DetectedListDialog(MessageBoxBase):
    """Fluent scrollable modal listing detected games or productivity apps."""

    def __init__(self, title_text, lines, parent=None):
        super().__init__(parent)
        self.widget.setMinimumWidth(460)
        self.viewLayout.addWidget(SubtitleLabel(title_text, self))

        self.list_widget = QListWidget(self)
        self.list_widget.setMinimumHeight(260)
        self.list_widget.setMaximumHeight(420)
        self.list_widget.setAlternatingRowColors(False)
        self.list_widget.setUniformItemSizes(True)
        self.list_widget.setStyleSheet(
            "QListWidget { background: transparent; border: 1px solid rgba(128, 128, 128, 0.25); "
            "border-radius: 6px; padding: 4px; }"
            "QListWidget::item { padding: 4px 6px; }"
        )
        for line in lines:
            self.list_widget.addItem(line)
        self.viewLayout.addWidget(self.list_widget)

        self.yesButton.setText(t("common.ok"))
        self.cancelButton.hide()


class _AppsPage(_BaseSettingsPage):
    def __init__(self, win):
        super().__init__(
            "appsPage",
            t("settings.tabs.apps"),
            t("apps.subtitle"),
            parent=win,
        )
        self.win = win
        self._app_rows = []
        disp_names = win._profile_display_names()

        self._rules_timer = QTimer(self)
        self._rules_timer.setSingleShot(True)
        self._rules_timer.setInterval(400)
        self._rules_timer.timeout.connect(self._save_rules)

        self.app_aware_card = SwitchRowCard(
            t("apps.enable_app_aware"),
            t("apps.app_aware_desc"),
            checked=win.config.get("app_aware_enabled", True),
            parent=self.container,
        )
        self.app_aware_card.toggled.connect(self._on_app_aware_toggle)
        self.v_layout.addWidget(self.app_aware_card)

        # Built-in Auto-Switch Rules (Game & Productivity)
        self.v_layout.addSpacing(8)
        self.v_layout.addWidget(StrongBodyLabel(t("apps.builtin_rules"), self.container))

        # Game Auto-Switch card
        self.game_card, self.game_switch, self.game_controls_row, self.game_combo, self.view_games_btn = (
            self._build_builtin_rule_card(
                title=t("apps.game_detect_title"),
                desc=t("apps.game_detect_desc"),
                checked=win.config.get("game_detect_enabled", True),
                profile_key=win.config.get("game_detect_profile", "Game"),
                disp_names=disp_names,
                view_text=t("apps.show_detected_games"),
                on_toggle=self._on_game_toggle,
                on_profile=lambda v: win.config.set("game_detect_profile", win._display_to_key(v)),
                on_view=self._show_detected_games,
            )
        )
        self.v_layout.addWidget(self.game_card)

        # Productivity Auto-Switch card
        self.prod_card, self.prod_switch, self.prod_controls_row, self.prod_combo, self.view_prod_btn = (
            self._build_builtin_rule_card(
                title=t("apps.productivity_detect_title"),
                desc=t("apps.productivity_detect_desc"),
                checked=win.config.get("productivity_detect_enabled", False),
                profile_key=win.config.get("productivity_detect_profile", "Work"),
                disp_names=disp_names,
                view_text=t("apps.show_detected_prod"),
                on_toggle=self._on_prod_toggle,
                on_profile=lambda v: win.config.set("productivity_detect_profile", win._display_to_key(v)),
                on_view=self._show_detected_productivity,
            )
        )
        self.v_layout.addWidget(self.prod_card)

        # Match both View Detected buttons to the exact same width
        btn_w = max(self.view_games_btn.sizeHint().width(), self.view_prod_btn.sizeHint().width(), 150)
        self.view_games_btn.setFixedWidth(btn_w)
        self.view_prod_btn.setFixedWidth(btn_w)

        # Custom App Rules (auto-save)
        self.v_layout.addSpacing(8)
        self.v_layout.addWidget(StrongBodyLabel(t("apps.custom_rules"), self.container))
        desc = CaptionLabel(t("apps.custom_rules_desc"), self.container)
        desc.setTextColor("#666666", "#B0B0B0")
        self.v_layout.addWidget(desc)

        self._custom_rules_widget = QWidget(self.container)
        custom_outer = QVBoxLayout(self._custom_rules_widget)
        custom_outer.setContentsMargins(0, 0, 0, 0)
        custom_outer.setSpacing(8)

        self._rules_container = QVBoxLayout()
        self._rules_container.setSpacing(8)
        custom_outer.addLayout(self._rules_container)

        for rule in win.config.get("app_rules", []):
            self._add_rule_row(rule.get("exe", ""), rule.get("profile", "Work"), autosave=False)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        add_btn = PushButton(t("apps.add_rule"), self._custom_rules_widget)
        add_btn.clicked.connect(lambda: self._add_rule_row("", "Work", autosave=False))
        btn_row.addWidget(add_btn)
        btn_row.addStretch(1)
        custom_outer.addLayout(btn_row)
        self.v_layout.addWidget(self._custom_rules_widget)

        self.v_layout.addStretch(1)
        self._sync_enabled_state()

    def _build_builtin_rule_card(
        self, title, desc, checked, profile_key, disp_names, view_text, on_toggle, on_profile, on_view
    ):
        card = CardWidget(self.container)
        card.setBorderRadius(8)
        outer = QVBoxLayout(card)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        top = QHBoxLayout()
        top.setContentsMargins(20, 14, 20, 12)
        top.setSpacing(16)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        text_col.addWidget(BodyLabel(title, card))
        desc_lbl = CaptionLabel(desc, card)
        desc_lbl.setWordWrap(True)
        desc_lbl.setTextColor("#666666", "#B0B0B0")
        text_col.addWidget(desc_lbl)
        top.addLayout(text_col, 1)

        sw = SwitchButton(
            t("common.on") if checked else t("common.off"),
            card,
            IndicatorPosition.RIGHT,
        )
        sw.setOnText(t("common.on"))
        sw.setOffText(t("common.off"))
        sw.setChecked(bool(checked))
        sw.checkedChanged.connect(on_toggle)
        top.addWidget(sw)
        outer.addLayout(top)

        outer.addWidget(make_divider(card))

        controls = QWidget(card)
        b_layout = QHBoxLayout(controls)
        b_layout.setContentsMargins(20, 10, 20, 12)
        b_layout.setSpacing(10)
        b_layout.addWidget(BodyLabel(t("apps.switch_to"), controls))
        combo = ComboBox(controls)
        combo.addItems(disp_names)
        combo.setCurrentText(t_profile(profile_key))
        combo.setFixedWidth(140)
        combo.currentTextChanged.connect(on_profile)
        b_layout.addWidget(combo)
        b_layout.addStretch(1)
        view_btn = PushButton(view_text, controls)
        view_btn.clicked.connect(on_view)
        b_layout.addWidget(view_btn)
        outer.addWidget(controls)

        return card, sw, controls, combo, view_btn

    def _on_app_aware_toggle(self, enabled):
        self.win.config.set("app_aware_enabled", enabled)
        self._sync_enabled_state()

    def _on_game_toggle(self, enabled):
        self.game_switch.setText(t("common.on") if enabled else t("common.off"))
        self.win.config.set("game_detect_enabled", enabled)
        self.game_controls_row.setEnabled(bool(enabled))

    def _on_prod_toggle(self, enabled):
        self.prod_switch.setText(t("common.on") if enabled else t("common.off"))
        self.win.config.set("productivity_detect_enabled", enabled)
        self.prod_controls_row.setEnabled(bool(enabled))

    def _sync_enabled_state(self):
        master = self.app_aware_card.isChecked()
        self.game_card.setEnabled(master)
        self.prod_card.setEnabled(master)
        self._custom_rules_widget.setEnabled(master)
        self.game_controls_row.setEnabled(master and self.game_switch.isChecked())
        self.prod_controls_row.setEnabled(master and self.prod_switch.isChecked())

    def _add_rule_row(self, exe_name, profile_name, autosave=False):
        card = CardWidget(self.container)
        card.setBorderRadius(8)
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(10)

        exe_edit = LineEdit(card)
        exe_edit.setPlaceholderText("app.exe")
        exe_edit.setText(exe_name)
        exe_edit.setFixedWidth(200)
        exe_edit.textEdited.connect(lambda _: self._rules_timer.start())
        exe_edit.editingFinished.connect(self._save_rules)
        row.addWidget(exe_edit)

        combo = ComboBox(card)
        combo.addItems(self.win._profile_display_names())
        combo.setCurrentText(t_profile(profile_name))
        combo.setFixedWidth(130)
        combo.currentTextChanged.connect(lambda _: self._save_rules())
        row.addWidget(combo)

        row.addStretch(1)
        rm_btn = PushButton(t("schedule.remove_rule"), card)
        row.addWidget(rm_btn)

        entry = (exe_edit, combo, card)
        self._app_rows.append(entry)

        def remove():
            self._app_rows = [e for e in self._app_rows if e[2] != card]
            card.hide()
            card.setParent(None)
            card.deleteLater()
            self._save_rules()

        rm_btn.clicked.connect(remove)
        self._rules_container.addWidget(card)
        if autosave:
            self._save_rules()

    def _save_rules(self):
        rules = []
        for exe_edit, combo, _card in self._app_rows:
            exe = exe_edit.text().strip()
            p = self.win._display_to_key(combo.currentText())
            if exe and p:
                rules.append({"exe": exe, "profile": p})
        self.win.config.set("app_rules", rules)
        if self.win._app_detector:
            det = self.win._app_detector
            run_async(det.reload)

    def _show_detected_games(self):
        from appdetect import get_detected_games
        scanned, items = get_detected_games()
        if not scanned:
            self.win.show_info(t("apps.games_loading"))
            return
        title = t("apps.detected_games_title", count=len(items))
        lines = [f"{name}    ({path})" for name, path in items] if items else [t("apps.detected_games_empty")]
        dlg = _DetectedListDialog(title, lines, self.win)
        dlg.exec()

    def _show_detected_productivity(self):
        from appdetect import get_detected_productivity_apps

        def on_loaded(payload):
            if not payload:
                return
            running, all_known = payload
            title = t("apps.detected_prod_title", running=len(running), total=len(all_known))
            lines = [f"── {t('apps.detected_prod_running')} ({len(running)}) ──"]
            if running:
                lines.extend([f"●  {name}" for name in running])
            else:
                lines.append(t("apps.detected_prod_none_running"))
            lines.append("")
            lines.append(f"── {t('apps.detected_prod_builtin')} ({len(all_known)}) ──")
            lines.extend(all_known)
            dlg = _DetectedListDialog(title, lines, self.win)
            dlg.exec()

        run_async(get_detected_productivity_apps, on_result=on_loaded)

    def refresh_profile_options(self):
        disp = self.win._profile_display_names()
        for combo in (self.game_combo, self.prod_combo):
            combo.blockSignals(True)
            cur = combo.currentText()
            combo.clear()
            combo.addItems(disp)
            if cur in disp:
                combo.setCurrentText(cur)
            combo.blockSignals(False)
        for _ee, combo, _c in self._app_rows:
            combo.blockSignals(True)
            cur = combo.currentText()
            combo.clear()
            combo.addItems(disp)
            if cur in disp:
                combo.setCurrentText(cur)
            combo.blockSignals(False)


class _HotkeysPage(_BaseSettingsPage):
    def __init__(self, win):
        super().__init__(
            "hotkeysPage",
            t("hotkeys.title"),
            t("hotkeys.subtitle"),
            parent=win,
        )
        self.win = win
        self._profile_hk_widgets = {}
        self._action_hk_widgets = {}

        # Global master switch
        self.enable_card = SwitchRowCard(
            t("hotkeys.enable_all"),
            t("hotkeys.enable_all_desc"),
            checked=win.config.get("hotkeys_enabled", True),
            parent=self.container,
        )
        self.enable_card.toggled.connect(self._on_master_toggle)
        self.v_layout.addWidget(self.enable_card)

        # Profile shortcuts section (dynamic, synced with ProfilesPage)
        self.v_layout.addSpacing(8)
        self.v_layout.addWidget(StrongBodyLabel(t("hotkeys.section_profiles"), self.container))
        self._profile_section = QVBoxLayout()
        self._profile_section.setSpacing(8)
        self.v_layout.addLayout(self._profile_section)

        # Action shortcuts section (all freely configurable & clearable)
        self.v_layout.addSpacing(8)
        self.v_layout.addWidget(StrongBodyLabel(t("hotkeys.section_actions"), self.container))
        self._action_section = QVBoxLayout()
        self._action_section.setSpacing(8)
        self.v_layout.addLayout(self._action_section)

        self._action_defs = [
            ("quick_dim", t("hotkeys.quick_dim_label")),
            ("lock", t("hotkeys.lock_label")),
            ("ambient", t("hotkeys.ambient_label")),
        ]
        self._build_action_rows()
        self.rebuild_profile_rows()
        self._sync_enabled_state()
        self.v_layout.addStretch(1)

    def _build_action_rows(self):
        hk_cfg = self.win.config.get("hotkeys", {}) or {}
        for action_key, label in self._action_defs:
            card = SettingRowCard(label, parent=self.container)
            w = HotkeyEditWidget(hk_cfg.get(action_key, ""), parent=card)
            w.hotkeyChanged.connect(lambda combo, k=action_key: self._on_action_hotkey_changed(k, combo))
            card.add_control(w)
            self._action_section.addWidget(card)
            self._action_hk_widgets[action_key] = (card, w)

    def rebuild_profile_rows(self):
        _clear_layout_now(self._profile_section)
        self._profile_hk_widgets.clear()
        enabled = self.enable_card.isChecked()
        for key in self.win.pm.get_profile_names():
            profile = self.win.config.get_profile(key) or {}
            card = SettingRowCard(t_profile(key), parent=self.container)
            w = HotkeyEditWidget(profile.get("hotkey", ""), parent=card)
            w.hotkeyChanged.connect(lambda combo, k=key: self._on_profile_hotkey_changed(k, combo))
            card.add_control(w)
            card.setEnabled(enabled)
            self._profile_section.addWidget(card)
            self._profile_hk_widgets[key] = (card, w)

    def sync_profile_hotkey(self, key, combo):
        pair = self._profile_hk_widgets.get(key)
        if pair is not None:
            pair[1].set_hotkey(combo)

    def _on_master_toggle(self, enabled):
        self.win.config.set("hotkeys_enabled", enabled)
        self._sync_enabled_state()
        self.win.profiles_page.set_hotkeys_enabled(enabled)
        if self.win.hk:
            hk = self.win.hk
            run_async(hk.reload)
        if self.win._on_profiles_changed:
            self.win._on_profiles_changed()

    def _sync_enabled_state(self):
        enabled = self.enable_card.isChecked()
        for card, w in self._profile_hk_widgets.values():
            w.set_disabled_mode(not enabled)
            card.setEnabled(enabled)
        for card, w in self._action_hk_widgets.values():
            w.set_disabled_mode(not enabled)
            card.setEnabled(enabled)

    def _on_profile_hotkey_changed(self, key, combo):
        profile = self.win.config.get_profile(key) or {}
        profile["hotkey"] = combo
        self.win.config.set_profile(key, profile)
        self.win.profiles_page.sync_profile_hotkey(key, combo)
        if self.win.hk:
            hk = self.win.hk
            run_async(hk.reload)
        if self.win._on_profiles_changed:
            self.win._on_profiles_changed()

    def _on_action_hotkey_changed(self, action_key, combo):
        hk_cfg = self.win.config.get("hotkeys", {}) or {}
        hk_cfg[action_key] = combo
        self.win.config.set("hotkeys", hk_cfg)
        if self.win.hk:
            hk = self.win.hk
            run_async(hk.reload)
        if self.win._on_profiles_changed:
            self.win._on_profiles_changed()


class _DisplaysPage(_BaseSettingsPage):
    """Dedicated Display Settings page with separated Active Profile & Display Status
    cards, crisp readable typography, live Brightness & Colour Temp sliders, and
    transition speed control (all updated in-place for zero flicker/lag)."""

    _REFRESH_COOLDOWN_S = 5.0

    def __init__(self, win):
        super().__init__(
            "displaysPage",
            t("displays.title"),
            t("displays.subtitle"),
            parent=win,
        )
        self.win = win
        self._dispatcher = HardwareDispatcher(
            debounce_ms=40, source="displays", config=win.config, parent=self
        )
        self._refreshing = False
        self._last_refresh_ts = 0.0
        self._monitor_fetch_gen = 0
        self._profile_keys = []

        # Card 1: Active Profile (right-aligned ComboBox, lock-only indicator)
        profile_card = CardWidget(self.container)
        profile_card.setBorderRadius(8)
        p_row = QHBoxLayout(profile_card)
        p_row.setContentsMargins(20, 14, 20, 14)
        p_row.setSpacing(12)

        p_row.addWidget(StrongBodyLabel(t("displays.current_profile"), profile_card))
        self.profile_lock_label = CaptionLabel(t("general.locked"), profile_card)
        self.profile_lock_label.setTextColor("#0078D4", "#4CC2FF")
        self.profile_lock_label.setVisible(False)
        p_row.addWidget(self.profile_lock_label)
        p_row.addStretch(1)

        self.profile_combo = ComboBox(profile_card)
        self.profile_combo.setFixedWidth(160)
        self.profile_combo.currentIndexChanged.connect(self._on_profile_combo_changed)
        p_row.addWidget(self.profile_combo)
        self.v_layout.addWidget(profile_card)

        # Card 2: Display Status (normal readable font size, owns animated Refresh Status button)
        status_card = CardWidget(self.container)
        status_card.setBorderRadius(8)
        s_layout = QVBoxLayout(status_card)
        s_layout.setContentsMargins(20, 14, 20, 14)
        s_layout.setSpacing(8)

        s_header = QHBoxLayout()
        s_header.addWidget(StrongBodyLabel(t("displays.display_status"), status_card))
        s_header.addStretch(1)
        self._refresh_btn = SpinningPushButton(FIF.SYNC, t("displays.refresh"), status_card)
        self._refresh_btn.clicked.connect(lambda: self.refresh_displays_async(force=True))
        s_header.addWidget(self._refresh_btn)
        s_layout.addLayout(s_header)

        self._stat_labels = {}
        for key, label_text in (
            ("monitor", t("displays.monitor_name")),
            ("brightness", t("displays.brightness")),
            ("colour_temp", t("displays.colour_temp")),
            ("refresh_rate", t("displays.refresh_rate")),
        ):
            row = QHBoxLayout()
            row.addWidget(BodyLabel(label_text, status_card))
            row.addStretch(1)
            val_lbl = StrongBodyLabel(t("general.unknown"), status_card)
            row.addWidget(val_lbl)
            s_layout.addLayout(row)
            self._stat_labels[key] = val_lbl
        self.v_layout.addWidget(status_card)

        # Card 3: Quick Adjustments (Brightness + Colour Temperature)
        self.v_layout.addSpacing(4)
        self.v_layout.addWidget(StrongBodyLabel(t("displays.adjustments"), self.container))

        self.brightness_slider_card = SliderRowCard(
            t("displays.brightness"),
            0, 100, 70, suffix="%",
            icon=FIF.BRIGHTNESS,
            parent=self.container,
        )
        self.brightness_slider_card.valueChanged.connect(self._on_brightness_drag)
        self.v_layout.addWidget(self.brightness_slider_card)

        self.colour_slider_card = SliderRowCard(
            t("displays.colour_temp"),
            1200, 6500, 6500, suffix="K",
            icon=FIF.CONSTRACT,
            step=50,
            parent=self.container,
        )
        self.colour_ambient_hint = CaptionLabel(t("general.ambient_override_hint"), self.colour_slider_card)
        self.colour_ambient_hint.setWordWrap(True)
        self.colour_ambient_hint.setTextColor("#0078D4", "#4CC2FF")
        self.colour_ambient_hint.setVisible(bool(win.config.get("ambient_mode", False)))
        self.colour_slider_card.layout().insertWidget(1, self.colour_ambient_hint)
        self.colour_slider_card.valueChanged.connect(self._on_colour_drag)
        self.v_layout.addWidget(self.colour_slider_card)

        # Card 4: Transition Update Speed
        ms = int(win.config.get("transition_ms", 400))
        self.transition_card = SliderRowCard(
            t("general.transition"),
            minimum=0,
            maximum=2000,
            value=ms,
            suffix=" ms",
            icon=FIF.SYNC,
            step=50,
            parent=self.container,
        )
        self._update_transition_label(ms)
        self._transition_timer = QTimer(self)
        self._transition_timer.setSingleShot(True)
        self._transition_timer.setInterval(200)
        self._transition_timer.timeout.connect(
            lambda: win.config.set("transition_ms", self.transition_card.value())
        )
        self.transition_card.valueChanged.connect(self._on_transition_change)
        self.v_layout.addWidget(self.transition_card)

        # Keep status readout labels synchronized frame-by-frame with slider animations
        self.brightness_slider_card._animator.valueUpdated.connect(
            lambda v: self._stat_labels["brightness"].setText(f"{int(v)}%")
        )
        self.colour_slider_card._animator.valueUpdated.connect(
            lambda k: self._stat_labels["colour_temp"].setText(f"{int(k)}K")
        )

        self.v_layout.addStretch(1)
        self.update_quick_state()
        QTimer.singleShot(250, lambda: self.refresh_displays_async(force=False))

    def on_live_target(self, brightness, colour_temp, duration_ms, origin):
        if origin == "displays_slider":
            return
        self._monitor_fetch_gen += 1
        try:
            if brightness is not None:
                self.brightness_slider_card.animate_to(int(brightness), duration_ms)
            if colour_temp is not None:
                self.colour_slider_card.animate_to(int(colour_temp), duration_ms)
        except RuntimeError:
            pass

    def on_live_profile(self, profile_name, locked):
        try:
            self.refresh_profile_options(active_key=profile_name)
            self.profile_lock_label.setVisible(bool(locked))
        except RuntimeError:
            pass

    def _on_brightness_drag(self, val):
        self._monitor_fetch_gen += 1
        self.brightness_slider_card.stop_animation()
        v = int(val)
        self._stat_labels["brightness"].setText(f"{v}%")
        self._dispatcher.schedule_brightness(v)
        if self.win.live_bus is not None:
            self.win.live_bus.emit_target(brightness=v, duration_ms=0, origin="displays_slider")

    def set_ambient_hint_visible(self, visible):
        self.colour_ambient_hint.setVisible(bool(visible))

    def _on_colour_drag(self, kelvin):
        self._monitor_fetch_gen += 1
        self.colour_slider_card.stop_animation()
        k = int(kelvin)
        self._stat_labels["colour_temp"].setText(f"{k}K")
        if self.win.config.get("ambient_mode", False):
            self.win.disable_ambient_from_manual_colour()
        self._dispatcher.schedule_colour_temp(k)
        if self.win.live_bus is not None:
            self.win.live_bus.emit_target(colour_temp=k, duration_ms=0, origin="displays_slider")

    def _update_transition_label(self, ms):
        if ms == 0:
            self.transition_card.value_label.setText(t("general.instant"))
        else:
            self.transition_card.value_label.setText(f"{ms} ms")

    def _on_transition_change(self, ms):
        self._update_transition_label(ms)
        self._transition_timer.start()

    def refresh_profile_options(self, active_key=None):
        """Sync Active Profile ComboBox items and selected profile."""
        keys = self.win.pm.get_profile_names()
        active = active_key or self.win.pm.get_active()
        self.profile_combo.blockSignals(True)
        if keys != self._profile_keys:
            self._profile_keys = list(keys)
            self.profile_combo.clear()
            self.profile_combo.addItems([t_profile(k) for k in keys])
        if active in self._profile_keys:
            self.profile_combo.setCurrentIndex(self._profile_keys.index(active))
        self.profile_combo.blockSignals(False)

    def _on_profile_combo_changed(self, idx):
        if idx < 0 or idx >= len(self._profile_keys):
            return
        key = self._profile_keys[idx]
        if key == self.win.pm.get_active():
            return
        self._monitor_fetch_gen += 1
        t_ms = int(self.win.config.get("transition_ms", 400))
        profile = self.win.config.get_profile(key)
        b = int(profile.get("brightness", 70)) if profile else None
        k = int(profile.get("colour_temp", 6500)) if profile else None
        if b is not None:
            self.brightness_slider_card.animate_to(b, t_ms)
        if k is not None:
            self.colour_slider_card.animate_to(k, t_ms)
        self.profile_lock_label.setVisible(True)
        if self.win.live_bus is not None:
            self.win.live_bus.emit_profile(key, True)
            self.win.live_bus.emit_target(
                brightness=b, colour_temp=k, duration_ms=t_ms, origin="profile_switch"
            )
        run_async(
            lambda: self.win.pm.switch(key, force=True, source="manual", rule=f"profile:{key}"),
            on_result=lambda _: self.update_quick_state(skip_sliders=True),
        )

    def update_quick_state(self, skip_sliders=False):
        """Update profile/lock/colour temp and cached monitor info synchronously (0ms)."""
        try:
            active = self.win.pm.get_active()
            self.profile_lock_label.setVisible(bool(self.win.pm.is_locked()))
            self.set_ambient_hint_visible(bool(self.win.config.get("ambient_mode", False)))
            self.refresh_profile_options(active_key=active)

            rr = display.get_refresh_rate()
            self._stat_labels["refresh_rate"].setText(f"{rr} Hz" if rr else t("general.unknown"))

            mon = display.get_cached_monitor_info()
            if mon:
                names = mon.get("names") or [mon.get("name", "Display")]
                self._stat_labels["monitor"].setText(", ".join(names))

            if skip_sliders:
                return

            if not self.colour_slider_card._animator.is_running():
                if self.win.live_bus is not None and self.win.live_bus.last_colour_temp is not None:
                    kelvin = int(self.win.live_bus.last_colour_temp)
                else:
                    kelvin = int(display.get_colour_temperature())
                self._stat_labels["colour_temp"].setText(f"{kelvin}K")
                self.colour_slider_card.setValue(kelvin)

            if not self.brightness_slider_card._animator.is_running():
                if self.win.live_bus is not None and self.win.live_bus.last_brightness is not None:
                    b_val = int(max(0, min(100, self.win.live_bus.last_brightness)))
                    self._stat_labels["brightness"].setText(f"{b_val}%")
                    self.brightness_slider_card.setValue(b_val)
                elif mon and mon.get("brightness") is not None:
                    b_val = int(max(0, min(100, mon["brightness"])))
                    self._stat_labels["brightness"].setText(f"{b_val}%")
                    self.brightness_slider_card.setValue(b_val)
        except RuntimeError:
            pass

    def refresh_displays_async(self, force=False):
        self.update_quick_state()
        if self._refreshing:
            return
        if not force and self._last_refresh_ts > 0 and (time.monotonic() - self._last_refresh_ts) < self._REFRESH_COOLDOWN_S:
            return

        self._refreshing = True
        my_gen = self._monitor_fetch_gen
        if force:
            try:
                self._refresh_btn.start_spinning()
            except RuntimeError:
                pass

        def fetch():
            mon = display.refresh_monitors() if force else display.get_monitor_info()
            return (
                self.win.pm.get_active(),
                self.win.pm.is_locked(),
                display.is_dimmed(),
                self.win.config.get("ambient_mode", False),
                mon,
                display.get_colour_temperature(),
                display.get_refresh_rate(),
            )

        def finish():
            self._refreshing = False
            self._last_refresh_ts = time.monotonic()
            try:
                self._refresh_btn.stop_spinning()
            except RuntimeError:
                pass

        def apply(payload):
            finish()
            if not payload:
                return
            active, locked, dimmed, ambient, mon, kelvin, rr = payload
            try:
                self.profile_lock_label.setVisible(bool(self.win.pm.is_locked()))
                self.set_ambient_hint_visible(bool(self.win.config.get("ambient_mode", False)))
                self.refresh_profile_options(active_key=active)

                if mon:
                    names = mon.get("names") or [mon.get("name", "Display")]
                    self._stat_labels["monitor"].setText(", ".join(names))
                else:
                    self._stat_labels["monitor"].setText(t("displays.no_monitors"))

                stale = (my_gen != self._monitor_fetch_gen)
                if not stale and not self.brightness_slider_card._animator.is_running():
                    if mon and mon.get("brightness") is not None:
                        b = int(mon["brightness"])
                        self._stat_labels["brightness"].setText(f"{b}%")
                        self.brightness_slider_card.setValue(b)
                    else:
                        self._stat_labels["brightness"].setText(t("general.unknown"))

                if not stale and not self.colour_slider_card._animator.is_running():
                    self._stat_labels["colour_temp"].setText(f"{int(kelvin)}K")
                    self.colour_slider_card.setValue(int(kelvin))
                self._stat_labels["refresh_rate"].setText(f"{rr} Hz" if rr else t("general.unknown"))
            except RuntimeError:
                pass

        def on_err(_):
            finish()

        run_async(fetch, on_result=apply, on_error=on_err)


class _AboutPage(_BaseSettingsPage):
    updateResult = Signal(object, object, object)
    updateError = Signal(str)

    def __init__(self, win):
        super().__init__("aboutPage", t("settings.tabs.about"), parent=win)
        self.win = win
        self.updateResult.connect(self._handle_update_result)
        self.updateError.connect(self._handle_update_error)

        hero = CardWidget(self.container)
        hero.setBorderRadius(8)
        h_layout = QHBoxLayout(hero)
        h_layout.setContentsMargins(24, 20, 24, 20)
        h_layout.setSpacing(18)

        logo_pm = render_app_pixmap(128)
        logo_pm.setDevicePixelRatio(2.0)
        logo_lbl = QLabel(hero)
        logo_lbl.setFixedSize(64, 64)
        logo_lbl.setPixmap(logo_pm)
        h_layout.addWidget(logo_lbl)

        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(SubtitleLabel(t("app.name"), hero))
        col.addWidget(CaptionLabel(t("about.version", version=CURRENT_VERSION), hero))
        col.addWidget(BodyLabel(t("about.author", name="Linexl"), hero))
        h_layout.addLayout(col, 1)

        gh_btn = PushButton(f"GitHub: {GITHUB_REPO}", hero)
        gh_btn.clicked.connect(
            lambda: __import__("webbrowser").open(f"https://github.com/{GITHUB_REPO}")
        )
        h_layout.addWidget(gh_btn, 0, Qt.AlignVCenter)
        self.v_layout.addWidget(hero)

        update_card = SettingRowCard(t("about.check_update"), RELEASES_PAGE_URL, parent=self.container)
        check_btn = PrimaryPushButton(t("about.check_update"), update_card)
        check_btn.clicked.connect(self._check_update)
        update_card.add_control(check_btn)
        self.v_layout.addWidget(update_card)

        upstream_card = SettingRowCard(
            t("about.upstream_title"),
            t("about.upstream_notice"),
            parent=self.container,
        )
        upstream_btn = PushButton("MorlachAU/DisplayPal", upstream_card)
        upstream_btn.clicked.connect(
            lambda: __import__("webbrowser").open("https://github.com/MorlachAU/DisplayPal")
        )
        upstream_card.add_control(upstream_btn)
        self.v_layout.addWidget(upstream_card)

        self.logging_card = SwitchRowCard(
            t("about.logging_title"),
            t("about.logging_desc"),
            checked=bool(win.config.get("logging_enabled", False)),
            parent=self.container,
        )
        self.logging_card.toggled.connect(self._on_logging_toggle)
        self.v_layout.addWidget(self.logging_card)

        self.v_layout.addStretch(1)

    def _on_logging_toggle(self, enabled):
        enabled = bool(enabled)
        self.win.config.set("logging_enabled", enabled)
        if not enabled:
            logger = activity_log.get_logger()
            if logger is not None:
                logger.clear()
        self.win.set_logs_tab_visible(enabled)

    def _check_update(self):
        self.win.show_info(t("about.checking_update"))

        def _emit_result(version, url, installer_url=None):
            try:
                self.updateResult.emit(version, url, installer_url)
            except RuntimeError:
                pass

        def _emit_error(err_msg):
            try:
                self.updateError.emit(str(err_msg or ""))
            except RuntimeError:
                pass

        check_for_update(_emit_result, on_error=_emit_error)

    def _handle_update_error(self, _err_msg):
        self.win.show_warning(t("about.check_failed"))

    def _handle_update_result(self, version, url, installer_url=None):
        if version and url:
            dlg = UpdateDialog(
                version,
                url,
                installer_url=installer_url,
                on_quit_for_update=self.win._on_quit_for_update,
                parent=self.win,
            )
            dlg.exec()
        else:
            self.win.show_info(t("about.up_to_date"))


class _LogsPage(_BaseSettingsPage):
    """Rolling 24-hour activity log viewer (shown when logging is enabled in About)."""

    _FILTER_KEYS = ("all", "success", "failed", "skipped")

    def __init__(self, win):
        super().__init__(
            "logsPage",
            t("settings.tabs.logs"),
            t("logs.subtitle"),
            parent=win,
        )
        self.win = win

        toolbar_card = CardWidget(self.container)
        toolbar_card.setBorderRadius(8)
        tb_layout = QHBoxLayout(toolbar_card)
        tb_layout.setContentsMargins(16, 12, 16, 12)
        tb_layout.setSpacing(8)

        self.count_label = BodyLabel(t("logs.count", count=0), toolbar_card)
        tb_layout.addWidget(self.count_label)
        tb_layout.addStretch(1)

        self.filter_combo = ComboBox(toolbar_card)
        self.filter_combo.setFixedWidth(130)
        self.filter_combo.addItems([
            t("logs.filter_all"),
            t("logs.status_success"),
            t("logs.status_failed"),
            t("logs.status_skipped"),
        ])
        self.filter_combo.currentIndexChanged.connect(lambda _: self.refresh_logs())
        tb_layout.addWidget(self.filter_combo)

        refresh_btn = PushButton(FIF.SYNC, t("logs.refresh"), toolbar_card)
        refresh_btn.clicked.connect(self.refresh_logs)
        tb_layout.addWidget(refresh_btn)

        clear_btn = PushButton(FIF.DELETE, t("logs.clear"), toolbar_card)
        clear_btn.clicked.connect(self._clear_logs)
        tb_layout.addWidget(clear_btn)
        self.v_layout.addWidget(toolbar_card)

        table_card = CardWidget(self.container)
        table_card.setBorderRadius(8)
        tc_layout = QVBoxLayout(table_card)
        tc_layout.setContentsMargins(12, 12, 12, 12)
        tc_layout.setSpacing(0)

        self.table = TableWidget(table_card)
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels([
            t("logs.col_time"),
            t("logs.col_source"),
            t("logs.col_rule"),
            t("logs.col_change"),
            t("logs.col_status"),
        ])
        self.table.setBorderVisible(False)
        self.table.setBorderRadius(6)
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setMinimumHeight(360)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        tc_layout.addWidget(self.table)

        self.empty_label = BodyLabel(t("logs.empty"), table_card)
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setMinimumHeight(140)
        self.empty_label.setTextColor("#666666", "#A0A0A0")
        tc_layout.addWidget(self.empty_label)
        self.v_layout.addWidget(table_card, 1)

        self.refresh_logs()

    def _format_time(self, entry):
        raw = str(entry.get("time", "") or "")
        today_prefix = datetime.date.today().strftime("%Y-%m-%d ")
        if raw.startswith(today_prefix):
            return raw[len(today_prefix):]
        if len(raw) >= 19:
            return raw[5:19]
        return raw

    def _format_source(self, source):
        src = str(source or "")
        key = f"logs.src_{src}"
        label = t(key)
        return label if label != key else src

    def _format_rule(self, rule):
        text = str(rule or "")
        if not text:
            return "—"
        modifiers = []
        while True:
            if text.endswith("+dim"):
                text = text[:-len("+dim")]
                modifiers.append(t("logs.src_quick_dim"))
            elif text.endswith("+ambient"):
                text = text[:-len("+ambient")]
                modifiers.append(t("logs.src_ambient"))
            else:
                break
        modifiers.reverse()
        suffix = f" + {' + '.join(modifiers)}" if modifiers else ""

        if text == "dim:on":
            return t("logs.rule_dim_on") + suffix
        if text == "dim:off":
            return t("logs.rule_dim_off") + suffix
        if text == "ambient":
            return t("logs.rule_ambient")
        if text == "slider:brightness":
            return t("logs.rule_slider_brightness")
        if text == "slider:colour_temp":
            return t("logs.rule_slider_colour")

        if ":" in text:
            kind, payload = text.split(":", 1)
            if kind == "profile":
                return t_profile(payload) + suffix
            if kind == "schedule":
                if "->" in payload:
                    time_str, prof = payload.split("->", 1)
                    return f"{t('logs.rule_schedule')} {time_str} → {t_profile(prof)}{suffix}"
                return f"{t('logs.rule_schedule')} → {t_profile(payload)}{suffix}"
            if kind == "sun":
                ev_part, prof = payload.split("->", 1) if "->" in payload else (payload, "")
                if "@" in ev_part:
                    ev_name, time_str = ev_part.split("@", 1)
                else:
                    ev_name, time_str = ev_part, ""
                ev_label = t("logs.rule_sunrise") if ev_name == "sunrise" else t("logs.rule_sunset")
                head = f"{ev_label} {time_str}" if time_str else ev_label
                return f"{head} → {t_profile(prof)}{suffix}" if prof else f"{head}{suffix}"
            if kind in ("custom", "game", "office"):
                label = t(f"logs.rule_{kind}")
                if "->" in payload:
                    exe, prof = payload.split("->", 1)
                    return f"{label} ({exe}) → {t_profile(prof)}{suffix}"
                return f"{label} → {t_profile(payload)}{suffix}"
            if kind == "revert":
                return f"{t('logs.rule_revert')} → {t_profile(payload)}{suffix}"
            if kind in ("locked", "app_aware", "current", "fallback"):
                return f"{t(f'logs.rule_{kind}')} → {t_profile(payload)}{suffix}"
        return text + suffix

    def _format_change(self, entry):
        parts = []
        b = entry.get("brightness")
        k = entry.get("colour_temp")
        if b is not None:
            parts.append(f"{t('displays.brightness')} {int(b)}%")
        if k is not None:
            parts.append(f"{t('displays.colour_temp')} {int(k)}K")
        if parts:
            return " · ".join(parts)
        prof = entry.get("profile")
        return t_profile(prof) if prof else "—"

    def _format_status(self, entry):
        status = str(entry.get("status", "success") or "success")
        label = t(f"logs.status_{status}")
        if label == f"logs.status_{status}":
            label = status
        detail = str(entry.get("detail", "") or "")
        detail_map = {
            "locked": "logs.detail_locked",
            "game_paused": "logs.detail_game_paused",
            "ddc_write_failed": "logs.detail_ddc_failed",
            "ddc_not_ready": "logs.detail_ddc_not_ready",
            "gamma_failed": "logs.detail_gamma_failed",
            "debug": "logs.detail_debug",
        }
        if detail in detail_map:
            return f"{label}（{t(detail_map[detail])}）"
        if detail:
            return f"{label} ({detail})"
        return label

    def _status_color(self, status):
        dark = isDarkTheme()
        if status == "failed":
            return QColor("#FF6B6B") if dark else QColor("#C42B1C")
        if status == "skipped":
            return QColor("#F5B942") if dark else QColor("#9D5D00")
        return QColor("#6CCB5F") if dark else QColor("#0F7B0F")

    def refresh_logs(self):
        try:
            logger = activity_log.get_logger()
            entries = logger.get_entries() if logger is not None else []
            idx = self.filter_combo.currentIndex()
            filt = self._FILTER_KEYS[idx] if 0 <= idx < len(self._FILTER_KEYS) else "all"
            if filt != "all":
                entries = [e for e in entries if e.get("status") == filt]

            self.count_label.setText(t("logs.count", count=len(entries)))
            has_rows = bool(entries)
            self.table.setVisible(has_rows)
            self.empty_label.setVisible(not has_rows)

            self.table.setRowCount(len(entries))
            for row, entry in enumerate(entries):
                status = str(entry.get("status", "success") or "success")
                values = (
                    self._format_time(entry),
                    self._format_source(entry.get("source")),
                    self._format_rule(entry.get("rule")),
                    self._format_change(entry),
                    self._format_status(entry),
                )
                for col, text in enumerate(values):
                    item = QTableWidgetItem(text)
                    if col == 0:
                        item.setTextAlignment(Qt.AlignCenter)
                    elif col == 4:
                        item.setTextAlignment(Qt.AlignCenter)
                        item.setForeground(self._status_color(status))
                    else:
                        item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
                    self.table.setItem(row, col, item)
        except RuntimeError:
            pass

    def _clear_logs(self):
        logger = activity_log.get_logger()
        if logger is not None:
            logger.clear()
        self.refresh_logs()
        self.win.show_info(t("logs.cleared"))


class SettingsWindow(FluentWindow):
    """Twinkle Tray style Windows 11 Fluent settings window."""

    logEntryAdded = Signal()

    def __init__(self, config, profile_manager, hk=None, sm=None, app_detector=None, live_bus=None):
        self._page_ani = None
        self._animating_widget = None
        super().__init__()
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.config = config
        self.pm = profile_manager
        self.hk = hk
        self.sm = sm
        self._app_detector = app_detector
        self.live_bus = live_bus
        self._force_quit = False
        self._shown_once = False
        self._logs_nav_item = None

        # Callbacks wired by main.py
        self._on_profiles_changed = None
        self._on_language_changed = None
        self._on_ambient_toggled = None
        self._on_ambient_curve_applied = None
        self._on_quit_for_update = None
        self._on_closed = None

        self._log_refresh_timer = QTimer(self)
        self._log_refresh_timer.setSingleShot(True)
        self._log_refresh_timer.setInterval(200)
        self._log_refresh_timer.timeout.connect(self._refresh_logs_if_visible)
        self.logEntryAdded.connect(self._schedule_log_refresh)

        self._log_listener = self._on_log_entry_from_worker
        logger = activity_log.get_logger()
        if logger is not None:
            logger.add_listener(self._log_listener)

        self._init_window()
        self._build_pages()
        if self.live_bus is not None:
            self.live_bus.targetChanged.connect(self.displays_page.on_live_target)
            self.live_bus.profileActivated.connect(self.displays_page.on_live_profile)
        self.navigationInterface.expand(useAni=False)
        self._apply_unified_surface()
        self._theme_cb = lambda _: QTimer.singleShot(0, self._apply_unified_surface)
        qconfig.themeChanged.connect(self._theme_cb)

    def _compute_adaptive_size(self):
        screen = QApplication.primaryScreen()
        if not screen:
            return (920, 660), (680, 480)
        avail = screen.availableGeometry()
        w = max(760, min(1020, int(avail.width() * 0.62)))
        h = max(560, min(760, int(avail.height() * 0.78)))
        w = min(w, avail.width() - 40)
        h = min(h, avail.height() - 40)
        min_w = min(680, avail.width() - 40)
        min_h = min(480, avail.height() - 40)
        return (w, h), (min_w, min_h)

    def _init_window(self):
        self.setWindowTitle(t("settings.title"))
        (w, h), (min_w, min_h) = self._compute_adaptive_size()
        self.setMinimumSize(min_w, min_h)
        self.resize(w, h)
        self.setWindowIcon(render_app_icon(64))

        # Plain title bar without icon
        self.titleBar.iconLabel.hide()
        self.titleBar.hBoxLayout.setContentsMargins(16, 0, 0, 0)

        # Fixed expanded sidebar, top margin reserves 48px for title bar (prevents overlap!)
        self.navigationInterface.setReturnButtonVisible(False)
        self.navigationInterface.setMenuButtonVisible(False)
        self.navigationInterface.setCollapsible(False)
        self.navigationInterface.setExpandWidth(210)
        self.navigationInterface.setMinimumExpandWidth(500)
        self.navigationInterface.setFixedWidth(210)
        self.navigationInterface.setIndicatorAnimationEnabled(False)
        self.navigationInterface.panel.vBoxLayout.setContentsMargins(0, 48, 0, 8)
        self.stackedWidget.setAnimationEnabled(False)

        self.apply_mica(self.config.get("mica_enabled", True))
        self._center_on_screen()

    def _updateStackedBackground(self):
        """Keep stackedWidget permanently transparent; skip QSS re-polish on tab switches."""
        pass

    def _apply_unified_surface(self):
        """Extend transparent Mica surface uniformly across sidebar, titlebar, and content."""
        try:
            self.stackedWidget.setProperty("isTransparent", True)
            self.stackedWidget.style().unpolish(self.stackedWidget)
            self.stackedWidget.style().polish(self.stackedWidget)
            self.stackedWidget.setStyleSheet("StackedWidget { background: transparent; border: none; }")
            self.stackedWidget.update()

            self.titleBar.setStyleSheet("background: transparent;")
            self.navigationInterface.setStyleSheet("background: transparent; border: none;")
            self.navigationInterface.panel.setStyleSheet("background: transparent; border: none;")
            if hasattr(self.navigationInterface.panel, "scrollArea"):
                self.navigationInterface.panel.scrollArea.setStyleSheet("background: transparent; border: none;")
                self.navigationInterface.panel.scrollArea.viewport().setStyleSheet("background: transparent;")
            for attr in (
                "general_page",
                "profiles_page",
                "schedule_page",
                "displays_page",
                "apps_page",
                "hotkeys_page",
                "about_page",
                "logs_page",
            ):
                page = getattr(self, attr, None)
                if page is not None:
                    page.setStyleSheet("QScrollArea { background: transparent; border: none; }")
                    page.viewport().setStyleSheet("background: transparent;")
                    page.container.setStyleSheet("background: transparent;")
        except RuntimeError:
            pass

    def _stop_page_animation(self):
        """Stop any running tab entrance animation and snap the page cleanly to (0, 0)."""
        ani = self._page_ani
        widget = self._animating_widget
        self._page_ani = None
        self._animating_widget = None
        if ani is not None:
            try:
                ani.stop()
                ani.deleteLater()
            except RuntimeError:
                pass
        if widget is not None:
            try:
                widget.move(0, 0)
            except RuntimeError:
                pass

    def resizeEvent(self, e):
        """Keep plain title bar cleanly aligned across the full window width."""
        self._stop_page_animation()
        super().resizeEvent(e)
        self.titleBar.move(0, 0)
        self.titleBar.resize(self.width(), self.titleBar.height())

    def _center_on_screen(self):
        screen = QApplication.primaryScreen()
        if not screen:
            return
        avail = screen.availableGeometry()
        x = avail.center().x() - self.width() // 2
        y = avail.center().y() - self.height() // 2
        self.move(x, y)

    def _build_pages(self):
        self.general_page = _GeneralPage(self)
        self.profiles_page = _ProfilesPage(self)
        self.schedule_page = _SchedulePage(self)
        self.displays_page = _DisplaysPage(self)
        self.apps_page = _AppsPage(self)
        self.hotkeys_page = _HotkeysPage(self)
        self.about_page = _AboutPage(self)
        self.logs_page = _LogsPage(self)

        nav_specs = [
            (self.general_page, FIF.SETTING, t("settings.tabs.general"), NavigationItemPosition.TOP),
            (self.profiles_page, FIF.BRIGHTNESS, t("settings.tabs.profiles"), NavigationItemPosition.TOP),
            (self.schedule_page, FIF.DATE_TIME, t("settings.tabs.schedule"), NavigationItemPosition.TOP),
            (self.displays_page, DISPLAY_ICON, t("settings.tabs.displays"), NavigationItemPosition.TOP),
            (self.apps_page, FIF.APPLICATION, t("settings.tabs.apps"), NavigationItemPosition.TOP),
            (self.hotkeys_page, KEYBOARD_ICON, t("settings.tabs.hotkeys"), NavigationItemPosition.TOP),
            (self.about_page, FIF.INFO, t("settings.tabs.about"), NavigationItemPosition.BOTTOM),
            (self.logs_page, FIF.DOCUMENT, t("settings.tabs.logs"), NavigationItemPosition.BOTTOM),
        ]
        for page, icon, label, pos in nav_specs:
            item = self.addSubInterface(page, icon, label, position=pos, isTransparent=True)
            item.setExpanded = lambda *a, **kw: None
            item.setToolTip("")
            if page is self.logs_page:
                self._logs_nav_item = item
                item.setVisible(bool(self.config.get("logging_enabled", False)))

    def _on_log_entry_from_worker(self, _entry):
        try:
            self.logEntryAdded.emit()
        except RuntimeError:
            pass

    def _schedule_log_refresh(self):
        try:
            if not self._log_refresh_timer.isActive():
                self._log_refresh_timer.start()
        except RuntimeError:
            pass

    def _refresh_logs_if_visible(self):
        try:
            if self.isVisible() and self.stackedWidget.currentWidget() is self.logs_page:
                self.logs_page.refresh_logs()
        except RuntimeError:
            pass

    def set_logs_tab_visible(self, visible):
        visible = bool(visible)
        if self._logs_nav_item is not None:
            self._logs_nav_item.setVisible(visible)
        if visible:
            self.logs_page.refresh_logs()
        elif self.stackedWidget.currentWidget() is self.logs_page:
            self.switchTo(self.about_page)

    def switchTo(self, interface: QWidget):
        """Switch tab immediately, reset scroll position, and play a subtle downward entrance slide."""
        if self.stackedWidget.currentWidget() is interface:
            return
        self._stop_page_animation()
        if hasattr(interface, "verticalScrollBar"):
            interface.verticalScrollBar().setValue(0)
        QStackedWidget.setCurrentWidget(self.stackedWidget.view, interface)
        if self.isVisible():
            interface.move(0, -18)
            ani = QPropertyAnimation(interface, b"pos", self)
            ani.setDuration(170)
            ani.setStartValue(QPoint(0, -18))
            ani.setEndValue(QPoint(0, 0))
            ani.setEasingCurve(QEasingCurve.OutCubic)

            def _on_finished():
                try:
                    interface.move(0, 0)
                except RuntimeError:
                    pass
                if self._page_ani is ani:
                    self._page_ani = None
                    self._animating_widget = None

            ani.finished.connect(_on_finished)
            self._animating_widget = interface
            self._page_ani = ani
            ani.start()
        if interface is self.displays_page:
            self.displays_page.update_quick_state()
            QTimer.singleShot(60, lambda: self.displays_page.refresh_displays_async(force=False))
        elif interface is self.profiles_page:
            self.profiles_page.update_apply_button_state()
        elif interface is self.logs_page:
            self.logs_page.refresh_logs()

    def refresh_displays_if_visible(self):
        """Always update cached status text; poll hardware only when Displays page is visible."""
        try:
            self.displays_page.update_quick_state()
            self.profiles_page.update_apply_button_state()
            if self.isVisible() and self.stackedWidget.currentWidget() is self.displays_page:
                self.displays_page.refresh_displays_async(force=False)
        except RuntimeError:
            pass

    def _profile_display_names(self):
        return [t_profile(n) for n in self.pm.get_profile_names()]

    def _display_to_key(self, display_name):
        for n in self.pm.get_profile_names():
            if t_profile(n) == display_name:
                return n
        return display_name

    def apply_mica(self, enabled):
        if hasattr(self, "setMicaEffectEnabled"):
            try:
                self.setMicaEffectEnabled(bool(enabled))
            except Exception:
                pass
        self._apply_unified_surface()

    def sync_ambient_hints(self, enabled):
        try:
            self.displays_page.set_ambient_hint_visible(enabled)
        except RuntimeError:
            pass

    def sync_ambient_switch(self, enabled):
        try:
            self.general_page.ambient_card.setChecked(enabled)
            self.sync_ambient_hints(enabled)
            self.displays_page.update_quick_state(skip_sliders=True)
        except RuntimeError:
            pass

    def disable_ambient_from_manual_colour(self):
        if not self.config.get("ambient_mode", False):
            return
        self.config.set("ambient_mode", False)
        self.sync_ambient_switch(False)
        if self._on_ambient_toggled:
            try:
                self._on_ambient_toggled(False, False)
            except TypeError:
                self._on_ambient_toggled(False)

    def notify_profiles_changed(self):
        self.schedule_page.refresh_profile_options()
        self.apps_page.refresh_profile_options()
        self.hotkeys_page.rebuild_profile_rows()
        self.displays_page.refresh_profile_options()
        if self._on_profiles_changed:
            self._on_profiles_changed()

    def show_info(self, text):
        InfoBar.success(
            title="",
            content=text,
            parent=self,
            position=InfoBarPosition.TOP_RIGHT,
            duration=2400,
        )

    def show_warning(self, text):
        InfoBar.warning(
            title="",
            content=text,
            parent=self,
            position=InfoBarPosition.TOP_RIGHT,
            duration=3200,
        )

    def show_window(self, page_key=None):
        """Bring the settings window to the front properly sized on first show."""
        if not self._shown_once:
            (w, h), _ = self._compute_adaptive_size()
            self.resize(w, h)
            self._center_on_screen()
            self._shown_once = True
        if page_key == "general":
            self.switchTo(self.general_page)
        if not self.isVisible():
            self.show()
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self.refresh_displays_if_visible()

    def closeEvent(self, event):
        """Flush pending saves, release signals/listeners, and destroy the window to free memory."""
        try:
            if hasattr(self, "profiles_page") and self.profiles_page._autosave_timer.isActive():
                self.profiles_page._autosave_timer.stop()
                self.profiles_page._persist_current_profile(apply_if_active=False)
        except RuntimeError:
            pass
        try:
            if hasattr(self, "displays_page") and self.displays_page._transition_timer.isActive():
                self.displays_page._transition_timer.stop()
                self.config.set("transition_ms", self.displays_page.transition_card.value())
        except RuntimeError:
            pass

        self._stop_page_animation()
        try:
            self._log_refresh_timer.stop()
        except RuntimeError:
            pass
        try:
            qconfig.themeChanged.disconnect(self._theme_cb)
        except (RuntimeError, TypeError):
            pass

        if self.live_bus is not None:
            try:
                self.live_bus.targetChanged.disconnect(self.displays_page.on_live_target)
            except (RuntimeError, TypeError):
                pass
            try:
                self.live_bus.profileActivated.disconnect(self.displays_page.on_live_profile)
            except (RuntimeError, TypeError):
                pass

        logger = activity_log.get_logger()
        if logger is not None:
            logger.remove_listener(self._log_listener)

        self.hide()
        cb = self._on_closed
        self._on_closed = None
        if cb is not None:
            try:
                cb(self)
            except Exception:
                pass
        event.accept()
