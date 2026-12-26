"""
DisplayFlow — Time-Based Scheduler
Switches profiles based on fixed times or sunrise/sunset.
"""

import datetime
import math
import threading
import schedule
import activity_log
import display

try:
    from astral import LocationInfo
    from astral.sun import sun
    HAS_ASTRAL = True
except ImportError:
    HAS_ASTRAL = False


AMBIENT_CT_MIN = 1200
AMBIENT_CT_MAX = 6500
AMBIENT_CT_STEP = 50
AMBIENT_PRESET_ORDER = ("standard", "solar", "gentle", "sleep", "custom")
DEFAULT_AMBIENT_CUSTOM_POINTS = [6500] * 24

AMBIENT_CURVE_PRESETS = {
    "standard": [
        3500, 3500, 3500, 3500, 3500, 3600,
        4200, 5200, 6000, 6500, 6500, 6500,
        6500, 6500, 6500, 6500, 6500, 6000,
        5200, 4500, 4000, 3700, 3500, 3500,
    ],
    "gentle": [
        4500, 4500, 4500, 4500, 4500, 4600,
        5000, 5600, 6100, 6500, 6500, 6500,
        6500, 6500, 6500, 6500, 6500, 6200,
        5700, 5200, 4800, 4600, 4500, 4500,
    ],
    "sleep": [
        2700, 2700, 2700, 2700, 2700, 2900,
        3600, 4800, 5800, 6500, 6500, 6500,
        6500, 6500, 6500, 6500, 6300, 5600,
        4700, 3800, 3200, 2900, 2700, 2700,
    ],
}


def snap_kelvin(kelvin):
    """Clamp Kelvin to [AMBIENT_CT_MIN, AMBIENT_CT_MAX] and snap to 50K increments."""
    try:
        val = float(kelvin)
    except (TypeError, ValueError):
        val = 6500.0
    val = max(float(AMBIENT_CT_MIN), min(float(AMBIENT_CT_MAX), val))
    return max(
        AMBIENT_CT_MIN,
        min(AMBIENT_CT_MAX, int(round(val / AMBIENT_CT_STEP) * AMBIENT_CT_STEP)),
    )


def normalize_curve_points(points, fallback=None):
    """Return a clean list of 24 hourly 50K-snapped Kelvin values."""
    base = list(fallback) if fallback is not None else list(DEFAULT_AMBIENT_CUSTOM_POINTS)
    if not isinstance(points, (list, tuple)) or len(points) != 24:
        return [snap_kelvin(v) for v in base[:24]]
    return [snap_kelvin(v) for v in points]


def build_solar_curve_points(sunrise_hour=6.5, sunset_hour=18.5, low_k=3500, high_k=6500):
    """Generate 24 smooth hourly 50K points anchored to sunrise & sunset with no step jump."""
    sr = max(2.0, min(11.0, float(sunrise_hour)))
    ss = max(13.0, min(22.0, float(sunset_hour)))
    noon = (sr + ss) / 2.0
    dawn_start = max(0.0, sr - 1.0)
    day_start = min(noon, sr + 2.5)
    dusk_start = max(noon, ss - 1.5)
    night_start = min(24.0, ss + 2.0)

    pts = []
    for h in range(24):
        if h <= dawn_start or h >= night_start:
            val = low_k
        elif h < day_start:
            span = max(0.25, day_start - dawn_start)
            u = (h - dawn_start) / span
            val = low_k + (high_k - low_k) * (0.5 - 0.5 * math.cos(math.pi * u))
        elif h <= dusk_start:
            val = high_k
        else:
            span = max(0.25, night_start - dusk_start)
            u = (h - dusk_start) / span
            val = high_k - (high_k - low_k) * (0.5 - 0.5 * math.cos(math.pi * u))
        pts.append(snap_kelvin(val))
    return pts


