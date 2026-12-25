"""
DisplayFlow — Hardware Control
DDC/CI brightness via screen_brightness_control + colour temperature via gamma ramp.
"""

import ctypes
import ctypes.wintypes
import math
import time
import threading


# ============================================================
# Debug / Dry-Run Mode (simulates hardware without side effects)
# ============================================================

_debug_mode = False
_debug_lock = threading.Lock()
_debug_log = []

_mock_monitor_name = "LQ25F165L (Simulated)"
_mock_brightness = 75
_mock_refresh_rate = 165
_mock_refresh_rates = [60, 100, 120, 144, 165]


def _log_debug(msg):
    """Append a debug entry (keeps latest 50 entries)."""
    entry = f"[DEBUG] {msg}"
    with _debug_lock:
        _debug_log.append(entry)
        if len(_debug_log) > 50:
            del _debug_log[:-50]


def set_debug_mode(enabled):
    """Enable or disable debug (dry-run) mode."""
    global _debug_mode
    enabled = bool(enabled)
    with _debug_lock:
        _debug_mode = enabled
    _log_debug(f"Debug mode {'enabled' if enabled else 'disabled'}")


def is_debug_mode():
    """Return True if debug (dry-run) mode is active."""
    with _debug_lock:
        return _debug_mode


def get_debug_log():
    """Return a copy of recent debug log entries."""
    with _debug_lock:
        return list(_debug_log)


# ============================================================
# Gamma Ramp (colour temperature)
# ============================================================

class GAMMA_RAMP(ctypes.Structure):
    _fields_ = [
        ("Red", ctypes.wintypes.WORD * 256),
        ("Green", ctypes.wintypes.WORD * 256),
        ("Blue", ctypes.wintypes.WORD * 256),
    ]


_gdi32 = ctypes.windll.gdi32
_user32 = ctypes.windll.user32
_user32_last_err = ctypes.WinDLL("user32", use_last_error=True)

# Track current state for gradual transitions
_current_kelvin = 6500
_kelvin_lock = threading.Lock()


def kelvin_to_rgb(kelvin):
    """Convert colour temperature in Kelvin to RGB multipliers (0.0 - 1.0).
    Uses Tanner Helland algorithm."""
    temp = kelvin / 100.0

    if temp <= 66:
        red = 255
    else:
        red = temp - 60
        red = 329.698727446 * (red ** -0.1332047592)
        red = max(0, min(255, red))

    if temp <= 66:
        green = 99.4708025861 * math.log(temp) - 161.1195681661
        green = max(0, min(255, green))
    else:
        green = temp - 60
        green = 288.1221695283 * (green ** -0.0755148492)
        green = max(0, min(255, green))

    if temp >= 66:
        blue = 255
    elif temp <= 19:
        blue = 0
    else:
        blue = 138.5177312231 * math.log(temp - 10) - 305.0447927307
        blue = max(0, min(255, blue))

    return (red / 255.0, green / 255.0, blue / 255.0)


def _build_gamma_ramp(red_mult, green_mult, blue_mult):
    """Build a gamma ramp with RGB channel multipliers (0.0 - 1.0)."""
    ramp = GAMMA_RAMP()
    for i in range(256):
        identity = i * 256
        ramp.Red[i] = min(65535, int(identity * red_mult))
        ramp.Green[i] = min(65535, int(identity * green_mult))
        ramp.Blue[i] = min(65535, int(identity * blue_mult))
    return ramp


def _set_gamma_ramp(ramp):
    """Apply a gamma ramp to the primary display."""
    hdc = _user32.GetDC(0)
    result = _gdi32.SetDeviceGammaRamp(hdc, ctypes.byref(ramp))
    _user32.ReleaseDC(0, hdc)
    return bool(result)


def set_colour_temperature(kelvin):
    """Set display colour temperature in Kelvin (1200 - 6500)."""
    global _current_kelvin
    kelvin = max(1200, min(6500, kelvin))
    if is_debug_mode():
        with _kelvin_lock:
            _current_kelvin = kelvin
        _log_debug(f"set_colour_temperature({kelvin}K)")
        return True
    r, g, b = kelvin_to_rgb(kelvin)
    ramp = _build_gamma_ramp(r, g, b)
    result = _set_gamma_ramp(ramp)
    if result:
        with _kelvin_lock:
            _current_kelvin = kelvin
        _store_expected_ramp(kelvin)
    return result


