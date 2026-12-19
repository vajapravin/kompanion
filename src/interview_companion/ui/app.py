"""Main Qt companion controller (overlay, control bar, consent, recovery, post-Stop worker)."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from interview_companion.capture.recorder import (
    MIN_FREE_DISK_GB,
    SessionRecorder,
    check_free_disk_gb,
)
from interview_companion.config import AppConfig, load_config, save_config
from interview_companion.models import SessionMeta
from interview_companion.platform import get_platform_backend
from interview_companion.store import SessionStore, make_session_id
from interview_companion.ui.consent_dialog import ConsentDialog
from interview_companion.ui.control_bar import ControlBar
from interview_companion.ui.doctor_dialog import DoctorDialog
from interview_companion.ui.hotkeys import GlobalHotkeyManager
from interview_companion.ui.overlay import BorderOverlay
from interview_companion.ui.sessions_dialog import SessionsDialog
from interview_companion.ui.settings_dialog import SettingsDialog


class _HotkeyBridge(QObject):
    """Marshals pynput background-thread hotkey events onto the Qt main thread."""

    record = Signal()
    pause = Signal()
    stop = Signal()
    mark_q = Signal()


class CompanionController:
    """Owns the Qt window layer and coordinates recording without blocking the event loop."""

    def __init__(self, app: QApplication, cfg: AppConfig | None = None) -> None:
        self.app = app
        self.cfg = cfg or load_config()
        self.store = SessionStore(self.cfg.data_path)
        self.backend = get_platform_backend()

        self.workbook_path: str = ""
        self.sheet_name: str = ""
        self.job_description: str = ""
        self.active_recorder: SessionRecorder | None = None
        self.active_session_id: str | None = None
        self._crop_px: int = 0
        self._exclusion_warned: bool = False

        screens = app.screens()
        mon_idx = max(0, min(self.cfg.monitor_index - 1, len(screens) - 1))
        geo = screens[mon_idx].geometry()

        self.overlay = BorderOverlay(geo, self.cfg)
        self.bar = ControlBar(geo, idle_hide_s=self.cfg.control_bar_idle_hide_s)
        self.bar.record_clicked.connect(self.on_record)
        self.bar.pause_clicked.connect(self.on_pause_toggle)
        self.bar.stop_clicked.connect(self.on_stop)
        self.bar.mark_q_clicked.connect(self.on_mark_question)
        self.bar.settings_clicked.connect(self.on_settings)
        self.bar.sessions_clicked.connect(self.on_sessions)
        self.bar.doctor_clicked.connect(self.on_doctor)
        self.bar.quit_clicked.connect(self.on_quit)

        self._hk_bridge = _HotkeyBridge()
        self._hk_bridge.record.connect(self.on_record)
        self._hk_bridge.pause.connect(self.on_pause_toggle)
        self._hk_bridge.stop.connect(self.on_stop)
        self._hk_bridge.mark_q.connect(self.on_mark_question)
        self.hotkeys = GlobalHotkeyManager(
            record_hotkey=self.cfg.hotkey_record,
            pause_hotkey=self.cfg.hotkey_pause,
            stop_hotkey=self.cfg.hotkey_stop,
            mark_q_hotkey=self.cfg.hotkey_mark_question,
            on_record=self._hk_bridge.record.emit,
            on_pause=self._hk_bridge.pause.emit,
            on_stop=self._hk_bridge.stop.emit,
            on_mark_q=self._hk_bridge.mark_q.emit,
        )
        self.hotkeys.start()

        self._meter_timer = QTimer()
        self._meter_timer.setInterval(120)
        self._meter_timer.timeout.connect(self._tick_ui)

        self.overlay.show()
        self.bar.show()
        app.processEvents()

        self.overlay_excl = self.backend.exclude_window_from_capture(int(self.overlay.winId()))
        self.bar_excl = self.backend.exclude_window_from_capture(int(self.bar.winId()))
        self.backend.configure_overlay_window(int(self.overlay.winId()))
        self.backend.configure_overlay_window(int(self.bar.winId()))

        if self.overlay_excl.needs_crop_fallback and not self._exclusion_warned:
            self._exclusion_warned = True
            self._crop_px = self.cfg.border_thickness + 2
            QMessageBox.warning(
                None,
                "Overlay Capture Exclusion Unavailable",
                f"{self.overlay_excl.detail}\n\n"
                f"The recorder will automatically crop {self._crop_px}px from video edges "
                "as a fallback. Consider moving the control bar to a secondary monitor.",
            )

        self._check_crash_recovery()
        self.store.purge_expired_media(self.cfg.media_retention_days)

    def _check_crash_recovery(self) -> None:
        unfinished = self.store.find_unfinished_sessions()
        if not unfinished:
            return
        ids = ", ".join(m.id for m in unfinished[:3])
        resp = QMessageBox.question(
            None,
            "Recover Unfinished Recording?",
            f"Found unfinished session(s) from a previous run:\n{ids}\n\n"
            "Mark them as recorded and queue for processing?",
        )
        if resp == QMessageBox.StandardButton.Yes:
            for meta in unfinished:
                meta.state = "queued_for_scoring"
                meta.last_error = "Recovered after unexpected exit."
                self.store.save_meta(meta)

    def _select_audio_indices(self) -> tuple[int | None, int | None]:
        devs = self.backend.list_audio_devices()
        mic_idx = next(
            (d.index for d in devs if d.max_input_channels > 0 and not d.is_loopback), None
        )
        lb = self.backend.find_loopback_device()
        sys_idx = lb.index if lb else None
        return mic_idx, sys_idx

    def _tick_ui(self) -> None:
        if self.active_recorder is None:
            return
        self.bar.update_status(
            self.active_recorder.clock.elapsed_s(),
            self.active_recorder.mic_level,
            self.active_recorder.system_level,
        )

    def on_record(self) -> None:
        if self.active_recorder is not None:
            return
        free_gb = check_free_disk_gb(self.cfg.data_path)
        if free_gb < MIN_FREE_DISK_GB:
            reply = QMessageBox.warning(
                None,
                "Low Disk Space",
                f"Only {free_gb:.2f} GB free (recommended >= {MIN_FREE_DISK_GB:.1f} GB). Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        consent = ConsentDialog()
        if consent.exec() != consent.DialogCode.Accepted:
            return

        sid = make_session_id(consent.candidate_name)
        meta = SessionMeta(
            id=sid,
            candidate_name=consent.candidate_name,
            candidate_track=self.cfg.candidate_track,
            job_description=self.job_description,
            workbook_path=self.workbook_path or None,
            sheet_name=self.sheet_name or None,
            weights=self.cfg.weights.as_dict(),
            segmentation_model=self.cfg.segmentation_model,
            scoring_model=self.cfg.scoring_model,
            debrief_model=self.cfg.debrief_model,
            consent_confirmed=True,
            consent_timestamp=datetime.now(UTC).isoformat(),
            state="created",
        )
        self.store.create_session(meta)

        mic_idx, sys_idx = self._select_audio_indices()
        recorder = SessionRecorder(
            self.store,
            sid,
            monitor_index=self.cfg.monitor_index,
            width=self.cfg.capture_width,
            fps=self.cfg.capture_fps,
            crop_px=self._crop_px,
            mic_device_index=mic_idx,
            system_device_index=sys_idx,
        )
        self.active_recorder = recorder
        self.active_session_id = sid
        recorder.start()

        self.overlay.set_state("recording")
        self.bar.set_recording_state("recording")
        self._meter_timer.start()

    def on_pause_toggle(self) -> None:
        if self.active_recorder is None:
            return
        if self.active_recorder.clock.is_paused:
            self.active_recorder.resume()
            self.overlay.set_state("recording")
            self.bar.set_recording_state("recording")
        else:
            self.active_recorder.pause()
            self.overlay.set_state("paused")
            self.bar.set_recording_state("paused")

    def on_mark_question(self) -> None:
        if self.active_recorder is not None:
            self.active_recorder.mark_question()

    def on_stop(self) -> None:
        if self.active_recorder is None or self.active_session_id is None:
            return
        self._meter_timer.stop()
        sid = self.active_session_id
        self.active_recorder.stop(finalize=True)
        self.active_recorder = None
        self.active_session_id = None

        self.overlay.set_state("ready")
        self.bar.set_recording_state("ready")
        self.bar.update_status(0.0, 0.0, 0.0)

        # Spawn offline-resilient processing in a separate worker process (Section 8, FR-36)
        subprocess.Popen(
            [sys.executable, "-m", "interview_companion", "process", sid],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        QMessageBox.information(
            None,
            "Recording Saved",
            f"Session '{sid}' saved and queued for background transcription & scoring.\n"
            f"Run `python -m interview_companion review {sid}` to view results.",
        )

    def on_settings(self) -> None:
        dlg = SettingsDialog(
            self.cfg,
            workbook_path=self.workbook_path,
            sheet_name=self.sheet_name,
            job_description=self.job_description,
        )
        if dlg.exec() == dlg.DialogCode.Accepted:
            self.cfg = dlg.cfg
            save_config(self.cfg)
            self.store = SessionStore(self.cfg.data_path)
            self.workbook_path = dlg.workbook_path
            self.sheet_name = dlg.sheet_name
            self.job_description = dlg.job_description
            self.overlay.cfg = self.cfg
            self.overlay.thickness = max(2, int(self.cfg.border_thickness))
            self.overlay.update()

    def on_sessions(self) -> None:
        dlg = SessionsDialog(self.store)
        dlg.exec()

    def on_doctor(self) -> None:
        dlg = DoctorDialog(self.cfg, self.backend, self.overlay_excl)
        dlg.exec()

    def on_quit(self) -> None:
        self.hotkeys.stop()
        if self.active_recorder is not None:
            self.on_stop()
        self.overlay.close()
        self.bar.close()
        self.app.quit()


def launch_companion() -> int:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    _controller = CompanionController(app)
    return app.exec()
