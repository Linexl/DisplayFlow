"""
DisplayPal — Twinkle Tray Style Settings Window
Built with PySide6-Fluent-Widgets (FluentWindow, WinUI 3 cards, light/dark/mica themes).
All hardware operations, hotkey reloads, and network lookups run asynchronously.
"""

import json
import threading
import urllib.request
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QProgressBar,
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
    InfoBar,
    InfoBarPosition,
    LineEdit,
    MessageBoxBase,
    NavigationItemPosition,
    PrimaryPushButton,
    PushButton,
    ScrollArea,
    SegmentedWidget,
    StrongBodyLabel,
    SubtitleLabel,
    TitleLabel,
    Theme,
    setTheme,
)

import autostart
import display
from config import DEFAULTS
from i18n import get_available_languages, load_language, t, t_profile
from ui.dialogs import UpdateDialog
from ui.fluent_components import (
    ComboRowCard,
    DebugBanner,
    ExpandableRowCard,
    SettingRowCard,
    SliderRowCard,
    SwitchRowCard,
    safe_icon,
)
from ui.workers import HardwareDispatcher, run_async
from updater import CURRENT_VERSION, check_for_update


def apply_global_theme(theme_str):
    """Apply Light, Dark, or Follow System theme globally."""
    mapping = {
        "auto": Theme.AUTO,
        "light": Theme.LIGHT,
        "dark": Theme.DARK,
    }
    setTheme(mapping.get(theme_str, Theme.AUTO))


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
    """Base scrollable page with Twinkle Tray style title header & optional debug banner."""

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

    def sync_debug_banner(self):
        self.debug_banner.setVisible(display.is_debug_mode())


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

        # Ambient mode
        self.ambient_card = SwitchRowCard(
            t("general.ambient"),
            t("general.ambient_desc"),
            checked=win.config.get("ambient_mode", False),
            parent=self.container,
        )
        self.ambient_card.toggled.connect(lambda v: win.config.set("ambient_mode", v))
        self.v_layout.addWidget(self.ambient_card)

        # Language
        langs = get_available_languages()
        self._lang_names = [name for _, name in langs]
        self._lang_codes = [code for code, _ in langs]
        cur_code = win.config.get("language", "en")
        cur_lang_name = next((name for code, name in langs if code == cur_code), self._lang_names[0])
        self.lang_card = ComboRowCard(
            t("general.language"),
            items=self._lang_names,
            current=cur_lang_name,
            width=180,
            parent=self.container,
        )
        self.lang_card.combo.currentTextChanged.connect(self._on_lang_change)
        self.v_layout.addWidget(self.lang_card)

        # Theme (Twinkle Tray style)
        self._theme_items = [
            ("auto", t("general.theme_auto")),
            ("light", t("general.theme_light")),
            ("dark", t("general.theme_dark")),
        ]
        cur_theme = win.config.get("theme", "auto")
        cur_theme_label = next((lbl for code, lbl in self._theme_items if code == cur_theme), self._theme_items[0][1])
        self.theme_card = ComboRowCard(
            t("general.theme"),
            items=[lbl for _, lbl in self._theme_items],
            current=cur_theme_label,
            width=180,
            parent=self.container,
        )
        self.theme_card.combo.currentTextChanged.connect(self._on_theme_change)
        self.v_layout.addWidget(self.theme_card)

        # Mica blur toggle
        self.mica_card = SwitchRowCard(
            t("general.mica"),
            t("general.mica_desc"),
            checked=win.config.get("mica_enabled", False),
            parent=self.container,
        )
        self.mica_card.toggled.connect(self._on_mica_toggle)
        self.v_layout.addWidget(self.mica_card)

        # Debug mode toggle
        self.debug_card = SwitchRowCard(
            t("general.debug_mode"),
            t("general.debug_mode_desc"),
            checked=display.is_debug_mode(),
            parent=self.container,
        )
        self.debug_card.toggled.connect(win.set_debug_mode)
        self.v_layout.addWidget(self.debug_card)

        # Transition speed (debounced save)
        ms = int(win.config.get("transition_ms", 0))
        self.transition_card = SliderRowCard(
            t("general.transition"),
            minimum=0,
            maximum=2000,
            value=ms,
            suffix=" ms",
            icon=safe_icon("SPEED_HIGH", FIF.SYNC),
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

        # Current Status card (async refresh)
        status_card = CardWidget(self.container)
        status_card.setBorderRadius(8)
        s_layout = QVBoxLayout(status_card)
        s_layout.setContentsMargins(20, 14, 20, 14)
        s_layout.setSpacing(8)
        s_head = QHBoxLayout()
        s_head.addWidget(StrongBodyLabel(t("general.status"), status_card))
        s_head.addStretch(1)
        self._refresh_status_btn = PushButton(t("general.refresh_status"), status_card)
        self._refresh_status_btn.clicked.connect(self.refresh_status_async)
        s_head.addWidget(self._refresh_status_btn)
        s_layout.addLayout(s_head)

        self._status_body = CaptionLabel(t("common.loading"), status_card)
        self._status_body.setWordWrap(True)
        s_layout.addWidget(self._status_body)
        self.v_layout.addWidget(status_card)

        self.v_layout.addStretch(1)
        self.refresh_status_async()

    def _on_autostart(self, enabled):
        self.win.config.set("auto_start", enabled)
        run_async(lambda: autostart.sync_autostart(self.win.config))

    def _on_lang_change(self, name):
        idx = self._lang_names.index(name) if name in self._lang_names else 0
        code = self._lang_codes[idx]
        if code == self.win.config.get("language", "en"):
            return
        self.win.config.set("language", code)
        load_language(code)
        if self.win._on_language_changed:
            QTimer.singleShot(10, lambda: self.win._on_language_changed(name))

    def _on_theme_change(self, label):
        code = next((c for c, lbl in self._theme_items if lbl == label), "auto")
        self.win.config.set("theme", code)
        apply_global_theme(code)

    def _on_mica_toggle(self, enabled):
        self.win.config.set("mica_enabled", enabled)
        self.win.apply_mica(enabled)

    def _update_transition_label(self, ms):
        if ms == 0:
            self.transition_card.value_label.setText(t("general.instant"))
        else:
            self.transition_card.value_label.setText(f"{ms} ms")

    def _on_transition_change(self, ms):
        self._update_transition_label(ms)
        self._transition_timer.start()

    def refresh_status_async(self):
        def fetch():
            return (
                self.win.pm.get_active(),
                display.get_brightness(),
                display.get_colour_temperature(),
                display.get_refresh_rate(),
                display.get_monitor_count(),
                self.win.pm.is_locked(),
                display.is_dimmed(),
                self.win.config.get("ambient_mode", False),
            )

        def apply(data):
            if not data:
                return
            active, b, k, rr, monitors, locked, dimmed, ambient = data
            b_str = f"{b}%" if b is not None else t("general.unknown")
            r_str = f"{rr} Hz" if rr else t("general.unknown")
            flags = []
            if locked:
                flags.append(t("general.locked"))
            if dimmed:
                flags.append(t("general.dimmed"))
            if ambient:
                flags.append(t("general.ambient_label"))
            flag_str = f" [{' | '.join(flags)}]" if flags else ""
            mon_str = (
                t("general.monitors", count=monitors)
                if monitors > 1
                else t("general.monitor_single")
            )
            text = "\n".join([
                f"{t('general.profile', name=t_profile(active))}{flag_str}",
                t("general.status_brightness", value=b_str),
                t("general.status_colour_temp", kelvin=k),
                t("general.status_refresh_rate", value=r_str),
                t("general.status_monitors", value=mon_str),
            ])
            try:
                self._status_body.setText(text)
            except RuntimeError:
                pass

        run_async(fetch, on_result=apply)


class _ProfilesPage(_BaseSettingsPage):
    hotkeyRecorded = Signal(str)

    def __init__(self, win):
        super().__init__(
            "profilesPage",
            t("settings.tabs.profiles"),
            t("profiles.subtitle"),
            parent=win,
        )
        self.win = win
        self._current_key = None
        self._refresh_rates_loaded = False

        # Selector bar
        sel_card = CardWidget(self.container)
        sel_card.setBorderRadius(8)
        sel_layout = QHBoxLayout(sel_card)
        sel_layout.setContentsMargins(16, 12, 16, 12)
        sel_layout.setSpacing(8)

        self.segmented = SegmentedWidget(sel_card)
        sel_layout.addWidget(self.segmented, 1)

        add_btn = PushButton(safe_icon("ADD", FIF.ADD), t("profiles.add"), sel_card)
        add_btn.clicked.connect(self._add_profile)
        sel_layout.addWidget(add_btn)

        del_btn = PushButton(safe_icon("DELETE", FIF.DELETE), t("profiles.delete"), sel_card)
        del_btn.clicked.connect(self._delete_profile)
        sel_layout.addWidget(del_btn)
        self.v_layout.addWidget(sel_card)

        # Brightness slider card
        self.brightness_card = SliderRowCard(
            t("profiles.brightness"),
            0, 100, 70, suffix="%",
            icon=safe_icon("BRIGHTNESS", FIF.BRIGHTNESS),
            parent=self.container,
        )
        self.v_layout.addWidget(self.brightness_card)

        # Colour temperature slider card
        self.temp_card = SliderRowCard(
            t("profiles.colour_temp"),
            1200, 6500, 6500, suffix="K",
            icon=safe_icon("CONSTRACT", FIF.CONSTRACT),
            parent=self.container,
        )
        self.v_layout.addWidget(self.temp_card)

        # Refresh rate (async populated so opening window never blocks)
        self.refresh_card = ComboRowCard(
            t("profiles.refresh_rate"),
            items=[t("profiles.no_change")],
            current=t("profiles.no_change"),
            width=180,
            parent=self.container,
        )
        self.v_layout.addWidget(self.refresh_card)

        # Hotkey card
        hk_card = SettingRowCard(t("profiles.hotkey"), parent=self.container)
        self.hotkey_edit = LineEdit(hk_card)
        self.hotkey_edit.setFixedWidth(180)
        hk_card.add_control(self.hotkey_edit)
        self.record_btn = PushButton(t("profiles.record"), hk_card)
        self.record_btn.clicked.connect(self._record_hotkey)
        hk_card.add_control(self.record_btn)
        self.v_layout.addWidget(hk_card)

        self.hotkeyRecorded.connect(self._finish_record)

        # Action buttons
        actions = QHBoxLayout()
        actions.setSpacing(8)
        apply_btn = PushButton(t("profiles.apply_now"), self.container)
        apply_btn.clicked.connect(self._apply_preview)
        actions.addWidget(apply_btn)

        save_btn = PrimaryPushButton(t("profiles.save"), self.container)
        save_btn.clicked.connect(self._save_profile)
        actions.addWidget(save_btn)

        actions.addStretch(1)

        revert_btn = PushButton(t("profiles.revert"), self.container)
        revert_btn.clicked.connect(self._revert_profile)
        actions.addWidget(revert_btn)

        restore_btn = PushButton(t("profiles.restore_all"), self.container)
        restore_btn.clicked.connect(self._restore_all_defaults)
        actions.addWidget(restore_btn)
        self.v_layout.addLayout(actions)

        self.v_layout.addStretch(1)

        self._rebuild_selector()
        self._load_refresh_rates_async()

    def _load_refresh_rates_async(self):
        def fetch():
            return display.get_available_refresh_rates()

        def apply(rates):
            try:
                no_change = t("profiles.no_change")
                options = [no_change] + [f"{r} Hz" for r in (rates or [])]
                self.refresh_card.combo.clear()
                self.refresh_card.combo.addItems(options)
                self._refresh_rates_loaded = True
                if self._current_key:
                    self._load_profile_into_ui(self._current_key)
            except RuntimeError:
                pass

        run_async(fetch, on_result=apply)

    def _rebuild_selector(self, select_key=None):
        self.segmented.clear()
        keys = self.win.pm.get_profile_names()
        if not keys:
            return
        for key in keys:
            self.segmented.addItem(
                routeKey=key,
                text=t_profile(key),
                onClick=lambda checked=False, k=key: self._select_profile(k),
            )
        target = select_key if (select_key and select_key in keys) else keys[0]
        self.segmented.setCurrentItem(target)
        self._select_profile(target)

    def _select_profile(self, key):
        self._current_key = key
        self._load_profile_into_ui(key)

    def _load_profile_into_ui(self, key):
        profile = self.win.config.get_profile(key)
        if not profile:
            return
        self.brightness_card.setValue(profile.get("brightness", 70))
        self.temp_card.setValue(profile.get("colour_temp", 6500))
        self.hotkey_edit.setText(profile.get("hotkey", ""))
        rr = profile.get("refresh_rate", 0)
        label = f"{rr} Hz" if rr > 0 else t("profiles.no_change")
        if self.refresh_card.combo.findText(label) >= 0:
            self.refresh_card.combo.setCurrentText(label)
        else:
            self.refresh_card.combo.setCurrentText(t("profiles.no_change"))

    def _apply_preview(self):
        b = self.brightness_card.value()
        k = self.temp_card.value()
        run_async(lambda: self.win.pm.apply_preview(b, k))
        self.win.show_info(t("profiles.preview", brightness=b, kelvin=k))

    def _save_profile(self):
        if not self._current_key:
            return
        name = self._current_key
        rr_str = self.refresh_card.combo.currentText()
        rr = int(rr_str.replace(" Hz", "")) if rr_str != t("profiles.no_change") else 0
        profile = {
            "brightness": self.brightness_card.value(),
            "colour_temp": self.temp_card.value(),
            "hotkey": self.hotkey_edit.text().strip(),
            "refresh_rate": rr,
        }
        self.win.config.set_profile(name, profile)

        # Background reload so Save never freezes UI
        hk = self.win.hk
        is_active = (name == self.win.pm.get_active())
        def bg_sync():
            if hk:
                hk.reload()
            if is_active:
                self.win.pm.switch(name)
        run_async(bg_sync)

        self.win.notify_profiles_changed()
        self.win.show_info(t("profiles.saved", name=t_profile(name)))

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
        self._rebuild_selector(name)
        self.win.notify_profiles_changed()
        if self.win.hk:
            hk = self.win.hk
            run_async(hk.reload)
        self.win.show_info(t("profiles.created", name=name))

    def _delete_profile(self):
        """Instant non-blocking profile deletion (hardware switch & hotkey reload run async)."""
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

        # Update active_profile immediately in config so UI stays consistent
        if was_active:
            self.win.config.set_active_profile(next_key)

        # Update UI immediately — zero lag!
        self._rebuild_selector(next_key)
        self.win.notify_profiles_changed()
        self.win.show_info(t("profiles.deleted", name=t_profile(name)))

        # Perform hardware switch & hotkey reload in background thread
        hk = self.win.hk
        def bg_cleanup():
            if was_active:
                self.win.pm.switch(next_key, force=True)
            if hk:
                hk.reload()
        run_async(bg_cleanup)

    def _revert_profile(self):
        if not self._current_key:
            return
        name = self._current_key
        default_profile = DEFAULTS["profiles"].get(name)
        if default_profile:
            self.win.config.set_profile(name, dict(default_profile))
            self._load_profile_into_ui(name)
            self.win.show_info(t("profiles.reverted", name=t_profile(name)))

    def _restore_all_defaults(self):
        profiles = self.win.config.get_all_profiles()
        for name, default_profile in DEFAULTS["profiles"].items():
            profiles[name] = dict(default_profile)
        self.win.config.set("profiles", profiles)
        self._rebuild_selector(self._current_key)
        self.win.notify_profiles_changed()
        if self.win.hk:
            hk = self.win.hk
            run_async(hk.reload)
        self.win.show_info(t("profiles.restored"))

    def _record_hotkey(self):
        self.record_btn.setText(t("profiles.press_keys"))
        self.record_btn.setEnabled(False)

        def do_record():
            import keyboard
            combo = keyboard.read_hotkey(suppress=False)
            self.hotkeyRecorded.emit(combo)

        threading.Thread(target=do_record, daemon=True).start()

    def _finish_record(self, combo):
        self.hotkey_edit.setText(combo)
        self.record_btn.setText(t("profiles.record"))
        self.record_btn.setEnabled(True)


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

        # Sunrise / Sunset switch card
        self.sun_card = SwitchRowCard(
            t("schedule.sunrise_sunset"),
            t("schedule.auto_switch_sun"),
            checked=sun_cfg.get("enabled", False),
            parent=self.container,
        )
        self.sun_card.toggled.connect(lambda _: self._save_sun_schedule())
        self.v_layout.addWidget(self.sun_card)

        # Profile mapping card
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
        m_layout.addWidget(self.sunrise_combo)

        m_layout.addSpacing(12)
        m_layout.addWidget(BodyLabel(t("schedule.sunset"), map_card))
        self.sunset_combo = ComboBox(map_card)
        self.sunset_combo.addItems(disp_names)
        self.sunset_combo.setCurrentText(t_profile(sun_cfg.get("sunset_profile", "Code")))
        self.sunset_combo.setFixedWidth(120)
        m_layout.addWidget(self.sunset_combo)

        m_layout.addStretch(1)
        self.sun_times_label = CaptionLabel("", map_card)
        m_layout.addWidget(self.sun_times_label)
        self.v_layout.addWidget(map_card)

        # Expandable Solar Coordinates card (matches Twinkle Tray screenshot 4!)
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
        self.lat_edit.setText(str(sun_cfg.get("latitude", 0.0)))
        self.lat_edit.setFixedWidth(95)
        coord_row.addWidget(self.lat_edit)

        coord_row.addSpacing(8)
        coord_row.addWidget(BodyLabel(t("schedule.lon"), self.coords_card.body_widget))
        self.lon_edit = LineEdit(self.coords_card.body_widget)
        self.lon_edit.setText(str(sun_cfg.get("longitude", 0.0)))
        self.lon_edit.setFixedWidth(95)
        coord_row.addWidget(self.lon_edit)

        detect_btn = PushButton(t("schedule.detect"), self.coords_card.body_widget)
        detect_btn.clicked.connect(self._detect_location)
        coord_row.addWidget(detect_btn)

        save_sun_btn = PrimaryPushButton(t("schedule.save_sun"), self.coords_card.body_widget)
        save_sun_btn.clicked.connect(self._save_sun_schedule)
        coord_row.addWidget(save_sun_btn)
        coord_row.addStretch(1)
        self.coords_card.body_layout.addLayout(coord_row)
        self.v_layout.addWidget(self.coords_card)

        # Fixed Time Rules section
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
            self._add_rule_row(rule.get("time", ""), rule.get("profile", "Work"))

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        add_btn = PushButton(t("schedule.add_rule"), self.container)
        add_btn.clicked.connect(lambda: self._add_rule_row("12:00", "Work"))
        btn_row.addWidget(add_btn)

        save_btn = PrimaryPushButton(t("schedule.save_rules"), self.container)
        save_btn.clicked.connect(self._save_schedule)
        btn_row.addWidget(save_btn)
        btn_row.addStretch(1)
        self.v_layout.addLayout(btn_row)

        self.v_layout.addStretch(1)
        self._refresh_sun_times()

    def _add_rule_row(self, time_str, profile_name):
        card = CardWidget(self.container)
        card.setBorderRadius(8)
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(10)

        time_edit = LineEdit(card)
        time_edit.setPlaceholderText("HH:MM")
        time_edit.setText(time_str)
        time_edit.setFixedWidth(95)
        row.addWidget(time_edit)

        combo = ComboBox(card)
        combo.addItems(self.win._profile_display_names())
        combo.setCurrentText(t_profile(profile_name))
        combo.setFixedWidth(130)
        row.addWidget(combo)

        row.addStretch(1)
        rm_btn = PushButton(t("schedule.remove_rule"), card)
        row.addWidget(rm_btn)

        entry = (time_edit, combo, card)
        self._rule_rows.append(entry)

        def remove():
            self._rule_rows = [e for e in self._rule_rows if e[2] != card]
            card.deleteLater()

        rm_btn.clicked.connect(remove)
        self._rules_container.addWidget(card)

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
            self.win.show_warning(t("schedule.invalid_latlon"))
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
        self.win.show_info(t("schedule.sun_saved"))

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
        self.win.show_info(t("schedule.saved_rules", count=len(rules)))

    def refresh_profile_options(self):
        disp = self.win._profile_display_names()
        for combo in (self.sunrise_combo, self.sunset_combo):
            cur = combo.currentText()
            combo.clear()
            combo.addItems(disp)
            if cur in disp:
                combo.setCurrentText(cur)
        for _te, combo, _c in self._rule_rows:
            cur = combo.currentText()
            combo.clear()
            combo.addItems(disp)
            if cur in disp:
                combo.setCurrentText(cur)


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

        self.app_aware_card = SwitchRowCard(
            t("apps.enable_app_aware"),
            t("apps.app_aware_desc"),
            checked=win.config.get("app_aware_enabled", True),
            parent=self.container,
        )
        self.app_aware_card.toggled.connect(lambda v: win.config.set("app_aware_enabled", v))
        self.v_layout.addWidget(self.app_aware_card)

        self.game_card = ComboRowCard(
            t("apps.game_detect"),
            items=disp_names,
            current=t_profile(win.config.get("game_detect_profile", "Game")),
            width=150,
            parent=self.container,
        )
        self.game_card.combo.currentTextChanged.connect(
            lambda v: win.config.set("game_detect_profile", win._display_to_key(v))
        )
        self.v_layout.addWidget(self.game_card)

        self.prod_switch_card = SwitchRowCard(
            t("apps.productivity_detect"),
            checked=win.config.get("productivity_detect_enabled", False),
            parent=self.container,
        )
        self.prod_switch_card.toggled.connect(
            lambda v: win.config.set("productivity_detect_enabled", v)
        )
        self.v_layout.addWidget(self.prod_switch_card)

        self.prod_card = ComboRowCard(
            t("apps.productivity_switch"),
            items=disp_names,
            current=t_profile(win.config.get("productivity_detect_profile", "Work")),
            width=150,
            parent=self.container,
        )
        self.prod_card.combo.currentTextChanged.connect(
            lambda v: win.config.set("productivity_detect_profile", win._display_to_key(v))
        )
        self.v_layout.addWidget(self.prod_card)

        # Custom App Rules header
        self.v_layout.addSpacing(8)
        self.v_layout.addWidget(StrongBodyLabel(t("apps.custom_rules"), self.container))
        desc = CaptionLabel(t("apps.custom_rules_desc"), self.container)
        desc.setTextColor("#666666", "#B0B0B0")
        self.v_layout.addWidget(desc)

        self._rules_container = QVBoxLayout()
        self._rules_container.setSpacing(8)
        self.v_layout.addLayout(self._rules_container)

        for rule in win.config.get("app_rules", []):
            self._add_rule_row(rule.get("exe", ""), rule.get("profile", "Work"))

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        add_btn = PushButton(t("apps.add_rule"), self.container)
        add_btn.clicked.connect(lambda: self._add_rule_row("", "Work"))
        btn_row.addWidget(add_btn)

        save_btn = PrimaryPushButton(t("apps.save_rules"), self.container)
        save_btn.clicked.connect(self._save_rules)
        btn_row.addWidget(save_btn)

        games_btn = PushButton(t("apps.show_games"), self.container)
        games_btn.clicked.connect(self._show_games_count)
        btn_row.addWidget(games_btn)
        btn_row.addStretch(1)
        self.v_layout.addLayout(btn_row)

        self.v_layout.addStretch(1)

    def _add_rule_row(self, exe_name, profile_name):
        card = CardWidget(self.container)
        card.setBorderRadius(8)
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(10)

        exe_edit = LineEdit(card)
        exe_edit.setPlaceholderText("app.exe")
        exe_edit.setText(exe_name)
        exe_edit.setFixedWidth(200)
        row.addWidget(exe_edit)

        combo = ComboBox(card)
        combo.addItems(self.win._profile_display_names())
        combo.setCurrentText(t_profile(profile_name))
        combo.setFixedWidth(130)
        row.addWidget(combo)

        row.addStretch(1)
        rm_btn = PushButton(t("schedule.remove_rule"), card)
        row.addWidget(rm_btn)

        entry = (exe_edit, combo, card)
        self._app_rows.append(entry)

        def remove():
            self._app_rows = [e for e in self._app_rows if e[2] != card]
            card.deleteLater()

        rm_btn.clicked.connect(remove)
        self._rules_container.addWidget(card)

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
        self.win.show_info(t("apps.saved_rules", count=len(rules)))

    def _show_games_count(self):
        from appdetect import _known_game_exes, _games_scanned
        if _games_scanned:
            self.win.show_info(t("apps.games_count", count=len(_known_game_exes)))
        else:
            self.win.show_info(t("apps.games_loading"))

    def refresh_profile_options(self):
        disp = self.win._profile_display_names()
        for combo in (self.game_card.combo, self.prod_card.combo):
            cur = combo.currentText()
            combo.clear()
            combo.addItems(disp)
            if cur in disp:
                combo.setCurrentText(cur)
        for _ee, combo, _c in self._app_rows:
            cur = combo.currentText()
            combo.clear()
            combo.addItems(disp)
            if cur in disp:
                combo.setCurrentText(cur)


class _HotkeysPage(_BaseSettingsPage):
    def __init__(self, win):
        super().__init__(
            "hotkeysPage",
            t("hotkeys.title"),
            t("hotkeys.subtitle"),
            parent=win,
        )
        rows = [
            (t("hotkeys.profiles_label"), "Ctrl + Alt + 1 / 2 / 3 / 4"),
            (t("hotkeys.quick_dim_label"), "Ctrl + Alt + D"),
            (t("hotkeys.lock_label"), "Ctrl + Alt + L"),
            (t("hotkeys.panic_label"), "Ctrl + Alt + P"),
            (t("hotkeys.brightness_fine_label"), "Ctrl + Alt + Shift + ↑ / ↓"),
            (t("hotkeys.brightness_coarse_label"), "Ctrl + Alt + Shift + PgUp / PgDn"),
            (t("hotkeys.colour_temp_label"), "Ctrl + Alt + Shift + ← / →"),
        ]
        for label, keys in rows:
            card = SettingRowCard(label, parent=self.container)
            badge = StrongBodyLabel(keys, card)
            card.add_control(badge)
            self.v_layout.addWidget(card)
        self.v_layout.addStretch(1)


class _StatsPage(_BaseSettingsPage):
    def __init__(self, win):
        super().__init__("statsPage", t("stats.title"), parent=win)
        self.win = win

        head = QHBoxLayout()
        head.addStretch(1)
        refresh_btn = PushButton(safe_icon("SYNC", FIF.SYNC), t("stats.refresh"), self.container)
        refresh_btn.clicked.connect(self.refresh_stats)
        head.addWidget(refresh_btn)
        self.v_layout.addLayout(head)

        self.today_card = CardWidget(self.container)
        self.today_card.setBorderRadius(8)
        self.today_layout = QVBoxLayout(self.today_card)
        self.today_layout.setContentsMargins(20, 14, 20, 14)
        self.today_layout.setSpacing(8)
        self.v_layout.addWidget(self.today_card)

        self.week_card = CardWidget(self.container)
        self.week_card.setBorderRadius(8)
        self.week_layout = QVBoxLayout(self.week_card)
        self.week_layout.setContentsMargins(20, 14, 20, 14)
        self.week_layout.setSpacing(8)
        self.v_layout.addWidget(self.week_card)

        self.v_layout.addStretch(1)
        self.refresh_stats()

    def refresh_stats(self):
        if not self.win.stats:
            return
        self._populate(self.today_layout, self.today_card, t("stats.today"), self.win.stats.get_today_stats())
        self._populate(self.week_layout, self.week_card, t("stats.this_week"), self.win.stats.get_week_stats())

    def _populate(self, layout, card, heading, data):
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

        layout.addWidget(StrongBodyLabel(heading, card))
        if not data:
            empty = CaptionLabel(t("stats.no_data"), card)
            empty.setTextColor("#666666", "#B0B0B0")
            layout.addWidget(empty)
            return

        bar_colours = {
            "Work": "#508CFF",
            "Code": "#FFB432",
            "Game": "#32C850",
            "Cinema": "#B43CB4",
        }
        max_val = max(data.values()) if data else 1
        for profile, seconds in sorted(data.items(), key=lambda x: -x[1]):
            row = QHBoxLayout()
            row.setSpacing(10)
            lbl = BodyLabel(t_profile(profile), card)
            lbl.setFixedWidth(72)
            row.addWidget(lbl)

            bar = QProgressBar(card)
            bar.setRange(0, max(1, max_val))
            bar.setValue(seconds)
            bar.setTextVisible(False)
            bar.setFixedHeight(14)
            color = bar_colours.get(profile, "#6496FF")
            bar.setStyleSheet(
                f"QProgressBar {{ background-color: rgba(128,128,128,0.18); border-radius: 7px; border: none; }}"
                f"QProgressBar::chunk {{ background-color: {color}; border-radius: 7px; }}"
            )
            row.addWidget(bar, 1)

            dur = CaptionLabel(self.win.stats.format_duration(seconds), card)
            dur.setFixedWidth(96)
            dur.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row.addWidget(dur)
            layout.addLayout(row)

    @staticmethod
    def _clear_layout(layout):
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()


class _AboutPage(_BaseSettingsPage):
    updateResult = Signal(object, object)

    def __init__(self, win):
        super().__init__("aboutPage", t("settings.tabs.about"), parent=win)
        self.win = win
        self.updateResult.connect(self._handle_update_result)

        hero = CardWidget(self.container)
        hero.setBorderRadius(8)
        h_layout = QHBoxLayout(hero)
        h_layout.setContentsMargins(24, 20, 24, 20)
        h_layout.setSpacing(18)

        logo_path = Path(__file__).parent.parent / "assets" / "mousewheel_logo.png"
        if logo_path.exists():
            pm = QPixmap(str(logo_path))
            if not pm.isNull():
                lbl = QLabel(hero)
                lbl.setPixmap(pm.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                h_layout.addWidget(lbl)

        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(SubtitleLabel(t("app.name"), hero))
        col.addWidget(CaptionLabel(t("about.version", version=CURRENT_VERSION), hero))
        col.addWidget(BodyLabel(t("about.product_by"), hero))
        tag = CaptionLabel(t("about.tagline"), hero)
        tag.setTextColor("#666666", "#B0B0B0")
        col.addWidget(tag)
        h_layout.addLayout(col, 1)
        self.v_layout.addWidget(hero)

        # Update card
        update_card = SettingRowCard(t("about.check_update"), parent=self.container)
        check_btn = PrimaryPushButton(t("about.check_update"), update_card)
        check_btn.clicked.connect(self._check_update)
        update_card.add_control(check_btn)
        self.v_layout.addWidget(update_card)

        # Feedback card
        fb_card = SettingRowCard(t("about.feedback_support"), "feedback@mousewheeldigital.com", parent=self.container)
        copy_btn = PushButton(t("about.copy"), fb_card)
        copy_btn.clicked.connect(self._copy_email)
        fb_card.add_control(copy_btn)
        self.v_layout.addWidget(fb_card)

        # Links row
        links = QHBoxLayout()
        links.setSpacing(8)
        web_btn = PushButton("mousewheeldigital.com", self.container)
        web_btn.clicked.connect(lambda: __import__("webbrowser").open("https://www.mousewheeldigital.com/"))
        links.addWidget(web_btn)

        gh_btn = PushButton("GitHub: MorlachAU/DisplayPal", self.container)
        gh_btn.clicked.connect(lambda: __import__("webbrowser").open("https://github.com/MorlachAU/DisplayPal"))
        links.addWidget(gh_btn)

        donate_btn = PushButton(t("general.donate"), self.container)
        donate_btn.clicked.connect(lambda: __import__("webbrowser").open("https://buymeacoffee.com/mousewheeldigital"))
        links.addWidget(donate_btn)
        links.addStretch(1)
        self.v_layout.addLayout(links)

        credits = CaptionLabel(t("about.credits"), self.container)
        credits.setTextColor("#666666", "#B0B0B0")
        self.v_layout.addWidget(credits)
        self.v_layout.addStretch(1)

    def _copy_email(self):
        QApplication.clipboard().setText("feedback@mousewheeldigital.com")
        self.win.show_info(t("about.copied"))

    def _check_update(self):
        self.win.show_info(t("about.checking_update"))
        check_for_update(lambda version, url: self.updateResult.emit(version, url))

    def _handle_update_result(self, version, url):
        if version and url:
            dlg = UpdateDialog(version, url, self.win)
            dlg.exec()
        else:
            self.win.show_info(t("about.up_to_date"))


class SettingsWindow(FluentWindow):
    """Twinkle Tray style Windows 11 Fluent settings window."""

    def __init__(self, config, profile_manager, hk=None, sm=None, stats=None, app_detector=None):
        super().__init__()
        self.config = config
        self.pm = profile_manager
        self.hk = hk
        self.sm = sm
        self.stats = stats
        self._app_detector = app_detector
        self._force_quit = False
        self._dispatcher = HardwareDispatcher(debounce_ms=40, parent=self)

        # Callbacks wired by main.py
        self._on_profiles_changed = None
        self._on_language_changed = None
        self._on_debug_changed = None

        self._init_window()
        self._build_pages()

    def _init_window(self):
        self.setWindowTitle(t("settings.title"))
        self.resize(920, 660)
        self.setMinimumSize(780, 560)

        icon_path = Path(__file__).parent.parent / "assets" / "icon.ico"
        if not icon_path.exists():
            icon_path = Path(__file__).parent.parent / "assets" / "mousewheel_logo.png"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.navigationInterface.setExpandWidth(210)
        self.apply_mica(self.config.get("mica_enabled", False))
        self._center_on_screen()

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
        self.apps_page = _AppsPage(self)
        self.hotkeys_page = _HotkeysPage(self)
        self.stats_page = _StatsPage(self)
        self.about_page = _AboutPage(self)

        self.addSubInterface(self.general_page, safe_icon("SETTING", FIF.SETTING), t("settings.tabs.general"))
        self.addSubInterface(self.profiles_page, safe_icon("BRIGHTNESS", FIF.BRIGHTNESS), t("settings.tabs.profiles"))
        self.addSubInterface(self.schedule_page, safe_icon("DATE_TIME", FIF.CALENDAR), t("settings.tabs.schedule"))
        self.addSubInterface(self.apps_page, safe_icon("APPLICATION", FIF.HOME), t("settings.tabs.apps"))
        self.addSubInterface(self.hotkeys_page, safe_icon("KEYBOARD_CLASSIC", FIF.EDIT), t("settings.tabs.hotkeys"))
        self.addSubInterface(self.stats_page, safe_icon("PIE_SINGLE", FIF.INFO), t("settings.tabs.stats"))

        # Bottom-left Debug Mode toggle icon (mirrors Twinkle Tray screenshots 3 & 4)
        self.navigationInterface.addItem(
            routeKey="debugToggle",
            icon=safe_icon("DEVELOPER_TOOLS", FIF.INFO),
            text=t("general.debug_mode"),
            onClick=lambda: self.set_debug_mode(not display.is_debug_mode()),
            selectable=False,
            tooltip=t("debug.nav_tooltip"),
            position=NavigationItemPosition.BOTTOM,
        )
        self.addSubInterface(
            self.about_page,
            safe_icon("INFO", FIF.INFO),
            t("settings.tabs.about"),
            position=NavigationItemPosition.BOTTOM,
        )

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

    def set_debug_mode(self, enabled):
        """Toggle Debug / Dry-Run Mode across the entire app without touching hardware."""
        enabled = bool(enabled)
        display.set_debug_mode(enabled)
        self.config.set("debug_mode", enabled)

        self.general_page.debug_card.setChecked(enabled)
        for page in (
            self.general_page,
            self.profiles_page,
            self.schedule_page,
            self.apps_page,
            self.hotkeys_page,
            self.stats_page,
            self.about_page,
        ):
            page.sync_debug_banner()

        self.general_page.refresh_status_async()
        self.profiles_page._load_refresh_rates_async()

        if self._on_debug_changed:
            self._on_debug_changed(enabled)

        if enabled:
            self.show_warning(t("debug.enabled_toast"))
        else:
            self.show_info(t("debug.disabled_toast"))

    def notify_profiles_changed(self):
        self.schedule_page.refresh_profile_options()
        self.apps_page.refresh_profile_options()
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
        """Bring the settings window to the front without flashing."""
        if page_key == "general":
            self.switchTo(self.general_page)
        if not self.isVisible():
            self.show()
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.general_page.refresh_status_async()
        self.stats_page.refresh_stats()

    def closeEvent(self, event):
        """Hide to tray instead of destroying — prevents black window flash on close."""
        if self._force_quit:
            event.accept()
        else:
            self.hide()
            event.ignore()