def get_colour_temperature():
    """Return the last-set colour temperature."""
    with _kelvin_lock:
        return _current_kelvin


def reset_colour_temperature():
    """Reset to neutral 6500K (identity ramp)."""
    return set_colour_temperature(6500)


# ============================================================
# Brightness via screen_brightness_control (laptop + DDC/CI)
# ============================================================

_QDC_ONLY_ACTIVE_PATHS = 0x00000002
_DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME = 2
_ERROR_INSUFFICIENT_BUFFER = 122


class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", ctypes.wintypes.DWORD), ("HighPart", ctypes.wintypes.LONG)]


class _DISPLAYCONFIG_PATH_SOURCE_INFO(ctypes.Structure):
    _fields_ = [
        ("adapterId", _LUID),
        ("id", ctypes.c_uint32),
        ("modeInfoIdx", ctypes.c_uint32),
        ("statusFlags", ctypes.c_uint32),
    ]


class _DISPLAYCONFIG_RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", ctypes.c_uint32), ("Denominator", ctypes.c_uint32)]


class _DISPLAYCONFIG_PATH_TARGET_INFO(ctypes.Structure):
    _fields_ = [
        ("adapterId", _LUID),
        ("id", ctypes.c_uint32),
        ("modeInfoIdx", ctypes.c_uint32),
        ("outputTechnology", ctypes.c_uint32),
        ("rotation", ctypes.c_uint32),
        ("scaling", ctypes.c_uint32),
        ("refreshRate", _DISPLAYCONFIG_RATIONAL),
        ("scanLineOrdering", ctypes.c_uint32),
        ("targetAvailable", ctypes.wintypes.BOOL),
        ("statusFlags", ctypes.c_uint32),
    ]


class _DISPLAYCONFIG_PATH_INFO(ctypes.Structure):
    _fields_ = [
        ("sourceInfo", _DISPLAYCONFIG_PATH_SOURCE_INFO),
        ("targetInfo", _DISPLAYCONFIG_PATH_TARGET_INFO),
        ("flags", ctypes.c_uint32),
    ]


class _DISPLAYCONFIG_MODE_INFO(ctypes.Structure):
    _fields_ = [
        ("infoType", ctypes.c_uint32),
        ("id", ctypes.c_uint32),
        ("adapterId", _LUID),
        ("padding", ctypes.c_byte * 48),
    ]


class _DISPLAYCONFIG_DEVICE_INFO_HEADER(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int32),
        ("size", ctypes.c_uint32),
        ("adapterId", _LUID),
        ("id", ctypes.c_uint32),
    ]


class _DISPLAYCONFIG_TARGET_DEVICE_NAME(ctypes.Structure):
    _fields_ = [
        ("header", _DISPLAYCONFIG_DEVICE_INFO_HEADER),
        ("flags", ctypes.c_uint32),
        ("outputTechnology", ctypes.c_uint32),
        ("edidManufactureId", ctypes.c_uint16),
        ("edidProductCodeId", ctypes.c_uint16),
        ("connectorInstance", ctypes.c_uint32),
        ("monitorFriendlyDeviceName", ctypes.c_wchar * 64),
        ("monitorDevicePath", ctypes.c_wchar * 128),
    ]


def _sanitize_monitor_name(name):
    """Strip buggy 'None ' prefix emitted by screen_brightness_control for unknown vendor IDs."""
    text = str(name or "").strip()
    if text.lower().startswith("none "):
        text = text[5:].strip()
    elif text.lower() == "none":
        text = ""
    return text or "Display"


