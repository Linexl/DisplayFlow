"""
DisplayFlow — Fluent Dialogs
First-run system check dialog and update available dialog.
"""

import subprocess
import threading
import webbrowser
from pathlib import Path
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    FluentIcon as FIF,
    IconWidget,
    MessageBoxBase,
    ProgressBar,
    PushButton,
    StrongBodyLabel,
    SubtitleLabel,
)
import display
from i18n import t
from ui.fluent_components import safe_icon
from ui.workers import run_async
from updater import CURRENT_VERSION, download_installer, format_size, launch_installer_overwrite


def _run_first_run_checks(config):
    """Run startup system checks off the UI thread with no console flash."""
    checks = []

    ddc_ok, ddc_msg = display.check_ddc_available()
    checks.append((t("first_run.check_ddc"), ddc_msg, ddc_ok))

    rates = display.get_available_refresh_rates()
    if rates:
        checks.append((
            t("first_run.check_refresh"),
            t("first_run.refresh_rates", rates=", ".join(str(r) for r in rates)),
            True,
        ))
    else:
        checks.append((t("first_run.check_refresh"), t("first_run.refresh_fail"), False))

    flux_running = False
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq flux.exe"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=creationflags,
        )
        if "flux.exe" in result.stdout.lower():
            flux_running = True
    except Exception:
        pass

    if flux_running:
        checks.append((t("first_run.check_flux"), t("first_run.flux_running"), False))
    else:
        checks.append((t("first_run.check_flux"), t("first_run.flux_ok"), True))

    sun_config = config.get("sun_schedule", {})
    lat = sun_config.get("latitude", 39.90)
    lon = sun_config.get("longitude", 116.40)
    if lat == 0 and lon == 0:
        checks.append((t("first_run.check_location"), t("first_run.location_not_set"), False))
    else:
        checks.append((t("first_run.check_location"), t("first_run.location_set", lat=lat, lon=lon), True))

    return checks


