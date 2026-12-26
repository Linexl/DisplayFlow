"""
DisplayFlow — Configuration
Thread-safe JSON config with defaults and deep-merge on load.
"""

import json
import threading
import copy
from pathlib import Path


DEFAULTS = {
    "version": 6,
    "active_profile": "Work",
    "transition_ms": 400,
    "auto_start": True,
    "schedule_enabled": False,
    "first_run_complete": False,
    "hotkeys_enabled": True,
    "hotkeys": {
        "quick_dim": "ctrl+alt+shift+d",
        "lock": "ctrl+alt+shift+l",
        "ambient": "ctrl+alt+shift+a",
    },
    "quick_dim_hotkey": "ctrl+alt+shift+d",
    "profile_lock": False,
    "ambient_mode": False,
    "ambient_curve": {
        "preset": "standard",
        "custom_points": [6500] * 24,
    },
    "notifications_enabled": True,
    "profiles": {
        "Work": {"brightness": 80, "colour_temp": 6500, "hotkey": "ctrl+alt+shift+1", "refresh_rate": 0},
        "Code": {"brightness": 50, "colour_temp": 5000, "hotkey": "ctrl+alt+shift+2", "refresh_rate": 0},
        "Game": {"brightness": 75, "colour_temp": 6500, "hotkey": "ctrl+alt+shift+3", "refresh_rate": 0},
        "Cinema": {"brightness": 30, "colour_temp": 3500, "hotkey": "ctrl+alt+shift+4", "refresh_rate": 0},
    },
    "schedule_rules": [
        {"time": "08:00", "profile": "Work"},
        {"time": "18:00", "profile": "Code"},
    ],
    "sun_schedule": {
        "enabled": False,
        "latitude": 39.90,
        "longitude": 116.40,
        "sunrise_profile": "Work",
        "sunset_profile": "Code",
    },
    "language": "auto",
    "theme": "auto",
    "mica_enabled": True,
    "app_aware_enabled": True,
    "game_detect_enabled": True,
    "game_detect_profile": "Game",
    "productivity_detect_enabled": False,
    "productivity_detect_profile": "Work",
    "app_rules": [],
    "logging_enabled": False,
}


DEFAULT_PROFILE_FIELDS = {
    "brightness": 70,
    "colour_temp": 6500,
    "hotkey": "",
    "refresh_rate": 0,
}


def _get_config_dir():
    """Get the config directory — uses AppData on Windows for proper permissions.
    Migrates from legacy DisplayPal / DisplayManager folders if present."""
    import os
    import shutil
    appdata = os.environ.get("APPDATA")
    if appdata:
        config_dir = Path(appdata) / "DisplayFlow"
        if not config_dir.exists():
            for legacy_name in ("DisplayPal", "DisplayManager"):
                legacy_dir = Path(appdata) / legacy_name
                if legacy_dir.exists():
                    try:
                        shutil.copytree(legacy_dir, config_dir)
                        break
                    except Exception:
                        pass
            config_dir.mkdir(parents=True, exist_ok=True)
        return config_dir
    # Fallback: next to the script/exe
    return Path(__file__).parent


