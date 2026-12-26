"""
DisplayFlow — Global Hotkeys
Registers configurable hotkeys for profile switching, quick dim, lock, and ambient mode.
"""

import keyboard


_DISPLAY_MAP = {
    "page up": "PgUp",
    "page down": "PgDn",
    "pgup": "PgUp",
    "pgdn": "PgDn",
    "control": "Ctrl",
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "win": "Win",
    "meta": "Win",
    "super": "Win",
    "escape": "Esc",
    "esc": "Esc",
    "return": "Enter",
    "enter": "Enter",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "space": "Space",
    "backspace": "Backspace",
    "delete": "Del",
    "insert": "Ins",
    "home": "Home",
    "end": "End",
    "tab": "Tab",
}


def normalize_hotkey(combo):
    """Normalize a hotkey combo to lowercase '+'-separated tokens for keyboard library."""
    if not combo or not isinstance(combo, str):
        return ""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    return "+".join(parts)


def format_hotkey_display(combo):
    """Format a hotkey combo cleanly in Title Case for UI display."""
    norm = normalize_hotkey(combo)
    if not norm:
        return ""
    formatted = []
    for part in norm.split("+"):
        formatted.append(_DISPLAY_MAP.get(part, part.capitalize()))
    return " + ".join(formatted)


class HotkeyManager:
    def __init__(self, profile_manager, config, on_dim_toggle=None, on_ambient_toggle=None):
        self.pm = profile_manager
        self.config = config
        self.on_dim_toggle = on_dim_toggle  # callback(is_dimmed)
        self.on_ambient_toggle = on_ambient_toggle  # callback(is_ambient)
        self._registered = []

    def start(self):
        """Register all enabled hotkeys from config."""
        if not self.config.get("hotkeys_enabled", True):
            return

        # Profile hotkeys
        profiles = self.config.get_all_profiles()
        for name, profile in profiles.items():
            hotkey = normalize_hotkey(profile.get("hotkey", ""))
            if hotkey:
                try:
                    cb = self._make_switch_handler(name)
                    keyboard.add_hotkey(hotkey, cb, suppress=False)
                    self._registered.append(hotkey)
                except Exception:
                    pass

        # Action hotkeys
        hk_cfg = self.config.get("hotkeys", {}) or {}
        action_map = [
            ("quick_dim", self._on_dim),
            ("lock", self._on_lock),
            ("ambient", self._on_ambient),
        ]
        for action_key, handler in action_map:
            combo = normalize_hotkey(hk_cfg.get(action_key, ""))
            if not combo:
                continue
            try:
                keyboard.add_hotkey(combo, handler, suppress=False)
                self._registered.append(combo)
            except Exception:
                pass

    def stop(self):
        """Unregister all hotkeys."""
        for hotkey in self._registered:
            try:
                keyboard.remove_hotkey(hotkey)
            except Exception:
                pass
        self._registered.clear()

    def reload(self):
        """Re-register hotkeys after config change."""
        self.stop()
        self.start()

    def _make_switch_handler(self, profile_name):
        def handler():
            # Manual hotkey always forces (bypasses lock)
            self.pm.switch(profile_name, force=True, source="hotkey", rule=f"profile:{profile_name}")
        return handler

    def _on_dim(self):
        import activity_log
        import display
        t_ms = int(self.config.get("transition_ms", 400))
        target_b = int(display.get_quick_dim_target())
        is_dimmed = display.toggle_quick_dim(transition_ms=t_ms)
        cached = display.get_cached_monitor_info() or {}
        res_b = display.QUICK_DIM_LEVEL if is_dimmed else (cached.get("brightness") if cached.get("brightness") is not None else target_b)
        activity_log.log_event(
            source="hotkey",
            rule="dim:on" if is_dimmed else "dim:off",
            brightness=res_b,
            status="success",
            detail="debug" if display.is_debug_mode() else "",
        )
        if self.on_dim_toggle:
            try:
                self.on_dim_toggle(is_dimmed)
            except Exception:
                pass

    def _on_lock(self):
        self.pm.toggle_lock()

    def _on_ambient(self):
        enable = not bool(self.config.get("ambient_mode", False))
        self.config.set("ambient_mode", enable)
        if enable:
            if self.config.get("profile_lock", False):
                self.config.set("profile_lock", False)
                if self.pm.on_lock_change:
                    try:
                        self.pm.on_lock_change(False)
                    except Exception:
                        pass
            import display
            if display.is_dimmed():
                t_ms = int(self.config.get("transition_ms", 400))
                display.toggle_quick_dim(transition_ms=t_ms)
                if self.on_dim_toggle:
                    try:
                        self.on_dim_toggle(False)
                    except Exception:
                        pass
        if self.on_ambient_toggle:
            try:
                self.on_ambient_toggle(enable)
            except Exception:
                pass
