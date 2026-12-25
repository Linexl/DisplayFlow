"""
DisplayPal — Main Entry Point
PySide6 + PySide6-Fluent-Widgets application orchestrating tray, flyout,
settings window, hotkeys, scheduler, app detection, watchdog, and debug mode.
"""

import argparse
import atexit
import sys
import threading
from pathlib import Path

# Ensure project directory is on path (for PyInstaller and direct running)
sys.path.insert(0, str(Path(__file__).parent))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

import autostart
import display
import i18n
from appdetect import AppDetector
from config import Config
from hotkeys import HotkeyManager
from profiles import ProfileManager
from scheduler import ScheduleManager
from stats import StatsTracker
from tray import TrayApp
from ui.dialogs import FirstRunDialog, UpdateDialog
from ui.settings_window import SettingsWindow, apply_global_theme
from ui.tray_flyout import TrayFlyout
from ui.workers import HardwareDispatcher, run_async
from updater import check_for_update


def _run_watchdog(pm, stop_event):
    """Watchdog thread: re-applies profile if gamma ramp is reset (e.g., monitor wake)."""
    while not stop_event.is_set():
        stop_event.wait(10)
        if stop_event.is_set():
            break
        if display.is_debug_mode():
            continue
        if not display.check_gamma_ramp_intact():
            active = pm.get_active()
            profile = pm.config.get_profile(active)
            if profile:
                display.set_colour_temperature(profile.get("colour_temp", 6500))
                display.set_brightness(profile.get("brightness", 70))


def _parse_args(argv):
    parser = argparse.ArgumentParser(description="DisplayPal")
    parser.add_argument(
        "--debug",
        "--dry-run",
        dest="debug",
        action="store_true",
        help="Run in debug mode (UI preview only, do not modify real monitors).",
    )
    args, qt_args = parser.parse_known_args(argv[1:])
    return args, [argv[0]] + qt_args


def main():
    args, qt_argv = _parse_args(sys.argv)

    # 1. Load config & language
    config = Config()
    i18n.load_language(config.get("language", "en"))

    # 2. Enable debug mode BEFORE any hardware calls if requested by CLI or config
    debug_enabled = bool(args.debug or config.get("debug_mode", False))
    display.set_debug_mode(debug_enabled)

    # 3. Create Qt application (never auto-quit when settings window hides)
    app = QApplication(qt_argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("DisplayPal")

    # Apply saved Fluent theme (auto / light / dark)
    apply_global_theme(config.get("theme", "auto"))

    # 4. Core managers
    pm = ProfileManager(config)
    stats = StatsTracker(config)
    stats.start()

    hk = HotkeyManager(pm, config)
    sm = ScheduleManager(pm, config)
    appdet = AppDetector(config, pm)
    watchdog_stop = threading.Event()
    dispatcher = HardwareDispatcher(debounce_ms=40)

    # 5. Twinkle Tray style flyout & system tray
    flyout = TrayFlyout(pm, config, dispatcher=dispatcher)

    settings_holder = {"win": None}

    def show_settings():
        win = settings_holder["win"]
        if win is not None:
            win.show_window()

    def quit_app():
        # Hide UI immediately so closing never flashes a window
        flyout.hide()
        tray.stop()
        win = settings_holder["win"]
        if win is not None:
            win._force_quit = True
            win.hide()
            win.close()

        watchdog_stop.set()
        appdet.stop()
        stats.stop()
        hk.stop()
        sm.stop()
        display.reset_colour_temperature()
        app.quit()

    tray = TrayApp(pm, config, flyout=flyout, on_settings=show_settings, on_quit=quit_app)
    flyout.settingsRequested.connect(show_settings)

    def build_settings_window(pos=None, page_key=None, lang_toast=None):
        old_win = settings_holder["win"]
        new_win = SettingsWindow(
            config, pm, hk=hk, sm=sm, stats=stats, app_detector=appdet
        )
        new_win._on_profiles_changed = tray.refresh_profiles
        new_win._on_debug_changed = lambda _enabled: tray.refresh_debug_state()
        new_win._on_language_changed = on_language_changed
        settings_holder["win"] = new_win

        if old_win is not None:
            if pos is not None:
                new_win.move(pos)
            if page_key == "general":
                new_win.switchTo(new_win.general_page)
            new_win.show()
            new_win.raise_()
            new_win.activateWindow()
            if lang_toast:
                new_win.show_info(lang_toast)
            # Hide and defer destruction of old window (zero flash)
            old_win._force_quit = True
            old_win.hide()
            old_win.deleteLater()
        return new_win

    def on_language_changed(lang_name):
        tray.refresh_language()
        old_win = settings_holder["win"]
        pos = old_win.pos() if old_win is not None else None
        toast = i18n.t("general.language_applied", name=lang_name)
        build_settings_window(pos=pos, page_key="general", lang_toast=toast)

    # Create initial settings window (kept hidden until requested)
    build_settings_window()

    # 6. Wire thread-safe callbacks from background engines
    def on_switch(profile_name):
        tray.update_tooltip(profile_name)
        stats.on_profile_switch(profile_name)

    pm.on_switch = on_switch
    pm.on_lock_change = lambda locked: tray.lock_changed_signal.emit(locked)

    def on_update_found(version, url):
        if version and url:
            tray.notify_signal.emit(
                i18n.t("update.tray_title"),
                i18n.t("update.tray_message", version=version),
            )
            win = settings_holder["win"]
            if win is not None:
                dlg = UpdateDialog(version, url, win if win.isVisible() else None)
                dlg.exec()

    tray.update_available_signal.connect(on_update_found)

    # 7. Start tray & background services
    tray.start()
    hk.start()
    sm.start()
    appdet.start()

    watchdog = threading.Thread(target=_run_watchdog, args=(pm, watchdog_stop), daemon=True)
    watchdog.start()

    run_async(lambda: autostart.sync_autostart(config))

    # 8. Apply last-used profile asynchronously (starts unlocked)
    config.set("profile_lock", False)
    active = config.get_active_profile()
    run_async(lambda: pm.switch(active, force=True))

    # Safety net: reset gamma on exit (no-op in debug mode)
    atexit.register(display.reset_colour_temperature)

    # 9. First-run check dialog (delayed slightly so tray is visible first)
    if not config.get("first_run_complete", False):
        def show_first_run():
            dlg = FirstRunDialog(config, settings_holder["win"])
            dlg.exec()

        QTimer.singleShot(500, show_first_run)

    # 10. Check for updates via thread-safe signal
    check_for_update(
        lambda version, url: tray.update_available_signal.emit(version, url)
        if (version and url)
        else None
    )

    # 11. Run Qt event loop
    exit_code = app.exec()

    # Final cleanup
    watchdog_stop.set()
    appdet.stop()
    stats.stop()
    hk.stop()
    sm.stop()
    display.reset_colour_temperature()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
