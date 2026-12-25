"""
DisplayFlow — Rolling 24-hour Activity Logger
Records brightness and colour temperature changes (timestamp, trigger source,
matched rule, target values, and outcome) into a lightweight JSONL file when
enabled by the user in About settings.
"""

import datetime
import json
import threading
import time
from pathlib import Path

RETENTION_SECONDS = 24 * 3600
MAX_ENTRIES = 1000
LOG_FILENAME = "activity_log.jsonl"
SLIDER_DEBOUNCE_S = 0.8


class ActivityLogger:
    """Thread-safe rolling 24h JSONL logger with slider coalescing."""

    def __init__(self, config, log_dir=None):
        self.config = config
        base_dir = Path(log_dir) if log_dir is not None else Path(config._path).parent
        self._path = base_dir / LOG_FILENAME
        self._lock = threading.Lock()
        self._listeners = []
        self._write_count = 0
        self._slider_timers = {}
        self._slider_pending = {}
        self._edit_timer = None
        self._edit_pending = None

    def is_enabled(self):
        return bool(self.config.get("logging_enabled", False))

    def add_listener(self, cb):
        with self._lock:
            if cb not in self._listeners:
                self._listeners.append(cb)

    def remove_listener(self, cb):
        with self._lock:
            if cb in self._listeners:
                self._listeners.remove(cb)

    def log(
        self,
        source,
        rule="",
        brightness=None,
        colour_temp=None,
        status="success",
        detail="",
        profile=None,
    ):
        if not self.is_enabled():
            return
        now_ts = time.time()
        entry = {
            "ts": round(now_ts, 3),
            "time": datetime.datetime.fromtimestamp(now_ts).strftime("%Y-%m-%d %H:%M:%S"),
            "source": str(source or "unknown"),
            "rule": str(rule or ""),
            "profile": str(profile or ""),
            "brightness": int(brightness) if brightness is not None else None,
            "colour_temp": int(colour_temp) if colour_temp is not None else None,
            "status": str(status or "success"),
            "detail": str(detail or ""),
        }
        with self._lock:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with open(self._path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                self._write_count += 1
                if self._write_count >= 25:
                    self._prune_unlocked(now_ts)
                    self._write_count = 0
            except OSError:
                return
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(entry)
            except Exception:
                pass

    def log_slider_change(self, kind, value, ok=True, source="slider"):
        if not self.is_enabled():
            return
        with self._lock:
            existing = self._slider_timers.pop(kind, None)
            if existing is not None:
                existing.cancel()
            self._slider_pending[kind] = (int(value), bool(ok), str(source))
            timer = threading.Timer(SLIDER_DEBOUNCE_S, self._flush_slider, args=(kind,))
            timer.daemon = True
            self._slider_timers[kind] = timer
            timer.start()

    def _flush_slider(self, kind):
        with self._lock:
            pending = self._slider_pending.pop(kind, None)
            self._slider_timers.pop(kind, None)
        if pending is None:
            return
        val, ok, source = pending
        self.log(
            source=source,
            rule=f"slider:{kind}",
            brightness=val if kind == "brightness" else None,
            colour_temp=val if kind == "colour_temp" else None,
            status="success" if ok else "failed",
            detail="" if ok else "ddc_write_failed",
        )

    def log_profile_edit(
        self,
        profile_name,
        brightness=None,
        colour_temp=None,
        ok=True,
        detail="",
    ):
        if not self.is_enabled():
            return
        with self._lock:
            if self._edit_timer is not None:
                self._edit_timer.cancel()
            self._edit_pending = (
                str(profile_name or ""),
                int(brightness) if brightness is not None else None,
                int(colour_temp) if colour_temp is not None else None,
                bool(ok),
                str(detail or ""),
            )
            timer = threading.Timer(SLIDER_DEBOUNCE_S, self._flush_profile_edit)
            timer.daemon = True
            self._edit_timer = timer
            timer.start()

    def _flush_profile_edit(self):
        with self._lock:
            pending = self._edit_pending
            self._edit_pending = None
            self._edit_timer = None
        if pending is None:
            return
        profile_name, brightness, colour_temp, ok, detail = pending
        self.log(
            source="profile_edit",
            rule=f"profile:{profile_name}",
            profile=profile_name,
            brightness=brightness,
            colour_temp=colour_temp,
            status="success" if ok else "failed",
            detail=detail,
        )

    def _read_pruned_unlocked(self, now_ts, max_age_seconds=RETENTION_SECONDS):
        if not self._path.exists():
            return [], False
        cutoff = now_ts - max_age_seconds
        entries = []
        changed = False
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                for raw in f:
                    line = raw.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        changed = True
                        continue
                    if not isinstance(item, dict):
                        changed = True
                        continue
                    try:
                        ts = float(item.get("ts", 0))
                    except (TypeError, ValueError):
                        changed = True
                        continue
                    if ts >= cutoff:
                        entries.append(item)
                    else:
                        changed = True
        except OSError:
            return [], False
        if len(entries) > MAX_ENTRIES:
            entries = entries[-MAX_ENTRIES:]
            changed = True
        return entries, changed

    def _write_entries_unlocked(self, entries):
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self._path.with_suffix(".jsonl.tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                for item in entries:
                    f.write(json.dumps(item, ensure_ascii=False) + "\n")
            tmp_path.replace(self._path)
        except OSError:
            pass

    def _prune_unlocked(self, now_ts, max_age_seconds=RETENTION_SECONDS):
        entries, changed = self._read_pruned_unlocked(now_ts, max_age_seconds)
        if changed:
            self._write_entries_unlocked(entries)

    def get_entries(self, max_age_seconds=RETENTION_SECONDS):
        """Return pruned entries within the retention window, newest first."""
        with self._lock:
            entries, changed = self._read_pruned_unlocked(time.time(), max_age_seconds)
            if changed:
                self._write_entries_unlocked(entries)
            return list(reversed(entries))

    def clear(self):
        with self._lock:
            for timer in self._slider_timers.values():
                timer.cancel()
            self._slider_timers.clear()
            self._slider_pending.clear()
            if self._edit_timer is not None:
                self._edit_timer.cancel()
                self._edit_timer = None
            self._edit_pending = None
            try:
                if self._path.exists():
                    self._path.unlink()
            except OSError:
                try:
                    self._path.write_text("", encoding="utf-8")
                except OSError:
                    pass
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(None)
            except Exception:
                pass

    def stop(self):
        with self._lock:
            for timer in self._slider_timers.values():
                timer.cancel()
            self._slider_timers.clear()
            self._slider_pending.clear()
            if self._edit_timer is not None:
                self._edit_timer.cancel()
                self._edit_timer = None
            self._edit_pending = None


_global_logger = None


def set_logger(logger):
    global _global_logger
    _global_logger = logger


def get_logger():
    return _global_logger


def log_event(
    source,
    rule="",
    brightness=None,
    colour_temp=None,
    status="success",
    detail="",
    profile=None,
):
    if _global_logger is not None:
        _global_logger.log(
            source=source,
            rule=rule,
            brightness=brightness,
            colour_temp=colour_temp,
            status=status,
            detail=detail,
            profile=profile,
        )


def log_slider(kind, value, ok=True, source="slider"):
    if _global_logger is not None:
        _global_logger.log_slider_change(kind=kind, value=value, ok=ok, source=source)


def log_profile_edit(profile_name, brightness=None, colour_temp=None, ok=True, detail=""):
    if _global_logger is not None:
        _global_logger.log_profile_edit(
            profile_name=profile_name,
            brightness=brightness,
            colour_temp=colour_temp,
            ok=ok,
            detail=detail,
        )