def evaluate_ambient_curve(points, hour_float):
    """Evaluate a smooth periodic Fritsch-Carlson monotone cubic Hermite (PCHIP) curve
    through 24 hourly nodes (wrapping hour 24 cleanly back to hour 0)."""
    pts = normalize_curve_points(points)
    n = 24
    secants = [float(pts[(i + 1) % n] - pts[i]) for i in range(n)]
    tangents = [0.0] * n
    for i in range(n):
        d_prev = secants[(i - 1) % n]
        d_next = secants[i]
        if d_prev * d_next <= 0.0:
            tangents[i] = 0.0
        else:
            tangents[i] = 2.0 * d_prev * d_next / (d_prev + d_next)

    h = float(hour_float) % 24.0
    i = int(math.floor(h)) % n
    j = (i + 1) % n
    u = h - math.floor(h)
    u2 = u * u
    u3 = u2 * u

    h00 = 2.0 * u3 - 3.0 * u2 + 1.0
    h10 = u3 - 2.0 * u2 + u
    h01 = -2.0 * u3 + 3.0 * u2
    h11 = u3 - u2

    val = h00 * pts[i] + h10 * tangents[i] + h01 * pts[j] + h11 * tangents[j]
    return max(AMBIENT_CT_MIN, min(AMBIENT_CT_MAX, int(round(val))))


