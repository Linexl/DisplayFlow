"""
DisplayFlow — Time-Based Scheduler
Switches profiles based on fixed times or sunrise/sunset.
"""

import threading
import datetime
import schedule
import activity_log
import display

try:
    from astral import LocationInfo
    from astral.sun import sun
    HAS_ASTRAL = True
except ImportError:
    HAS_ASTRAL = False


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

    def set_ambient_pause_check(self, fn):
        """Register a callable returning True while ambient colour shift should pause (e.g., game active)."""
        self._is_ambient_paused = fn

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

    def get_ambient_temp_now(self, now=None):
        """Calculate the target ambient colour temperature (3500K-6500K) for `now`."""
        if not HAS_ASTRAL:
            return None

        self._update_sun_times(force=True)
        if self._sunrise_time is None or self._sunset_time is None:
            return None

        now = now or datetime.datetime.now()
        sunrise = self._sunrise_time
        sunset = self._sunset_time
        noon = sunrise + (sunset - sunrise) / 2
        evening_end = sunset + datetime.timedelta(hours=2)

        if now < sunrise:
            target_k = 3500
        elif now < noon:
            progress = (now - sunrise).total_seconds() / (noon - sunrise).total_seconds()
            target_k = int(5000 + progress * 1500)
        elif now < sunset:
            progress = (now - noon).total_seconds() / (sunset - noon).total_seconds()
            target_k = int(6500 - progress * 1500)
        elif now < evening_end:
            progress = (now - sunset).total_seconds() / (evening_end - sunset).total_seconds()
            target_k = int(5000 - progress * 1500)
        else:
            target_k = 3500

        return max(3500, min(6500, target_k))

    def apply_ambient_now(self):
        """Immediately apply ambient colour temperature if active and not paused/locked."""
        self._apply_ambient_mode(force=True)

    def _apply_ambient_mode(self, force=False):
        """Gradually shift colour temperature based on time of day relative to sun position."""
        if not self.config.get("ambient_mode", False):
            return
        if self.config.get("profile_lock", False):
            return
        if self._is_ambient_paused and self._is_ambient_paused():
            return

        target_k = self.get_ambient_temp_now()
        if target_k is None:
            return

        # Apply immediately when forced, or when the difference is noticeable (>100K)
        current_k = display.get_colour_temperature()
        if force or abs(current_k - target_k) > 100:
            ok = display.set_colour_temperature(target_k)
            if force or abs(current_k - target_k) >= 50 or not ok:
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