def _get_windows_display_names():
    """Read real friendly monitor names from Windows DisplayConfig (same source as Display Settings)."""
    try:
        user32 = _user32_last_err
        for _ in range(2):
            num_paths = ctypes.c_uint32()
            num_modes = ctypes.c_uint32()
            res = user32.GetDisplayConfigBufferSizes(
                _QDC_ONLY_ACTIVE_PATHS,
                ctypes.byref(num_paths),
                ctypes.byref(num_modes),
            )
            if res != 0 or num_paths.value == 0:
                return []
            paths = (_DISPLAYCONFIG_PATH_INFO * num_paths.value)()
            modes = (_DISPLAYCONFIG_MODE_INFO * num_modes.value)()
            res = user32.QueryDisplayConfig(
                _QDC_ONLY_ACTIVE_PATHS,
                ctypes.byref(num_paths),
                paths,
                ctypes.byref(num_modes),
                modes,
                None,
            )
            if res == _ERROR_INSUFFICIENT_BUFFER:
                continue
            if res != 0:
                return []

            seen = set()
            names = []
            for i in range(num_paths.value):
                t = paths[i].targetInfo
                key = (t.adapterId.LowPart, t.adapterId.HighPart, t.id)
                if key in seen:
                    continue
                seen.add(key)
                info = _DISPLAYCONFIG_TARGET_DEVICE_NAME()
                info.header.type = _DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME
                info.header.size = ctypes.sizeof(info)
                info.header.adapterId = t.adapterId
                info.header.id = t.id
                if user32.DisplayConfigGetDeviceInfo(ctypes.byref(info)) == 0:
                    friendly = info.monitorFriendlyDeviceName.strip()
                    if friendly:
                        names.append(friendly)
            return names
    except Exception:
        return []
    return []


_cached_displays = None
_cached_display_names = None
_cached_brightness = None
_monitor_lock = threading.Lock()


def _get_displays():
    """Find and cache all available displays (laptop + external)."""
    global _cached_displays
    with _monitor_lock:
        if _cached_displays is not None:
            return _cached_displays
        try:
            import screen_brightness_control as sbc
            _cached_displays = sbc.list_monitors()
        except Exception:
            _cached_displays = []
        return _cached_displays


def _get_friendly_display_names():
    """Return cached user-facing monitor names via Windows DisplayConfig (fallback: sanitized sbc names)."""
    global _cached_display_names
    with _monitor_lock:
        if _cached_display_names is not None:
            return _cached_display_names
    names = _get_windows_display_names()
    if not names:
        displays = _get_displays()
        names = [_sanitize_monitor_name(d) for d in displays]
    with _monitor_lock:
        _cached_display_names = names
        return _cached_display_names


def get_display_names():
    """Return list of all detected display names."""
    if is_debug_mode():
        return [_mock_monitor_name]
    return list(_get_friendly_display_names())


def get_primary_display_name():
    """Return the name of the primary display."""
    names = get_display_names()
    return names[0] if names else "Display"


def get_monitor_info():
    """Return dict {'name': str, 'names': list[str], 'brightness': int | None},
    or None if no controllable display is found."""
    if is_debug_mode():
        with _debug_lock:
            return {
                "name": _mock_monitor_name,
                "names": [_mock_monitor_name],
                "brightness": _mock_brightness,
            }
    displays = _get_displays()
    if not displays:
        return None
    friendly = _get_friendly_display_names()
    if not friendly:
        friendly = [_sanitize_monitor_name(d) for d in displays]
    try:
        b = get_brightness()
    except Exception:
        b = None
    return {"name": friendly[0], "names": list(friendly), "brightness": b}


def get_cached_monitor_info():
    """Return cached {'name': str, 'names': list[str], 'brightness': int | None} without hitting WMI/DDC/CI."""
    if is_debug_mode():
        with _debug_lock:
            return {
                "name": _mock_monitor_name,
                "names": [_mock_monitor_name],
                "brightness": _mock_brightness,
            }
    with _monitor_lock:
        if not _cached_displays:
            return None
        names = (
            list(_cached_display_names)
            if _cached_display_names
            else [_sanitize_monitor_name(d) for d in _cached_displays]
        )
        return {
            "name": names[0],
            "names": names,
            "brightness": _cached_brightness,
        }


def refresh_monitors():
    """Clear cached display list (unless in debug mode) and return fresh info."""
    global _cached_displays, _cached_display_names, _cached_brightness
    if not is_debug_mode():
        with _monitor_lock:
            _cached_displays = None
            _cached_display_names = None
            _cached_brightness = None
    return get_monitor_info()


def get_brightness():
    """Read current primary display brightness (0-100). Returns None on failure.
    Works on both laptop screens (WMI) and external monitors (DDC/CI)."""
    global _cached_brightness
    if is_debug_mode():
        with _debug_lock:
            return _mock_brightness
    try:
        import screen_brightness_control as sbc
        displays = _get_displays()
        if not displays:
            return None
        result = sbc.get_brightness(display=displays[0])
        if isinstance(result, list):
            val = result[0] if result else None
        else:
            val = result
        if val is not None:
            with _monitor_lock:
                _cached_brightness = val
        return val
    except Exception:
        return None


