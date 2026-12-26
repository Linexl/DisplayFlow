"""
DisplayFlow — Automated README Screenshot Generator
Renders crisp 6x fixed-path screenshots into docs/screenshots/:
  - flyout_zh.png        (Chinese TrayFlyout)
  - apps_zh.png          (Chinese SettingsWindow — App-Aware page)
  - ambient_curve_zh.png (Chinese AmbientColourCurve dialog)
  - flyout_en.png        (English TrayFlyout)
  - apps_en.png          (English SettingsWindow — App-Aware page)
  - ambient_curve_en.png (English AmbientColourCurve dialog)

Runs safely in debug mode (simulated monitor, isolated temp config).
Can be executed locally on Windows 11 or automatically in GitHub Actions.
"""

import os
import sys
import tempfile
from pathlib import Path

# Deterministic HiDPI rendering unaffected by CI virtual desktop resolution
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
os.environ.setdefault("QT_SCALE_FACTOR", "1.5")

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

OUT_DIR = ROOT_DIR / "docs" / "screenshots"


def _flush(app, ms=150):
    from PySide6.QtCore import QEventLoop, QTimer

    app.processEvents()
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    app.processEvents()


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as td:
        os.environ["APPDATA"] = td

        from PySide6.QtCore import Qt, QTimer, qInstallMessageHandler, QtMsgType
        from PySide6.QtGui import QFont, QFontDatabase
        from PySide6.QtWidgets import QApplication

        import config as cfg_mod
        import display
        import i18n
        from profiles import ProfileManager
        from scheduler import ScheduleManager
        from ui.ambient_curve_dialog import AmbientCurveDialog
        from ui.settings_window import SettingsWindow, apply_global_theme
        from ui.tray_flyout import TrayFlyout

        qt_warnings = []

        def _msg_handler(mode, _ctx, msg):
            if mode in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
                qt_warnings.append(str(msg))

        qInstallMessageHandler(_msg_handler)

        # Simulated hardware state (no real monitor writes)
        display.set_debug_mode(True)
        display._mock_monitor_name = "LQ25F165L"
        display._mock_brightness = 75
        display.set_colour_temperature(5500)

        app = QApplication.instance() or QApplication(sys.argv)
        app.setApplicationName("DisplayFlow")

        # Qt offscreen plugin doesn't auto-discover system fonts on Windows; load them explicitly
        fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for fname in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf", "segoeuib.ttf", "seguisb.ttf"):
            fpath = fonts_dir / fname
            if fpath.exists():
                QFontDatabase.addApplicationFont(str(fpath))

        apply_global_theme("light")

        for lang_code, suffix in (("zh_CN", "zh"), ("en", "en")):
            f = QFont()
            f.setPointSize(9)
            if lang_code == "zh_CN":
                f.setFamilies(["Microsoft YaHei UI", "Segoe UI"])
            else:
                f.setFamilies(["Segoe UI", "Microsoft YaHei UI"])
            app.setFont(f)
            i18n.load_language(lang_code)
            cfg = cfg_mod.Config(config_dir=td)
            cfg.set("language", lang_code)
            cfg.set("theme", "light")
            cfg.set("mica_enabled", False)  # crisp solid Fluent light surface without DWM Mica
            cfg.set("active_profile", "Work")
            cfg.set("ambient_mode", False)
            cfg.set("ambient_curve", {"preset": "standard", "custom_points": [6500] * 24})
            cfg.set("profile_lock", False)
            cfg.set("hotkeys_enabled", True)
            cfg.set("app_aware_enabled", True)
            cfg.set("game_detect_enabled", True)
            cfg.set("game_detect_profile", "Game")
            cfg.set("productivity_detect_enabled", True)
            cfg.set("productivity_detect_profile", "Work")
            cfg.set("app_rules", [
                {"exe": "photoshop.exe", "profile": "Work"},
                {"exe": "vlc.exe", "profile": "Cinema"},
            ])

            pm = ProfileManager(cfg)
            sm = ScheduleManager(pm, cfg)

            # 1. TrayFlyout screenshot (hide debug banner for clean README visual)
            flyout = TrayFlyout(pm, cfg)
            flyout.setAttribute(Qt.WA_ShowWithoutActivating, True)
            flyout.refresh_state()
            flyout._debug_banner.setVisible(False)
            flyout.apply_monitor_snapshot({
                "name": "LQ25F165L",
                "names": ["LQ25F165L"],
                "brightness": 75,
            })
            h = flyout._target_height()
            flyout.setGeometry(40, 40, flyout.width(), h)
            flyout.show()
            _flush(app, 180)
            flyout_pm = flyout.grab()
            flyout_path = OUT_DIR / f"flyout_{suffix}.png"
            assert flyout_pm.save(str(flyout_path), "PNG"), f"Failed to save {flyout_path}"
            print(f"SAVED: {flyout_path.relative_to(ROOT_DIR)} ({flyout_pm.width()}x{flyout_pm.height()})")
            flyout.hide()
            flyout.deleteLater()
            _flush(app, 60)

            # 2. SettingsWindow — App-Aware page screenshot
            from ui.fluent_components import DebugBanner

            win = SettingsWindow(cfg, pm)
            win.setAttribute(Qt.WA_ShowWithoutActivating, True)
            win.setStyleSheet("SettingsWindow { background-color: #F3F3F3; }")
            win.resize(920, 820)
            win.switchTo(win.apps_page)
            win.show()
            # Ensure mica override stays clean, hide debug banner, and pin scroll to top
            win.apply_mica(False)
            win.setStyleSheet("SettingsWindow { background-color: #F3F3F3; }")
            for banner in win.findChildren(DebugBanner):
                banner.setVisible(False)
            _flush(app, 260)
            win.apps_page.verticalScrollBar().setValue(0)
            _flush(app, 80)
            apps_pm = win.grab()
            apps_path = OUT_DIR / f"apps_{suffix}.png"
            assert apps_pm.save(str(apps_path), "PNG"), f"Failed to save {apps_path}"
            print(f"SAVED: {apps_path.relative_to(ROOT_DIR)} ({apps_pm.width()}x{apps_pm.height()})")

            # 3. AmbientCurveDialog standalone card screenshot
            dlg = AmbientCurveDialog(cfg, sm=sm, parent=win)
            dlg.setAttribute(Qt.WA_ShowWithoutActivating, True)
            dlg.show()
            _flush(app, 220)
            curve_pm = dlg.widget.grab()
            curve_path = OUT_DIR / f"ambient_curve_{suffix}.png"
            assert curve_pm.save(str(curve_path), "PNG"), f"Failed to save {curve_path}"
            print(f"SAVED: {curve_path.relative_to(ROOT_DIR)} ({curve_pm.width()}x{curve_pm.height()})")
            dlg.hide()
            dlg.close()
            dlg.deleteLater()
            _flush(app, 60)

            win._force_quit = True
            win.hide()
            win.deleteLater()
            _flush(app, 60)

        # Clean up Qt objects before exiting
        QTimer.singleShot(0, app.quit)
        app.processEvents()

        if qt_warnings:
            print(f"QT_WARNINGS ({len(qt_warnings)}):")
            for w in qt_warnings:
                print(f"  - {w}")
        else:
            print("QT_WARNINGS: 0")


if __name__ == "__main__":
    main()
