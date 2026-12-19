"""Settings dialog covering API key (OS keychain), models, session role/JD, workbook, capture & retention (FR-35)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from interview_companion.config import AppConfig
from interview_companion.pipeline.workbook import list_question_sheets
from interview_companion.secrets import has_api_key, set_api_key


class SettingsDialog(QDialog):
    def __init__(
        self,
        cfg: AppConfig,
        *,
        workbook_path: str = "",
        sheet_name: str = "",
        job_description: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("AI Interview Companion — Settings")
        self.setMinimumSize(540, 440)
        self.cfg = cfg.model_copy(deep=True)
        self.workbook_path = workbook_path
        self.sheet_name = sheet_name
        self.job_description = job_description

        root = QVBoxLayout(self)
        tabs = QTabWidget()
        root.addWidget(tabs)

        # --- Tab 1: Session & Role ---
        sess_w = QWidget()
        sess_form = QFormLayout(sess_w)
        self.candidate_track = QComboBox()
        self.candidate_track.addItems(["mic", "system", "mixed"])
        self.candidate_track.setCurrentText(cfg.candidate_track)
        sess_form.addRow("Candidate audio track:", self.candidate_track)

        wb_row = QHBoxLayout()
        self.wb_edit = QLineEdit(workbook_path)
        btn_wb = QPushButton("Browse…")
        btn_wb.clicked.connect(self._pick_workbook)
        wb_row.addWidget(self.wb_edit)
        wb_row.addWidget(btn_wb)
        sess_form.addRow("Question bank (.xlsx):", wb_row)

        self.sheet_combo = QComboBox()
        self._refresh_sheets(workbook_path, sheet_name)
        sess_form.addRow("Workbook sheet:", self.sheet_combo)

        self.jd_edit = QTextEdit(job_description)
        self.jd_edit.setPlaceholderText(
            "Paste the job description for keyword/competency matching…"
        )
        sess_form.addRow("Job description:", self.jd_edit)
        tabs.addTab(sess_w, "Session")

        # --- Tab 2: AI & Privacy ---
        ai_w = QWidget()
        ai_form = QFormLayout(ai_w)
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText(
            "Stored in OS keychain (currently set)" if has_api_key() else "sk-ant-…"
        )
        ai_form.addRow("Anthropic API key:", self.api_key_edit)
        self.seg_model = QLineEdit(cfg.segmentation_model)
        self.score_model = QLineEdit(cfg.scoring_model)
        self.debrief_model = QLineEdit(cfg.debrief_model)
        ai_form.addRow("Segmentation model:", self.seg_model)
        ai_form.addRow("Scoring model:", self.score_model)
        ai_form.addRow("Debrief model:", self.debrief_model)

        self.budget_spin = QDoubleSpinBox()
        self.budget_spin.setRange(0.10, 50.0)
        self.budget_spin.setSingleStep(0.5)
        self.budget_spin.setValue(cfg.budget_usd)
        ai_form.addRow("Budget cap (US$/session):", self.budget_spin)

        self.whisper_combo = QComboBox()
        self.whisper_combo.addItems(["tiny", "base", "small", "medium", "large-v3"])
        self.whisper_combo.setCurrentText(cfg.whisper_model)
        ai_form.addRow("Whisper model:", self.whisper_combo)

        self.device_combo = QComboBox()
        self.device_combo.addItems(["cpu", "mps", "cuda", "auto"])
        self.device_combo.setCurrentText(cfg.whisper_device)
        ai_form.addRow("Whisper device:", self.device_combo)

        self.vocab_edit = QLineEdit(cfg.custom_vocabulary)
        self.vocab_edit.setPlaceholderText("LoRA, KV cache, RLHF, FlashAttention…")
        ai_form.addRow("Custom vocabulary:", self.vocab_edit)

        self.scrub_chk = QCheckBox(
            "Scrub names, emails, and phone numbers before sending to Claude"
        )
        self.scrub_chk.setChecked(cfg.scrub_pii)
        ai_form.addRow("", self.scrub_chk)

        self.double_chk = QCheckBox("Double-score each answer and average (2× API cost)")
        self.double_chk.setChecked(cfg.double_scoring)
        ai_form.addRow("", self.double_chk)
        tabs.addTab(ai_w, "Models & Privacy")

        # --- Tab 3: Capture & Data ---
        cap_w = QWidget()
        cap_form = QFormLayout(cap_w)
        self.monitor_spin = QSpinBox()
        self.monitor_spin.setRange(1, 8)
        self.monitor_spin.setValue(cfg.monitor_index)
        cap_form.addRow("Monitor index:", self.monitor_spin)

        self.width_spin = QSpinBox()
        self.width_spin.setRange(640, 3840)
        self.width_spin.setSingleStep(160)
        self.width_spin.setValue(cfg.capture_width)
        cap_form.addRow("Video width (px):", self.width_spin)

        self.fps_spin = QSpinBox()
        self.fps_spin.setRange(1, 30)
        self.fps_spin.setValue(cfg.capture_fps)
        cap_form.addRow("Frame rate (fps):", self.fps_spin)

        self.border_spin = QSpinBox()
        self.border_spin.setRange(2, 16)
        self.border_spin.setValue(cfg.border_thickness)
        cap_form.addRow("Border thickness (px):", self.border_spin)

        self.idle_hide_spin = QSpinBox()
        self.idle_hide_spin.setRange(0, 300)
        self.idle_hide_spin.setValue(cfg.control_bar_idle_hide_s)
        cap_form.addRow("Auto-collapse idle (s, 0=off):", self.idle_hide_spin)

        self.hk_record_edit = QLineEdit(cfg.hotkey_record)
        self.hk_pause_edit = QLineEdit(cfg.hotkey_pause)
        self.hk_stop_edit = QLineEdit(cfg.hotkey_stop)
        self.hk_mark_edit = QLineEdit(cfg.hotkey_mark_question)
        cap_form.addRow("Hotkey Record:", self.hk_record_edit)
        cap_form.addRow("Hotkey Pause:", self.hk_pause_edit)
        cap_form.addRow("Hotkey Stop:", self.hk_stop_edit)
        cap_form.addRow("Hotkey Mark Q:", self.hk_mark_edit)

        self.data_dir_edit = QLineEdit(cfg.data_dir)
        cap_form.addRow("Data folder:", self.data_dir_edit)

        self.retention_spin = QSpinBox()
        self.retention_spin.setRange(0, 365)
        self.retention_spin.setValue(cfg.media_retention_days)
        cap_form.addRow("Raw media retention (days):", self.retention_spin)

        self.del_after_chk = QCheckBox("Delete raw video/audio automatically after scoring")
        self.del_after_chk.setChecked(cfg.delete_media_after_scoring)
        cap_form.addRow("", self.del_after_chk)
        tabs.addTab(cap_w, "Capture & Data")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._apply_and_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _pick_workbook(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Question Bank", "", "Excel Workbook (*.xlsx)"
        )
        if path:
            self.wb_edit.setText(path)
            self._refresh_sheets(path, "")

    def _refresh_sheets(self, path_str: str, preferred: str) -> None:
        self.sheet_combo.clear()
        if not path_str:
            return
        try:
            sheets = list_question_sheets(Path(path_str))
            self.sheet_combo.addItems(sheets)
            if preferred in sheets:
                self.sheet_combo.setCurrentText(preferred)
        except Exception:
            pass

    def _apply_and_accept(self) -> None:
        new_key = self.api_key_edit.text().strip()
        if new_key:
            set_api_key(new_key)

        self.cfg.candidate_track = self.candidate_track.currentText()  # type: ignore[assignment]
        self.cfg.segmentation_model = self.seg_model.text().strip() or self.cfg.segmentation_model
        self.cfg.scoring_model = self.score_model.text().strip() or self.cfg.scoring_model
        self.cfg.debrief_model = self.debrief_model.text().strip() or self.cfg.debrief_model
        self.cfg.budget_usd = float(self.budget_spin.value())
        self.cfg.whisper_model = self.whisper_combo.currentText()  # type: ignore[assignment]
        self.cfg.whisper_device = self.device_combo.currentText()  # type: ignore[assignment]
        self.cfg.custom_vocabulary = self.vocab_edit.text().strip()
        self.cfg.scrub_pii = self.scrub_chk.isChecked()
        self.cfg.double_scoring = self.double_chk.isChecked()
        self.cfg.monitor_index = int(self.monitor_spin.value())
        self.cfg.capture_width = int(self.width_spin.value())
        self.cfg.capture_fps = int(self.fps_spin.value())
        self.cfg.border_thickness = int(self.border_spin.value())
        self.cfg.control_bar_idle_hide_s = int(self.idle_hide_spin.value())
        self.cfg.hotkey_record = self.hk_record_edit.text().strip() or self.cfg.hotkey_record
        self.cfg.hotkey_pause = self.hk_pause_edit.text().strip() or self.cfg.hotkey_pause
        self.cfg.hotkey_stop = self.hk_stop_edit.text().strip() or self.cfg.hotkey_stop
        self.cfg.hotkey_mark_question = (
            self.hk_mark_edit.text().strip() or self.cfg.hotkey_mark_question
        )
        self.cfg.data_dir = self.data_dir_edit.text().strip() or self.cfg.data_dir
        self.cfg.media_retention_days = int(self.retention_spin.value())
        self.cfg.delete_media_after_scoring = self.del_after_chk.isChecked()

        self.workbook_path = self.wb_edit.text().strip()
        self.sheet_name = self.sheet_combo.currentText().strip()
        self.job_description = self.jd_edit.toPlainText().strip()
        self.accept()
