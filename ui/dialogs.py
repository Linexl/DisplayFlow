"""
DisplayPal — Fluent Dialogs
First-run system check dialog and update available dialog.
"""

import subprocess
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    FluentIcon as FIF,
    IconWidget,
    MessageBoxBase,
    StrongBodyLabel,
    SubtitleLabel,
)
import display
from i18n import t
from ui.fluent_components import safe_icon
from ui.workers import run_async
from updater import CURRENT_VERSION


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
    lat = sun_config.get("latitude", 0)
    lon = sun_config.get("longitude", 0)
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

        # Header with logo
        header = QHBoxLayout()
        header.setSpacing(12)
        logo_path = Path(__file__).parent.parent / "assets" / "mousewheel_logo.png"
        if logo_path.exists():
            pm = QPixmap(str(logo_path))
            if not pm.isNull():
                logo_lbl = QLabel(self)
                logo_lbl.setPixmap(pm.scaled(44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                header.addWidget(logo_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_col.addWidget(SubtitleLabel(t("first_run.welcome"), self))
        sub = CaptionLabel(t("app.by"), self)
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
    """Fluent dialog notifying the user of a newer release."""

    def __init__(self, version, url, parent=None):
        super().__init__(parent)
        self.url = url
        self.widget.setMinimumWidth(380)

        self.viewLayout.addWidget(SubtitleLabel(t("update.title"), self))
        body = BodyLabel(t("update.body", version=version, current=CURRENT_VERSION), self)
        body.setWordWrap(True)
        self.viewLayout.addWidget(body)

        self.yesButton.setText(t("update.download"))
        self.cancelButton.setText(t("update.later"))

        self.accepted.connect(self._open_url)

    def _open_url(self):
        import webbrowser
        webbrowser.open(self.url)
