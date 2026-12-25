"""
DisplayFlow — Async Workers & Hardware Dispatcher
Keeps all DDC/CI, WMI, hotkey reload, and network calls off the Qt UI thread.
"""

import threading
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal
import activity_log
import display


_active_workers = set()
_active_lock = threading.Lock()


class WorkerSignals(QObject):
    finished = Signal(object)
    error = Signal(str)
    done = Signal()


class Worker(QRunnable):
    """Run a callable on QThreadPool and emit result/error signals on the main thread."""

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = WorkerSignals()
        self.setAutoDelete(False)

    def run(self):
        try:
            result = self.fn(*self.args, **self.kwargs)
            try:
                self.signals.finished.emit(result)
            except RuntimeError:
                pass
        except Exception as exc:
            try:
                self.signals.error.emit(str(exc))
            except RuntimeError:
                pass
        finally:
            try:
                self.signals.done.emit()
            except RuntimeError:
                pass


def run_async(fn, on_result=None, on_error=None, *args, **kwargs):
    """Submit a task to the global QThreadPool without blocking the UI thread."""
    worker = Worker(fn, *args, **kwargs)
    with _active_lock:
        _active_workers.add(worker)

    def cleanup():
        with _active_lock:
            _active_workers.discard(worker)

    if on_result is not None:
        worker.signals.finished.connect(on_result)
    if on_error is not None:
        worker.signals.error.connect(on_error)
    worker.signals.done.connect(cleanup)

    QThreadPool.globalInstance().start(worker)
    return worker


class HardwareDispatcher(QObject):
    """Debounced, serialized latest-wins dispatcher for slider brightness/colour updates."""

    def __init__(self, debounce_ms=40, source="slider", parent=None):
        super().__init__(parent)
        self._debounce_ms = debounce_ms
        self._source = source
        self._pending_brightness = None
        self._pending_colour = None
        self._lock = threading.Lock()
        self._writing = False

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(self._debounce_ms)
        self._timer.timeout.connect(self._flush)

    def schedule_brightness(self, value):
        """Queue a brightness change (coalesces rapid slider drags)."""
        with self._lock:
            self._pending_brightness = int(value)
        if not self._timer.isActive():
            self._timer.start()

    def schedule_colour_temp(self, kelvin):
        """Queue a colour temperature change (coalesces rapid slider drags)."""
        with self._lock:
            self._pending_colour = int(kelvin)
        if not self._timer.isActive():
            self._timer.start()

    def _flush(self):
        with self._lock:
            if self._writing:
                self._timer.start()
                return
            if self._pending_brightness is None and self._pending_colour is None:
                return
            b_val = self._pending_brightness
            self._pending_brightness = None
            c_val = self._pending_colour
            self._pending_colour = None
            self._writing = True

        def execute():
            if b_val is not None:
                ok_b = display.set_brightness(b_val)
                activity_log.log_slider("brightness", b_val, ok=bool(ok_b), source=self._source)
            if c_val is not None:
                ok_c = display.set_colour_temperature(c_val)
                activity_log.log_slider("colour_temp", c_val, ok=bool(ok_c), source=self._source)

        def on_done(_=None):
            with self._lock:
                self._writing = False
                has_more = (self._pending_brightness is not None) or (self._pending_colour is not None)
            if has_more:
                self._timer.start(0)

        run_async(execute, on_result=on_done, on_error=on_done)