class FirstRunDialog(MessageBoxBase):
    """Fluent welcome & system check dialog run asynchronously without console flash."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.widget.setMinimumWidth(460)

        # Header with custom DisplayFlow logo
        header = QHBoxLayout()
        header.setSpacing(12)
        from tray import render_app_pixmap
        logo_pm = render_app_pixmap(88)
        logo_pm.setDevicePixelRatio(2.0)
        logo_lbl = QLabel(self)
        logo_lbl.setFixedSize(44, 44)
        logo_lbl.setPixmap(logo_pm)
        header.addWidget(logo_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_col.addWidget(SubtitleLabel(t("first_run.welcome"), self))
        sub = CaptionLabel(f"{t('about.version', version=CURRENT_VERSION)} · Linexl", self)
        sub.setTextColor("#666666", "#B0B0B0")
        title_col.addWidget(sub)
        header.addLayout(title_col, 1)
        self.viewLayout.addLayout(header)

        self._status_label = CaptionLabel(t("first_run.checking"), self)
        self.viewLayout.addWidget(self._status_label)

        self._results_card = CardWidget(self)
        self._results_card.setBorderRadius(8)
        self._results_layout = QVBoxLayout(self._results_card)
        self._results_layout.setContentsMargins(16, 12, 16, 12)
        self._results_layout.setSpacing(8)
        self._loading_lbl = BodyLabel(t("common.loading"), self._results_card)
        self._results_layout.addWidget(self._loading_lbl)
        self.viewLayout.addWidget(self._results_card)

        tip = CaptionLabel(t("first_run.tip"), self)
        tip.setWordWrap(True)
        tip.setTextColor("#666666", "#B0B0B0")
        self.viewLayout.addWidget(tip)

        self.yesButton.setText(t("first_run.got_it"))
        self.cancelButton.hide()

        self.accepted.connect(lambda: self.config.set("first_run_complete", True))

        run_async(lambda: _run_first_run_checks(self.config), on_result=self._populate_checks)

    def _populate_checks(self, checks):
        if not checks:
            return
        try:
            while self._results_layout.count():
                item = self._results_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()

            for name, msg, ok in checks:
                row = QHBoxLayout()
                row.setSpacing(10)
                ico = IconWidget(
                    safe_icon("ACCEPT", FIF.ACCEPT) if ok else safe_icon("INFO", FIF.INFO),
                    self._results_card,
                )
                ico.setFixedSize(16, 16)
                row.addWidget(ico, 0, Qt.AlignTop)

                text_col = QVBoxLayout()
                text_col.setSpacing(1)
                text_col.addWidget(StrongBodyLabel(name, self._results_card))
                detail = CaptionLabel(msg, self._results_card)
                detail.setWordWrap(True)
                detail.setTextColor("#666666", "#B0B0B0")
                text_col.addWidget(detail)
                row.addLayout(text_col, 1)

                self._results_layout.addLayout(row)
        except RuntimeError:
            pass


class UpdateDialog(MessageBoxBase):
    """Fluent dialog notifying the user of a newer release with optional
    in-app overwrite update (downloads setup exe and launches with UAC)."""

    _progressSignal = Signal(object, object)
    _finishedSignal = Signal(object, object)

    def __init__(self, version, url, installer_url=None, on_quit_for_update=None, parent=None):
        super().__init__(parent)
        self.version = version
        self.url = url
        self.installer_url = installer_url or ""
        self._on_quit_for_update = on_quit_for_update
        self._downloading = False
        self._cancel_event = threading.Event()
        self.widget.setMinimumWidth(440)

        # Header with DisplayFlow icon + title
        header = QHBoxLayout()
        header.setSpacing(12)
        from tray import render_app_pixmap
        logo_pm = render_app_pixmap(80)
        logo_pm.setDevicePixelRatio(2.0)
        logo_lbl = QLabel(self)
        logo_lbl.setFixedSize(40, 40)
        logo_lbl.setPixmap(logo_pm)
        header.addWidget(logo_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_col.addWidget(SubtitleLabel(t("update.title"), self))
        app_sub = CaptionLabel(t("app.name"), self)
        app_sub.setTextColor("#666666", "#B0B0B0")
        title_col.addWidget(app_sub)
        header.addLayout(title_col, 1)
        self.viewLayout.addLayout(header)

        # Version comparison card with clear visual hierarchy
        ver_card = CardWidget(self)
        ver_card.setBorderRadius(8)
        ver_row = QHBoxLayout(ver_card)
        ver_row.setContentsMargins(22, 16, 22, 16)
        ver_row.setSpacing(16)

        cur_col = QVBoxLayout()
        cur_col.setSpacing(4)
        cur_cap = CaptionLabel(t("update.current_version_label"), ver_card)
        cur_cap.setAlignment(Qt.AlignCenter)
        cur_cap.setTextColor("#666666", "#B0B0B0")
        cur_val = BodyLabel(f"v{CURRENT_VERSION}", ver_card)
        cur_val.setAlignment(Qt.AlignCenter)
        cur_val.setTextColor("#666666", "#B0B0B0")
        cur_col.addWidget(cur_cap)
        cur_col.addWidget(cur_val)
        ver_row.addLayout(cur_col, 1)

        arrow_lbl = BodyLabel("→", ver_card)
        arrow_lbl.setAlignment(Qt.AlignCenter)
        arrow_lbl.setTextColor("#888888", "#888888")
        ver_row.addWidget(arrow_lbl, 0, Qt.AlignVCenter)

        ver_str = str(version).strip()
        ver_display = ver_str if ver_str.startswith("v") else f"v{ver_str}"
        new_col = QVBoxLayout()
        new_col.setSpacing(4)
        new_cap = CaptionLabel(t("update.new_version_label"), ver_card)
        new_cap.setAlignment(Qt.AlignCenter)
        new_cap.setTextColor("#0078D4", "#4CC2FF")
        new_val = SubtitleLabel(ver_display, ver_card)
        new_val.setAlignment(Qt.AlignCenter)
        new_val.setTextColor("#0078D4", "#4CC2FF")
        new_col.addWidget(new_cap)
        new_col.addWidget(new_val)
        ver_row.addLayout(new_col, 1)

        self.viewLayout.addWidget(ver_card)

        self._progress_bar = ProgressBar(self)
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setVisible(False)
        self.viewLayout.addWidget(self._progress_bar)

        self._status_label = CaptionLabel("", self)
        self._status_label.setWordWrap(True)
        self._status_label.setTextColor("#666666", "#B0B0B0")
        self._status_label.setVisible(False)
        self.viewLayout.addWidget(self._status_label)

        # Action buttons: [立即更新] [手动下载] [稍后再说]
        self._manual_btn = PushButton(t("update.manual_download"), self.buttonGroup)
        self._manual_btn.setAttribute(Qt.WA_LayoutUsesWidgetRect)
        self._manual_btn.clicked.connect(self._open_url)
        self.buttonLayout.insertWidget(1, self._manual_btn, 1, Qt.AlignVCenter)
        self._manual_btn.setVisible(bool(self.installer_url))

        if self.installer_url:
            self.yesButton.setText(t("update.install_now"))
        else:
            self.yesButton.setText(t("update.download"))
        self.cancelButton.setText(t("update.later"))

        self._progressSignal.connect(self._on_progress)
        self._finishedSignal.connect(self._on_download_finished)
        self.rejected.connect(self._cancel_download)

    def validate(self):
        """Intercept yesButton click to start in-app download instead of closing immediately."""
        if not self.installer_url:
            self._open_url()
            return True
        if self._downloading:
            return False
        self._start_download()
        return False

    def _start_download(self):
        self._downloading = True
        self._cancel_event = threading.Event()
        self.yesButton.setEnabled(False)
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setVisible(True)
        self._status_label.setText(t("update.downloading_unknown", downloaded="0 B"))
        self._status_label.setVisible(True)

        cancel_ev = self._cancel_event
        dl_url = self.installer_url
        ver = self.version

        def worker():
            try:
                path = download_installer(
                    dl_url,
                    ver,
                    on_progress=lambda d, tot: self._progressSignal.emit(d, tot),
                    cancel_event=cancel_ev,
                )
                self._finishedSignal.emit(path, None)
            except Exception as exc:
                self._finishedSignal.emit(None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_progress(self, downloaded, total):
        try:
            dl_txt = format_size(downloaded)
            if total and total > 0:
                pct = max(0, min(100, int(downloaded * 100 / total)))
                self._progress_bar.setValue(pct)
                self._status_label.setText(
                    t("update.downloading", percent=pct, downloaded=dl_txt, total=format_size(total))
                )
            else:
                self._status_label.setText(t("update.downloading_unknown", downloaded=dl_txt))
        except RuntimeError:
            pass

    def _on_download_finished(self, path, error):
        self._downloading = False
        if self._cancel_event.is_set() or (error == "cancelled"):
            return
        try:
            if error or not path:
                self._progress_bar.setVisible(False)
                self.yesButton.setEnabled(True)
                self._status_label.setText(t("update.download_failed"))
                self._status_label.setVisible(True)
                return

            self._progress_bar.setValue(100)
            self._status_label.setText(t("update.launching"))
            self._status_label.setVisible(True)
            if launch_installer_overwrite(path):
                self.accept()
                if self._on_quit_for_update:
                    self._on_quit_for_update()
            else:
                self.yesButton.setEnabled(True)
                self._status_label.setText(t("update.uac_cancelled"))
        except RuntimeError:
            pass

    def _cancel_download(self):
        self._cancel_event.set()
        self._downloading = False

    def _open_url(self):
        webbrowser.open(self.url)
