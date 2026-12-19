"""First-run & diagnostics dialog (NFR-12, NFR-16)."""

from __future__ import annotations

import shutil

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout

from interview_companion.capture.recorder import check_free_disk_gb
from interview_companion.config import AppConfig
from interview_companion.platform.base import ExclusionResult, PlatformBackend
from interview_companion.secrets import has_api_key


class DoctorDialog(QDialog):
    def __init__(
        self,
        cfg: AppConfig,
        backend: PlatformBackend,
        exclusion: ExclusionResult | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("System Check & Diagnostics")
        self.setMinimumSize(480, 340)

        layout = QVBoxLayout(self)
        browser = QTextBrowser()
        free_gb = check_free_disk_gb(cfg.data_path)
        ffmpeg = shutil.which("ffmpeg") or "MISSING"
        perms = backend.check_permissions()
        lb = backend.find_loopback_device()
        devs = [d.name for d in backend.list_audio_devices() if d.max_input_channels > 0]

        def badge(ok: bool | None) -> str:
            if ok is True:
                return "<b style='color:#16a34a'>OK</b>"
            if ok is False:
                return "<b style='color:#dc2626'>MISSING</b>"
            return "<b style='color:#d97706'>CHECK</b>"

        notes_html = "".join(f"<li>{n}</li>" for n in perms.notes) or "<li>No warnings.</li>"
        excl_line = (
            f"{badge(exclusion.ok)} {exclusion.mechanism} — {exclusion.detail}"
            if exclusion
            else "Not checked yet"
        )
        browser.setHtml(
            f"<h3>Environment ({backend.name})</h3>"
            f"<ul>"
            f"<li><b>FFmpeg:</b> {badge(ffmpeg != 'MISSING')} {ffmpeg}</li>"
            f"<li><b>Free disk space:</b> {badge(free_gb >= 2.0)} {free_gb} GB</li>"
            f"<li><b>Anthropic API key (keychain/env):</b> {badge(has_api_key())}</li>"
            f"<li><b>Microphone input:</b> {badge(perms.microphone)} ({len(devs)} input devices)</li>"
            f"<li><b>System-audio loopback:</b> {badge(lb is not None)} {lb.name if lb else 'not found'}</li>"
            f"<li><b>Screen Recording perm:</b> {badge(perms.screen_recording)}</li>"
            f"<li><b>Overlay capture exclusion:</b> {excl_line}</li>"
            f"</ul>"
            f"<h4>Notes</h4><ul>{notes_html}</ul>"
        )
        layout.addWidget(browser)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(self.reject)
        btns.accepted.connect(self.accept)
        layout.addWidget(btns)