def set_brightness(value):
    """Set brightness (0-100) across all detected displays.
    Works on both laptop screens (WMI) and external monitors (DDC/CI)."""
    global _mock_brightness, _cached_brightness
    value = max(0, min(100, int(value)))
    if is_debug_mode():
        with _debug_lock:
            _mock_brightness = value
        _log_debug(f"set_brightness({value}%)")
        return True
    try:
        import screen_brightness_control as sbc
        displays = _get_displays()
        if not displays:
            return False
        any_ok = False
        for d in displays:
            try:
                sbc.set_brightness(value, display=d)
                any_ok = True
            except Exception:
                pass
        if any_ok:
            with _monitor_lock:
                _cached_brightness = value
        return any_ok
    except Exception:
        return False


# ============================================================
# Combined profile application
# ============================================================

def apply_profile(brightness, colour_temp, transition_ms=0, apply_colour=True):
    """Apply brightness and optionally colour temperature together.
    If transition_ms > 0, gradually interpolate over that duration."""
    if is_debug_mode():
        b_ok = set_brightness(brightness)
        c_ok = set_colour_temperature(colour_temp) if apply_colour else True
        _log_debug(
            f"apply_profile(brightness={brightness}%, colour_temp={colour_temp}K, "
            f"transition_ms={transition_ms}, apply_colour={apply_colour})"
        )
        return b_ok and c_ok

    if transition_ms <= 0:
        b_ok = set_brightness(brightness)
        if apply_colour:
            time.sleep(0.05)  # small gap for I2C bus
            c_ok = set_colour_temperature(colour_temp)
        else:
            c_ok = True
        return b_ok and c_ok

    # Gradual transition (skip duplicate consecutive brightness writes on I2C bus)
    steps = max(5, transition_ms // 100)
    interval = transition_ms / 1000.0 / steps

    start_brightness = get_brightness() or brightness
    start_kelvin = get_colour_temperature()
    prev_b = None
    last_b_ok = True
    last_c_ok = True

    for i in range(1, steps + 1):
        t = i / steps
        b = int(start_brightness + (brightness - start_brightness) * t)
        if b != prev_b:
            last_b_ok = bool(set_brightness(b))
            prev_b = b
        if apply_colour:
            k = int(start_kelvin + (colour_temp - start_kelvin) * t)
            last_c_ok = bool(set_colour_temperature(k))
        time.sleep(interval)

    return last_b_ok and last_c_ok


def check_ddc_available():
    """Check if brightness control is available. Returns (available, message)."""
    from i18n import t
    if is_debug_mode():
        with _debug_lock:
            b = _mock_brightness
        return True, t("debug.ddc_simulated", brightness=b)
    displays = _get_displays()
    if not displays:
        return False, t("first_run.ddc_fail")
    brightness = get_brightness()
    if brightness is not None:
        return True, t("first_run.ddc_ok", brightness=brightness)
    return False, t("first_run.ddc_error")


# ============================================================
# Refresh Rate via Windows Display Settings API
# ============================================================

class DEVMODE(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", ctypes.c_wchar * 32),
        ("dmSpecVersion", ctypes.wintypes.WORD),
        ("dmDriverVersion", ctypes.wintypes.WORD),
        ("dmSize", ctypes.wintypes.WORD),
        ("dmDriverExtra", ctypes.wintypes.WORD),
        ("dmFields", ctypes.wintypes.DWORD),
        ("dmPositionX", ctypes.c_long),
        ("dmPositionY", ctypes.c_long),
        ("dmDisplayOrientation", ctypes.wintypes.DWORD),
        ("dmDisplayFixedOutput", ctypes.wintypes.DWORD),
        ("dmColor", ctypes.c_short),
        ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short),
        ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short),
        ("dmFormName", ctypes.c_wchar * 32),
        ("dmLogPixels", ctypes.wintypes.WORD),
        ("dmBitsPerPel", ctypes.wintypes.DWORD),
        ("dmPelsWidth", ctypes.wintypes.DWORD),
        ("dmPelsHeight", ctypes.wintypes.DWORD),
        ("dmDisplayFlags", ctypes.wintypes.DWORD),
        ("dmDisplayFrequency", ctypes.wintypes.DWORD),
    ]


DM_DISPLAYFREQUENCY = 0x400000
CDS_UPDATEREGISTRY = 0x01
DISP_CHANGE_SUCCESSFUL = 0
ENUM_CURRENT_SETTINGS = -1