class ScheduleManager:
    def __init__(self, profile_manager, config):
        self.pm = profile_manager
        self.config = config
        self._stop_event = threading.Event()
        self._thread = None
        self._last_sun_check_date = None
        self._sunrise_time = None
        self._sunset_time = None
        self._sun_switched_today = {"sunrise": False, "sunset": False}
        self._is_ambient_paused = None
        self.on_ambient_temp_applied = None  # callback(kelvin)

    def set_ambient_pause_check(self, fn):
        """Register a callable returning True while ambient colour shift should pause (e.g., game active)."""
        self._is_ambient_paused = fn

    def is_ambient_paused(self):
        """Return True while ambient colour shifting is paused (e.g., game/custom app active)."""
        return bool(self._is_ambient_paused and self._is_ambient_paused())

    def start(self):
        """Load schedule rules and start the polling thread."""
        self._load_rules()
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self):
        """Stop the scheduler thread."""
        self._stop_event.set()
        schedule.clear()

    def reload(self):
        """Reload rules from config."""
        schedule.clear()
        self._last_sun_check_date = None
        self._sun_switched_today = {"sunrise": False, "sunset": False}
        self._load_rules()

    def _on_scheduled_switch(self, profile, time_str=""):
        """Execute a fixed-time schedule switch unless paused by an active game/custom rule."""
        rule_str = f"schedule:{time_str}->{profile}" if time_str else f"schedule:{profile}"
        if self._is_ambient_paused and self._is_ambient_paused():
            activity_log.log_event(
                source="schedule",
                rule=rule_str,
                profile=profile,
                status="skipped",
                detail="game_paused",
            )
            return
        self.pm.switch(profile, source="schedule", rule=rule_str)

    def _load_rules(self):
        """Register fixed schedule rules from config."""
        if not self.config.get("schedule_enabled", False):
            return
        rules = self.config.get_schedule_rules()
        for rule in rules:
            time_str = rule.get("time", "")
            profile = rule.get("profile", "")
            if time_str and profile:
                try:
                    schedule.every().day.at(time_str).do(self._on_scheduled_switch, profile, time_str)
                except Exception:
                    pass

    def _update_sun_times(self, force=False):
        """Calculate today's sunrise and sunset times."""
        if not HAS_ASTRAL:
            return

        sun_config = self.config.get("sun_schedule", {})
        if not force and not sun_config.get("enabled", False) and not self.config.get("ambient_mode", False):
            return

        today = datetime.date.today()
        if self._last_sun_check_date == today:
            return

        lat = sun_config.get("latitude", 39.90)
        lon = sun_config.get("longitude", 116.40)

        try:
            loc = LocationInfo(latitude=lat, longitude=lon)
            s = sun(loc.observer, date=today)
            self._sunrise_time = s["sunrise"].astimezone().replace(tzinfo=None)
            self._sunset_time = s["sunset"].astimezone().replace(tzinfo=None)
            self._last_sun_check_date = today
            self._sun_switched_today = {"sunrise": False, "sunset": False}
        except Exception:
            pass

    def _check_sun_schedule(self):
        """Check if we should switch based on sunrise/sunset."""
        sun_config = self.config.get("sun_schedule", {})
        if not sun_config.get("enabled", False):
            return

        self._update_sun_times()
        if self._sunrise_time is None or self._sunset_time is None:
            return

        now = datetime.datetime.now()
        is_paused = bool(self._is_ambient_paused and self._is_ambient_paused())

        # Check sunrise
        if (not self._sun_switched_today["sunrise"]
                and self._sunrise_time <= now
                and now < self._sunrise_time + datetime.timedelta(minutes=2)):
            profile = sun_config.get("sunrise_profile", "Work")
            sr_str = self._sunrise_time.strftime("%H:%M")
            rule_str = f"sun:sunrise@{sr_str}->{profile}"
            self._sun_switched_today["sunrise"] = True
            if is_paused:
                prof = self.config.get_profile(profile)
                activity_log.log_event(
                    source="sun",
                    rule=rule_str,
                    profile=profile,
                    brightness=prof.get("brightness") if prof else None,
                    colour_temp=prof.get("colour_temp") if prof else None,
                    status="skipped",
                    detail="game_paused",
                )
            else:
                self.pm.switch(profile, source="sun", rule=rule_str)

        # Check sunset
        if (not self._sun_switched_today["sunset"]
                and self._sunset_time <= now
                and now < self._sunset_time + datetime.timedelta(minutes=2)):
            profile = sun_config.get("sunset_profile", "Code")
            ss_str = self._sunset_time.strftime("%H:%M")
            rule_str = f"sun:sunset@{ss_str}->{profile}"
            self._sun_switched_today["sunset"] = True
            if is_paused:
                prof = self.config.get_profile(profile)
                activity_log.log_event(
                    source="sun",
                    rule=rule_str,
                    profile=profile,
                    brightness=prof.get("brightness") if prof else None,
                    colour_temp=prof.get("colour_temp") if prof else None,
                    status="skipped",
                    detail="game_paused",
                )
            else:
                self.pm.switch(profile, source="sun", rule=rule_str)

    def get_sun_times(self):
        """Return today's sunrise/sunset as strings. For display in UI."""
        self._update_sun_times()
        if self._sunrise_time and self._sunset_time:
            return (self._sunrise_time.strftime("%H:%M"),
                    self._sunset_time.strftime("%H:%M"))
        return None, None

    def get_scheduled_rule_now(self, now=None):
        """Compute (profile_name, rule_str) that should be active right now according to
        enabled fixed-time and sunrise/sunset rules (no historical replay)."""
        now = now or datetime.datetime.now()
        events = []

        if self.config.get("schedule_enabled", False):
            for rule in self.config.get_schedule_rules():
                time_str = str(rule.get("time", "")).strip()
                profile = rule.get("profile", "")
                if not time_str or not profile or self.config.get_profile(profile) is None:
                    continue
                try:
                    parts = time_str.split(":")
                    hour = int(parts[0])
                    minute = int(parts[1])
                    second = int(parts[2]) if len(parts) > 2 else 0
                    trig = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
                    events.append((trig, profile, f"schedule:{time_str}->{profile}"))
                except (ValueError, IndexError):
                    continue

        sun_config = self.config.get("sun_schedule", {}) or {}
        if sun_config.get("enabled", False):
            self._update_sun_times()
            if self._sunrise_time is not None:
                p = sun_config.get("sunrise_profile", "Work")
                if p and self.config.get_profile(p) is not None:
                    sr_str = self._sunrise_time.strftime("%H:%M")
                    events.append((self._sunrise_time, p, f"sun:sunrise@{sr_str}->{p}"))
            if self._sunset_time is not None:
                p = sun_config.get("sunset_profile", "Code")
                if p and self.config.get_profile(p) is not None:
                    ss_str = self._sunset_time.strftime("%H:%M")
                    events.append((self._sunset_time, p, f"sun:sunset@{ss_str}->{p}"))

        if not events:
            return None, None

        events.sort(key=lambda item: item[0])
        chosen_profile, chosen_rule = None, None
        for trig, profile, rule_str in events:
            if trig <= now:
                chosen_profile, chosen_rule = profile, rule_str
        if chosen_profile is None:
            # Before the first trigger of today -> wrap to the last trigger of the day
            chosen_profile, chosen_rule = events[-1][1], events[-1][2]
        return chosen_profile, chosen_rule

    def get_scheduled_profile_now(self, now=None):
        """Compute which profile should be active right now according to enabled
        fixed-time and sunrise/sunset rules (no historical replay)."""
        profile, _rule = self.get_scheduled_rule_now(now=now)
        return profile

    def get_sun_hours(self):
        """Return (sunrise_hour_float, sunset_hour_float) for today, falling back to (6.5, 18.5)."""
        self._update_sun_times(force=True)
        if self._sunrise_time is not None and self._sunset_time is not None:
            sr = self._sunrise_time.hour + self._sunrise_time.minute / 60.0
            ss = self._sunset_time.hour + self._sunset_time.minute / 60.0
            return sr, ss
        return 6.5, 18.5

    def get_curve_points_for_preset(self, preset, custom_points=None):
        """Return the 24 hourly 50K colour temp nodes for the given preset name."""
        key = str(preset or "standard").strip().lower()
        if key == "solar":
            sr, ss = self.get_sun_hours()
            return build_solar_curve_points(sr, ss)
        if key == "custom":
            if custom_points is None:
                cfg = self.config.get("ambient_curve", {}) or {}
                custom_points = cfg.get("custom_points")
            return normalize_curve_points(custom_points, DEFAULT_AMBIENT_CUSTOM_POINTS)
        return list(AMBIENT_CURVE_PRESETS.get(key, AMBIENT_CURVE_PRESETS["standard"]))

    def get_ambient_temp_now(self, now=None):
        """Calculate the target ambient colour temperature from the configured 24h curve."""
        curve_cfg = self.config.get("ambient_curve", {}) or {}
        preset = curve_cfg.get("preset", "standard")
        custom_points = curve_cfg.get("custom_points")
        points = self.get_curve_points_for_preset(preset, custom_points=custom_points)
        now = now or datetime.datetime.now()
        hour_float = now.hour + now.minute / 60.0 + now.second / 3600.0
        return evaluate_ambient_curve(points, hour_float)

    def apply_ambient_now(self, transition_ms=None):
        """Immediately apply ambient colour temperature if active and not paused/locked."""
        self._apply_ambient_mode(force=True, transition_ms=transition_ms)

    def _apply_ambient_mode(self, force=False, transition_ms=None):
        """Gradually shift colour temperature based on the configured 24h curve.
        Works independently of profile lock; paused only while an app-aware rule is active."""
        if not self.config.get("ambient_mode", False):
            return
        if self.is_ambient_paused():
            return

        target_k = self.get_ambient_temp_now()
        if target_k is None:
            return

        # Apply immediately when forced, or when the difference reaches a 50K curve step
        current_k = display.get_colour_temperature()
        if force or abs(current_k - target_k) >= 50:
            cfg_ms = int(self.config.get("transition_ms", 400))
            if transition_ms is not None:
                t_ms = int(transition_ms)
            elif force:
                t_ms = cfg_ms
            else:
                t_ms = max(400, cfg_ms)
            ok = display.transition_colour_temperature(target_k, transition_ms=t_ms)
            if ok is None:
                # Cancelled by a newer manual action or switch
                return
            detail = (
                "debug"
                if display.is_debug_mode()
                else ("" if ok else "gamma_failed")
            )
            activity_log.log_event(
                source="ambient",
                rule="ambient",
                colour_temp=target_k,
                status="success" if ok else "failed",
                detail=detail,
            )
            if ok and self.on_ambient_temp_applied:
                try:
                    self.on_ambient_temp_applied(target_k)
                except Exception:
                    pass

    def get_ambient_temp(self):
        """Return what colour temp ambient mode would set right now."""
        # Used by UI to display current ambient target
        return display.get_colour_temperature() if self.config.get("ambient_mode", False) else None

    def _run_loop(self):
        """Poll loop — runs pending jobs, sun checks, and ambient mode every 60 seconds."""
        while not self._stop_event.is_set():
            if self.config.get("schedule_enabled", False):
                schedule.run_pending()
            self._check_sun_schedule()
            self._apply_ambient_mode()
            self._stop_event.wait(60)
