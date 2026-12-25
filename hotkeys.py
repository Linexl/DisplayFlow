"""
DisplayFlow — Global Hotkeys
Registers configurable hotkeys for profile switching, quick dim, and lock.
"""

import keyboard


_DISPLAY_MAP = {
    "page up": "PGUP",
    "page down": "PGDN",
    "pgup": "PGUP",
    "pgdn": "PGDN",
    "control": "CTRL",
    "ctrl": "CTRL",
    "alt": "ALT",
    "shift": "SHIFT",
    "win": "WIN",
    "meta": "WIN",
    "super": "WIN",
    "escape": "ESC",
    "esc": "ESC",
    "return": "ENTER",
    "enter": "ENTER",
    "up": "UP",
    "down": "DOWN",
    "left": "LEFT",
    "right": "RIGHT",
    "space": "SPACE",
    "backspace": "BACKSPACE",
    "delete": "DEL",
    "insert": "INS",
    "home": "HOME",
    "end": "END",
}


def normalize_hotkey(combo):
    """Normalize a hotkey combo to lowercase '+'-separated tokens for keyboard library."""
    if not combo or not isinstance(combo, str):
        return ""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    return "+".join(parts)


def format_hotkey_display(combo):
    """Format a hotkey combo cleanly in UPPERCASE for UI display."""
    norm = normalize_hotkey(combo)
    if not norm:
        return ""
    formatted = []
    for part in norm.split("+"):
        formatted.append(_DISPLAY_MAP.get(part, part.upper()))
    return " + ".join(formatted)


class HotkeyManager:
    def __init__(self, profile_manager, config, on_dim_toggle=None):
        self.pm = profile_manager
        self.config = config
        self.on_dim_toggle = on_dim_toggle  # callback(is_dimmed)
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
            self.pm.switch(profile_name, force=True)
        return handler

    def _on_dim(self):
        import display
        is_dimmed = display.toggle_quick_dim()
        if self.on_dim_toggle:
            try:
                self.on_dim_toggle(is_dimmed)
            except Exception:
                pass

    def _on_lock(self):
        self.pm.toggle_lock()