def get_refresh_rate():
    """Get current display refresh rate in Hz."""
    if is_debug_mode():
        with _debug_lock:
            return _mock_refresh_rate
    dm = DEVMODE()
    dm.dmSize = ctypes.sizeof(DEVMODE)
    if _user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
        return dm.dmDisplayFrequency
    return None


def get_available_refresh_rates():
    """Get list of supported refresh rates at current resolution."""
    if is_debug_mode():
        return list(_mock_refresh_rates)
    dm_current = DEVMODE()
    dm_current.dmSize = ctypes.sizeof(DEVMODE)
    _user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(dm_current))

    rates = set()
    dm = DEVMODE()
    dm.dmSize = ctypes.sizeof(DEVMODE)
    i = 0
    while _user32.EnumDisplaySettingsW(None, i, ctypes.byref(dm)):
        if (dm.dmPelsWidth == dm_current.dmPelsWidth and
                dm.dmPelsHeight == dm_current.dmPelsHeight and
                dm.dmBitsPerPel == dm_current.dmBitsPerPel):
            rates.add(dm.dmDisplayFrequency)
        i += 1

    return sorted(rates)


def get_max_refresh_rate():
    """Return the highest available refresh rate in Hz, or None if unavailable."""
    rates = get_available_refresh_rates()
    return max(rates) if rates else None


def set_refresh_rate(hz):
    """Set display refresh rate. Returns True on success."""
    global _mock_refresh_rate
    if is_debug_mode():
        with _debug_lock:
            _mock_refresh_rate = hz
        _log_debug(f"set_refresh_rate({hz}Hz)")
        return True
    dm = DEVMODE()
    dm.dmSize = ctypes.sizeof(DEVMODE)
    if not _user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
        return False
    dm.dmDisplayFrequency = hz
    dm.dmFields = DM_DISPLAYFREQUENCY
    result = _user32.ChangeDisplaySettingsW(ctypes.byref(dm), CDS_UPDATEREGISTRY)
    return result == DISP_CHANGE_SUCCESSFUL


# ============================================================
# Gamma Ramp Watchdog (monitor wake recovery)
# ============================================================

_expected_ramp = None
_expected_ramp_lock = threading.Lock()


def _store_expected_ramp(kelvin):
    """Store what the gamma ramp should be so the watchdog can detect resets."""
    global _expected_ramp
    r, g, b = kelvin_to_rgb(kelvin)
    with _expected_ramp_lock:
        _expected_ramp = (r, g, b)


def check_gamma_ramp_intact():
    """Check if the current gamma ramp matches what we set.
    Returns True if intact, False if it was reset (e.g., after monitor wake)."""
    if is_debug_mode():
        return True
    with _expected_ramp_lock:
        if _expected_ramp is None:
            return True
        r, g, b = _expected_ramp

    # Read current ramp
    hdc = _user32.GetDC(0)
    ramp = GAMMA_RAMP()
    result = _gdi32.GetDeviceGammaRamp(hdc, ctypes.byref(ramp))
    _user32.ReleaseDC(0, hdc)
    if not result:
        return True  # can't read, assume fine

    # Check a few sample points against expected values
    for i in [64, 128, 192]:
        identity = i * 256
        expected_r = min(65535, int(identity * r))
        expected_g = min(65535, int(identity * g))
        expected_b = min(65535, int(identity * b))
        # Allow some tolerance (gamma ramp values can be slightly off)
        if (abs(ramp.Red[i] - expected_r) > 512 or
                abs(ramp.Green[i] - expected_g) > 512 or
                abs(ramp.Blue[i] - expected_b) > 512):
            return False

    return True


# ============================================================
# Quick Dim
# ============================================================

_pre_dim_brightness = None
_is_dimmed = False
_dim_lock = threading.Lock()
QUICK_DIM_LEVEL = 10


def toggle_quick_dim():
    """Toggle between current brightness and dim level. Returns new dimmed state."""
    global _pre_dim_brightness, _is_dimmed
    with _dim_lock:
        if _is_dimmed:
            # Restore
            if _pre_dim_brightness is not None:
                set_brightness(_pre_dim_brightness)
            _is_dimmed = False
            return False
        else:
            # Dim
            _pre_dim_brightness = get_brightness() or 70
            set_brightness(QUICK_DIM_LEVEL)
            _is_dimmed = True
            return True


def is_dimmed():
    with _dim_lock:
        return _is_dimmed
