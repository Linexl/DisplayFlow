"""
DisplayPal — Internationalization (i18n)
Simple JSON-based translation system with English fallback and locale detection.
"""

import ctypes
import json
import locale
import sys
from pathlib import Path

_current_lang = {}
_fallback_lang = {}
_lang_code = "en"


def _resolve_lang_dir():
    """Resolve the lang directory for both source runs and PyInstaller bundles."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "lang"
        if candidate.exists():
            return candidate
    return Path(__file__).parent / "lang"


_lang_dir = _resolve_lang_dir()


def _lookup(data, parts):
    """Traverse a nested dict by dot-separated key parts."""
    value = data
    for part in parts:
        if isinstance(value, dict):
            value = value.get(part, None)
        else:
            return None
        if value is None:
            return None
    return value if isinstance(value, str) else None


def _ensure_fallback():
    """Load English fallback translations once if not already loaded."""
    global _fallback_lang
    if _fallback_lang:
        return
    en_file = _lang_dir / "en.json"
    if en_file.exists():
        try:
            with open(en_file, "r", encoding="utf-8") as fh:
                _fallback_lang = json.load(fh)
        except Exception:
            _fallback_lang = {}


def get_available_languages():
    """Return list of (code, display_name) for all available languages."""
    languages = []
    if _lang_dir.exists():
        for f in sorted(_lang_dir.glob("*.json")):
            try:
                with open(f, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                meta = data.get("_meta", {})
                code = meta.get("code", f.stem)
                name = meta.get("language", f.stem)
                languages.append((code, name))
            except Exception:
                pass
    return languages


def detect_system_language():
    """Detect the best available language code from the OS locale."""
    available = {code for code, _ in get_available_languages()}
    matched = None

    # Windows UI language ID
    try:
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        primary_id = lang_id & 0x3FF
        primary_map = {
            0x04: "zh_CN",
            0x07: "de",
            0x0C: "fr",
            0x0A: "es",
            0x11: "ja",
        }
        matched = primary_map.get(primary_id)
    except Exception:
        pass

    # Fallback to Python locale
    if not matched:
        try:
            loc = locale.getlocale()[0] or ""
            loc_lower = loc.lower()
            prefix_map = [
                ("zh", "zh_CN"),
                ("de", "de"),
                ("fr", "fr"),
                ("es", "es"),
                ("ja", "ja"),
            ]
            for prefix, code in prefix_map:
                if loc_lower.startswith(prefix):
                    matched = code
                    break
        except Exception:
            pass

    if matched and matched in available:
        return matched
    return "en"


def load_language(code):
    """Load a language file by code (e.g., 'en', 'zh_CN', 'de', 'ja')."""
    global _current_lang, _lang_code
    _ensure_fallback()
    lang_file = _lang_dir / f"{code}.json"
    if not lang_file.exists():
        lang_file = _lang_dir / "en.json"
        code = "en"
    try:
        with open(lang_file, "r", encoding="utf-8") as f:
            _current_lang = json.load(f)
        _lang_code = code
    except Exception:
        _current_lang = {}
        _lang_code = "en"


def t(key, **kwargs):
    """Get a translated string by dot-notation key (e.g., 'tray.quit').
    Falls back to English, then to the key itself. Supports {placeholder} formatting."""
    _ensure_fallback()
    parts = key.split(".")
    value = _lookup(_current_lang, parts)
    if value is None:
        value = _lookup(_fallback_lang, parts)
    if value is None:
        return key
    if kwargs:
        try:
            value = value.format(**kwargs)
        except (KeyError, IndexError):
            pass
    return value


def t_profile(name):
    """Return the localized display name for built-in profiles, or name unchanged."""
    _ensure_fallback()
    parts = ("profile_names", name)
    value = _lookup(_current_lang, parts)
    if value is None:
        value = _lookup(_fallback_lang, parts)
    return value if value is not None else name


def get_current_language():
    """Return the current language code."""
    return _lang_code


# Load English by default
load_language("en")
