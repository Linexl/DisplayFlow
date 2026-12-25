"""
DisplayFlow — Profile Management
Switches between named profiles, applying display settings.
"""

import threading
import activity_log
import display


class ProfileManager:
    def __init__(self, config):
        self.config = config
        self._lock = threading.Lock()
        self.on_switch = None          # callback(profile_name) — set after construction
        self.on_lock_change = None     # callback(locked: bool) — set after construction
        self.on_unlock = None          # callback() — fired when transitioning locked -> unlocked
        self.on_dim_change = None      # callback(dimmed: bool) — set after construction
        self.on_ambient_change = None  # callback(ambient: bool) — set after construction
        self.on_apply_failed = None    # callback() — marks pending hardware sync retry

    def switch(self, profile_name, force=False, source=None, rule=None):
        """Switch to a named profile. Returns True on success.
        force=True for manual switches (hotkey/tray) — also auto-locks.
        force=False for scheduled/ambient switches — blocked by lock."""
        eff_source = source or ("manual" if force else "schedule")
        eff_rule = rule or f"profile:{profile_name}"
        with self._lock:
            # Check profile lock (force bypasses it — used by manual switches)
            if not force and self.config.get("profile_lock", False):
                prof = self.config.get_profile(profile_name)
                activity_log.log_event(
                    source=eff_source,
                    rule=eff_rule,
                    profile=profile_name,
                    brightness=prof.get("brightness") if prof else None,
                    colour_temp=prof.get("colour_temp") if prof else None,
                    status="skipped",
                    detail="locked",
                )
                return False

            # Manual switch auto-locks
            if force and not self.config.get("profile_lock", False):
                self.config.set("profile_lock", True)
                if self.on_lock_change:
                    try:
                        self.on_lock_change(True)
                    except Exception:
                        pass

            profile = self.config.get_profile(profile_name)
            if profile is None:
                return False

            brightness = profile.get("brightness", 70)
            colour_temp = profile.get("colour_temp", 6500)
            refresh_rate = profile.get("refresh_rate", 0)
            transition_ms = self.config.get("transition_ms", 0)

            # Un-dim if dimmed
            if display.is_dimmed():
                display.toggle_quick_dim()
                if self.on_dim_change:
                    try:
                        self.on_dim_change(False)
                    except Exception:
                        pass

            # Manual switch disables ambient mode so states stay consistent
            if force and self.config.get("ambient_mode", False):
                self.config.set("ambient_mode", False)
                if self.on_ambient_change:
                    try:
                        self.on_ambient_change(False)
                    except Exception:
                        pass

            # While Ambient mode is active, automatic/scheduled switches keep ambient colour temp
            apply_colour = bool(force) or (not bool(self.config.get("ambient_mode", False)))
            success = display.apply_profile(
                brightness, colour_temp, transition_ms, apply_colour=apply_colour
            )
            logged_colour = colour_temp if apply_colour else int(display.get_colour_temperature())
            detail = "debug" if display.is_debug_mode() else ("" if success else "ddc_write_failed")
            activity_log.log_event(
                source=eff_source,
                rule=eff_rule,
                profile=profile_name,
                brightness=brightness,
                colour_temp=logged_colour,
                status="success" if success else "failed",
                detail=detail,
            )

            # Apply refresh rate (0 = highest available refresh rate)
            target_rate = refresh_rate if refresh_rate > 0 else display.get_max_refresh_rate()
            if target_rate and target_rate > 0:
                current_rate = display.get_refresh_rate()
                if current_rate != target_rate:
                    display.set_refresh_rate(target_rate)

            if success:
                self.config.set_active_profile(profile_name)
                if self.on_switch:
                    try:
                        self.on_switch(profile_name)
                    except Exception:
                        pass
            else:
                if force:
                    self.config.set_active_profile(profile_name)
                    if self.on_switch:
                        try:
                            self.on_switch(profile_name)
                        except Exception:
                            pass
                if self.on_apply_failed:
                    try:
                        self.on_apply_failed()
                    except Exception:
                        pass

            return success

    def apply_active_edits(self, profile_name):
        """Apply edited parameters of the currently active profile without changing
        lock state or logging false 'locked/skipped' entries (coalesced in activity log)."""
        with self._lock:
            profile = self.config.get_profile(profile_name)
            if profile is None:
                return False

            brightness = profile.get("brightness", 70)
            colour_temp = profile.get("colour_temp", 6500)
            refresh_rate = profile.get("refresh_rate", 0)
            transition_ms = self.config.get("transition_ms", 0)

            if display.is_dimmed():
                display.toggle_quick_dim()
                if self.on_dim_change:
                    try:
                        self.on_dim_change(False)
                    except Exception:
                        pass

            apply_colour = not bool(self.config.get("ambient_mode", False))
            success = display.apply_profile(
                brightness, colour_temp, transition_ms, apply_colour=apply_colour
            )
            logged_colour = colour_temp if apply_colour else int(display.get_colour_temperature())
            detail = "debug" if display.is_debug_mode() else ("" if success else "ddc_write_failed")
            activity_log.log_profile_edit(
                profile_name,
                brightness=brightness,
                colour_temp=logged_colour,
                ok=success,
                detail=detail,
            )

            target_rate = refresh_rate if refresh_rate > 0 else display.get_max_refresh_rate()
            if target_rate and target_rate > 0:
                current_rate = display.get_refresh_rate()
                if current_rate != target_rate:
                    display.set_refresh_rate(target_rate)

            if not success and self.on_apply_failed:
                try:
                    self.on_apply_failed()
                except Exception:
                    pass
            return success

    def get_active(self):
        """Return the name of the currently active profile."""
        return self.config.get_active_profile()

    def get_profile_names(self):
        """Return list of profile names."""
        return list(self.config.get_all_profiles().keys())

    def apply_preview(self, brightness, colour_temp):
        """Apply display settings without saving — for previewing in the UI."""
        display.apply_profile(brightness, colour_temp, transition_ms=0)

    def is_locked(self):
        """Check if profile lock is active."""
        return self.config.get("profile_lock", False)

    def toggle_lock(self):
        """Toggle profile lock. Returns new lock state."""
        locked = not self.config.get("profile_lock", False)
        self.config.set("profile_lock", locked)
        if self.on_lock_change:
            try:
                self.on_lock_change(locked)
            except Exception:
                pass
        if not locked and self.on_unlock:
            try:
                self.on_unlock()
            except Exception:
                pass
        return locked
