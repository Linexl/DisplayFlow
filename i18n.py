"""
DisplayFlow — Internationalization (i18n)
Simple JSON-based translation system with English fallback and locale detection.
"""

import ctypes
import json
import locale
import os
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


_LANGUAGE_ALIASES = {
    "zh": "zh_CN",
    "zh-cn": "zh_CN",
    "zh_cn": "zh_CN",
    "zh-hans": "zh_CN",
    "zh-sg": "zh_CN",
    "chinese": "zh_CN",
    "简体中文": "zh_CN",
    "en": "en",
    "en-us": "en",
    "en-gb": "en",
    "english": "en",
    "de": "de",
    "deutsch": "de",
    "german": "de",
    "fr": "fr",
    "francais": "fr",
    "français": "fr",
    "french": "fr",
    "es": "es",
    "espanol": "es",
    "español": "es",
    "spanish": "es",
    "ja": "ja",
    "japanese": "ja",
    "日本語": "ja",
}


def normalize_language_code(code):
    """Normalize a language code or alias; unrecognized values heal to 'auto'."""
    if code is None:
        return "auto"
    raw = str(code).strip()
    if not raw or raw.lower() == "auto":
        return "auto"

    available = {c for c, _ in get_available_languages()}
    if raw in available:
        return raw

    lower_map = {c.lower(): c for c in available}
    low = raw.lower()
    if low in lower_map:
        return lower_map[low]

    alias = _LANGUAGE_ALIASES.get(low)
    if alias and alias in available:
        return alias

    return "auto"


def detect_system_language():
    """Detect the best available language code from the OS locale."""
    available = {code for code, _ in get_available_languages()}
    matched = None

    primary_map = {
        0x04: "zh_CN",
        0x07: "de",
        0x0C: "fr",
        0x0A: "es",
        0x11: "ja",
    }

    # Windows UI language ID (user first, then system default)
    for fn_name in ("GetUserDefaultUILanguage", "GetSystemDefaultUILanguage"):
        if matched:
            break
        try:
            fn = getattr(ctypes.windll.kernel32, fn_name)
            lang_id = fn()
            matched = primary_map.get(lang_id & 0x3FF)
        except Exception:
            pass

    # Fallback to Python locale & environment variables
    if not matched:
        prefix_map = [
            ("zh", "zh_CN"),
            ("de", "de"),
            ("fr", "fr"),
            ("es", "es"),
            ("ja", "ja"),
        ]
        candidates = []
        try:
            loc = locale.getlocale()[0]
            if loc:
                candidates.append(loc)
        except Exception:
            pass
        for env_key in ("LC_ALL", "LANG"):
            val = os.environ.get(env_key)
            if val:
                candidates.append(val)
        for cand in candidates:
            low = cand.lower()
            for prefix, code in prefix_map:
                if low.startswith(prefix):
                    matched = code
                    break
            if matched:
                break

    if matched and matched in available:
        return matched
    return "en"


def load_language(code):
    """Load a language file by code (e.g., 'auto', 'en', 'zh_CN', 'de', 'ja')."""
    global _current_lang, _lang_code
    _ensure_fallback()
    norm = normalize_language_code(code)
    if norm == "auto":
        norm = detect_system_language()
    lang_file = _lang_dir / f"{norm}.json"
    if not lang_file.exists():
        lang_file = _lang_dir / "en.json"
        norm = "en"
    try:
        with open(lang_file, "r", encoding="utf-8") as f:
            _current_lang = json.load(f)
        _lang_code = norm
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
