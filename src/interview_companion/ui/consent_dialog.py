"""Per-session explicit consent gate required before recording starts (FR-37)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)


class ConsentDialog(QDialog):
    """Forces explicit participant consent confirmation before every new recording session."""

    def __init__(self, parent=None, *, default_candidate: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Recording Consent Required")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        info = QLabel(
            "<b>Consent check</b><br>"
            "This app records screen video, microphone audio, and system audio locally. "
            "Only transcript text and the job description are sent to the Claude API. "
            "The border turns red while recording — there is no stealth mode."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        layout.addWidget(QLabel("Candidate name (for session label):"))
        self.name_input = QLineEdit(default_candidate)
        layout.addWidget(self.name_input)

        self.checkbox = QCheckBox(
            "I confirm that everyone being recorded has agreed to this recording."
        )
        layout.addWidget(self.checkbox)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText("Start Recording")
        ok_btn.setEnabled(False)
        self.checkbox.toggled.connect(ok_btn.setEnabled)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    @property
    def candidate_name(self) -> str:
        return self.name_input.text().strip()