class Config:
    def __init__(self, config_dir=None):
        if config_dir is None:
            config_dir = _get_config_dir()
        self._path = Path(config_dir) / "config.json"
        self._lock = threading.Lock()
        self._data = {}
        self.load()

    def load(self):
        """Load config from disk, deep-merging with defaults (preserving deleted profiles) and migrating."""
        import i18n
        with self._lock:
            defaults = copy.deepcopy(DEFAULTS)
            if self._path.exists():
                try:
                    with open(self._path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    self._data = self._deep_merge(defaults, loaded)
                    # Preserve user profile deletions instead of re-injecting DEFAULTS["profiles"]
                    loaded_profiles = loaded.get("profiles")
                    if isinstance(loaded_profiles, dict) and loaded_profiles:
                        normalized_profiles = {}
                        for pname, pdata in loaded_profiles.items():
                            if isinstance(pdata, dict):
                                merged_prof = dict(DEFAULT_PROFILE_FIELDS)
                                merged_prof.update(pdata)
                                normalized_profiles[pname] = merged_prof
                        if normalized_profiles:
                            self._data["profiles"] = normalized_profiles
                    # One-time migration from v1 configs
                    loaded_ver = loaded.get("version", 1)
                    if loaded_ver < 2:
                        if loaded.get("language") == "en":
                            self._data["language"] = "auto"
                        if "hotkeys" not in loaded and loaded.get("quick_dim_hotkey"):
                            self._data["hotkeys"]["quick_dim"] = loaded["quick_dim_hotkey"]
                    if loaded_ver < 3:
                        profiles = self._data.get("profiles", {})
                        for name, old_default in (("Work", 60), ("Code", 60), ("Game", 100)):
                            prof = profiles.get(name)
                            if isinstance(prof, dict) and prof.get("refresh_rate") == old_default:
                                prof["refresh_rate"] = 0
                    if loaded_ver < 4:
                        sun_cfg = self._data.get("sun_schedule")
                        if isinstance(sun_cfg, dict) and sun_cfg.get("latitude", 0) == 0 and sun_cfg.get("longitude", 0) == 0:
                            sun_cfg["latitude"] = 39.90
                            sun_cfg["longitude"] = 116.40
                    if loaded_ver < 5:
                        profiles = self._data.get("profiles", {})
                        profile_hk_map = (
                            ("Work", "ctrl+alt+1", "ctrl+alt+shift+1"),
                            ("Code", "ctrl+alt+2", "ctrl+alt+shift+2"),
                            ("Game", "ctrl+alt+3", "ctrl+alt+shift+3"),
                            ("Cinema", "ctrl+alt+4", "ctrl+alt+shift+4"),
                        )
                        for name, old_hk, new_hk in profile_hk_map:
                            prof = profiles.get(name)
                            if isinstance(prof, dict) and str(prof.get("hotkey", "")).strip().lower() == old_hk:
                                prof["hotkey"] = new_hk
                        hk_cfg = self._data.get("hotkeys", {})
                        if isinstance(hk_cfg, dict):
                            action_hk_map = (
                                ("quick_dim", "ctrl+alt+d", "ctrl+alt+shift+d"),
                                ("lock", "ctrl+alt+l", "ctrl+alt+shift+l"),
                                ("ambient", "ctrl+alt+a", "ctrl+alt+shift+a"),
                            )
                            for k, old_hk, new_hk in action_hk_map:
                                if str(hk_cfg.get(k, "")).strip().lower() == old_hk:
                                    hk_cfg[k] = new_hk
                        if str(self._data.get("quick_dim_hotkey", "")).strip().lower() == "ctrl+alt+d":
                            self._data["quick_dim_hotkey"] = "ctrl+alt+shift+d"
                        self._data["version"] = 5
                    if loaded_ver < 6:
                        if loaded.get("transition_ms", 0) == 0:
                            self._data["transition_ms"] = 400
                        self._data["version"] = 6
                    profiles_map = self._data.get("profiles", {})
                    if profiles_map and self._data.get("active_profile") not in profiles_map:
                        self._data["active_profile"] = next(iter(profiles_map))
                except (json.JSONDecodeError, OSError):
                    self._data = defaults
            else:
                self._data = defaults
            # Normalize ambient_curve structure and 24 hourly 50K points on every load
            raw_curve = self._data.get("ambient_curve")
            if not isinstance(raw_curve, dict):
                raw_curve = {}
            preset = str(raw_curve.get("preset", "standard") or "standard").strip().lower()
            if preset not in ("standard", "solar", "gentle", "sleep", "custom"):
                preset = "standard"
            raw_pts = raw_curve.get("custom_points")
            if isinstance(raw_pts, list) and len(raw_pts) == 24:
                custom_pts = []
                for v in raw_pts:
                    try:
                        k = float(v)
                    except (TypeError, ValueError):
                        k = 6500.0
                    k = max(1200.0, min(6500.0, k))
                    custom_pts.append(max(1200, min(6500, int(round(k / 50.0) * 50))))
            else:
                custom_pts = [6500] * 24
            self._data["ambient_curve"] = {
                "preset": preset,
                "custom_points": custom_pts,
            }
            self._data["language"] = i18n.normalize_language_code(self._data.get("language", "auto"))
            self._save_unlocked()

    def save(self):
        """Save config to disk."""
        with self._lock:
            self._save_unlocked()

    def _save_unlocked(self):
        """Save without acquiring lock (caller must hold lock)."""
        with open(self._path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, indent=2, ensure_ascii=False)

    def get(self, key, default=None):
        """Get a top-level config value."""
        with self._lock:
            return copy.deepcopy(self._data.get(key, default))

    def set(self, key, value):
        """Set a top-level config value and save."""
        with self._lock:
            self._data[key] = value
            self._save_unlocked()

    def get_profile(self, name):
        """Get a profile dict by name. Returns None if not found."""
        with self._lock:
            profiles = self._data.get("profiles", {})
            profile = profiles.get(name)
            return copy.deepcopy(profile) if profile else None

    def set_profile(self, name, profile_data):
        """Update a profile and save."""
        with self._lock:
            if "profiles" not in self._data:
                self._data["profiles"] = {}
            self._data["profiles"][name] = profile_data
            self._save_unlocked()

    def get_all_profiles(self):
        """Return dict of all profiles."""
        with self._lock:
            return copy.deepcopy(self._data.get("profiles", {}))

    def reorder_profiles(self, ordered_names):
        """Reorder saved profiles to match ordered_names (preserving any unlisted keys at the end)."""
        with self._lock:
            current = self._data.get("profiles", {})
            reordered = {}
            for name in ordered_names:
                if name in current and name not in reordered:
                    reordered[name] = current[name]
            for name, data in current.items():
                if name not in reordered:
                    reordered[name] = data
            self._data["profiles"] = reordered
            self._save_unlocked()
            return list(reordered.keys())

    def get_active_profile(self):
        """Return the name of the active profile."""
        return self.get("active_profile", "Work")

    def set_active_profile(self, name):
        """Set the active profile name."""
        self.set("active_profile", name)

    def get_schedule_rules(self):
        """Return list of schedule rules."""
        return self.get("schedule_rules", [])

    def set_schedule_rules(self, rules):
        """Set schedule rules and save."""
        self.set("schedule_rules", rules)

    @staticmethod
    def _deep_merge(base, override):
        """Deep-merge override into base. Override values win."""
        result = base.copy()
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = Config._deep_merge(result[key], value)
            else:
                result[key] = value
        return result
