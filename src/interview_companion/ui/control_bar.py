"""Compact, draggable top-center control bar with timer and level meters (FR-03, FR-04, FR-06)."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QWidget,
)


def format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    mins, secs = divmod(total, 60)
    hrs, mins = divmod(mins, 60)
    if hrs:
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


class ControlBar(QWidget):
    """Non-focus-stealing control bar docked at top center of the monitor."""

    record_clicked = Signal()
    pause_clicked = Signal()
    stop_clicked = Signal()
    mark_q_clicked = Signal()
    settings_clicked = Signal()
    sessions_clicked = Signal()
    doctor_clicked = Signal()
    quit_clicked = Signal()

    def __init__(self, screen_geo: QRect, *, idle_hide_s: int = 0) -> None:
        super().__init__()
        self._drag_offset: QPoint | None = None
        self._idle_hide_s = max(0, int(idle_hide_s))
        self._collapsed = False
        self._content_widgets: list = []

        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setStyleSheet(
            "QWidget { background: #18181b; color: #f4f4f5; font-size: 12px; }"
            "QPushButton { background: #27272a; color: #f4f4f5; border: 1px solid #3f3f46; "
            "  border-radius: 5px; padding: 4px 10px; }"
            "QPushButton:hover { background: #3f3f46; }"
            "QPushButton:disabled { color: #71717a; background: #1f1f23; }"
            "QPushButton#btn_rec { background: #dc2626; border-color: #ef4444; font-weight: 600; }"
            "QPushButton#btn_rec:disabled { background: #450a0a; color: #a1a1aa; }"
            "QProgressBar { background: #27272a; border: 1px solid #3f3f46; border-radius: 3px; }"
            "QProgressBar::chunk { background: #22c55e; }"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(6)

        self.indicator = QLabel("● READY")
        self.indicator.setStyleSheet("color: #22c55e; font-weight: 700; min-width: 78px;")
        self.timer_label = QLabel("00:00")
        self.timer_label.setStyleSheet("font-family: monospace; font-size: 13px; min-width: 48px;")

        self.mic_meter = QProgressBar()
        self.mic_meter.setRange(0, 100)
        self.mic_meter.setTextVisible(False)
        self.mic_meter.setFixedSize(46, 10)
        self.mic_meter.setToolTip("Microphone level")

        self.sys_meter = QProgressBar()
        self.sys_meter.setRange(0, 100)
        self.sys_meter.setTextVisible(False)
        self.sys_meter.setFixedSize(46, 10)
        self.sys_meter.setToolTip("System audio level")

        self.btn_record = QPushButton("Record")
        self.btn_record.setObjectName("btn_rec")
        self.btn_pause = QPushButton("Pause")
        self.btn_pause.setEnabled(False)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setEnabled(False)
        self.btn_mark = QPushButton("Mark Q")
        self.btn_mark.setEnabled(False)
        self.btn_settings = QPushButton("Settings")
        self.btn_sessions = QPushButton("Sessions")
        self.btn_doctor = QPushButton("Check")
        self.btn_handle = QPushButton("▾")
        self.btn_handle.setToolTip("Expand / collapse control bar")
        self.btn_handle.setFixedWidth(24)
        self.btn_handle.clicked.connect(self.toggle_collapsed)
        self.btn_quit = QPushButton("×")
        self.btn_quit.setToolTip("Quit companion")
        self.btn_quit.setFixedWidth(26)

        self.btn_record.clicked.connect(self.record_clicked.emit)
        self.btn_pause.clicked.connect(self.pause_clicked.emit)
        self.btn_stop.clicked.connect(self.stop_clicked.emit)
        self.btn_mark.clicked.connect(self.mark_q_clicked.emit)
        self.btn_settings.clicked.connect(self.settings_clicked.emit)
        self.btn_sessions.clicked.connect(self.sessions_clicked.emit)
        self.btn_doctor.clicked.connect(self.doctor_clicked.emit)
        self.btn_quit.clicked.connect(self.quit_clicked.emit)

        lbl_mic = QLabel("Mic")
        lbl_sys = QLabel("Sys")
        self._content_widgets = [
            self.timer_label,
            lbl_mic,
            self.mic_meter,
            lbl_sys,
            self.sys_meter,
            self.btn_record,
            self.btn_pause,
            self.btn_stop,
            self.btn_mark,
            self.btn_settings,
            self.btn_sessions,
            self.btn_doctor,
            self.btn_quit,
        ]
        layout.addWidget(self.indicator)
        for w in self._content_widgets:
            layout.addWidget(w)
        layout.addWidget(self.btn_handle)

        self.adjustSize()
        self.move(screen_geo.x() + (screen_geo.width() - self.width()) // 2, screen_geo.y() + 14)

    def set_recording_state(self, state: str) -> None:
        if state == "recording":
            self.indicator.setText("● REC")
            self.indicator.setStyleSheet("color: #ef4444; font-weight: 700; min-width: 78px;")
            self.btn_record.setEnabled(False)
            self.btn_pause.setEnabled(True)
            self.btn_pause.setText("Pause")
            self.btn_stop.setEnabled(True)
            self.btn_mark.setEnabled(True)
        elif state == "paused":
            self.indicator.setText("◐ PAUSED")
            self.indicator.setStyleSheet("color: #f59e0b; font-weight: 700; min-width: 78px;")
            self.btn_record.setEnabled(False)
            self.btn_pause.setEnabled(True)
            self.btn_pause.setText("Resume")
            self.btn_stop.setEnabled(True)
            self.btn_mark.setEnabled(True)
        else:
            self.indicator.setText("● READY")
            self.indicator.setStyleSheet("color: #22c55e; font-weight: 700; min-width: 78px;")
            self.btn_record.setEnabled(True)
            self.btn_pause.setEnabled(False)
            self.btn_pause.setText("Pause")
            self.btn_stop.setEnabled(False)
            self.btn_mark.setEnabled(False)

    @property
    def is_collapsed(self) -> bool:
        return self._collapsed

    def toggle_collapsed(self) -> None:
        self._collapsed = not self._collapsed
        for w in self._content_widgets:
            w.setVisible(not self._collapsed)
        self.btn_handle.setText("▸" if self._collapsed else "▾")
        self.adjustSize()

    def update_status(self, elapsed_s: float, mic_level: float, sys_level: float) -> None:
        self.timer_label.setText(format_elapsed(elapsed_s))
        self.mic_meter.setValue(int(max(0.0, min(1.0, mic_level)) * 100))
        self.sys_meter.setValue(int(max(0.0, min(1.0, sys_level)) * 100))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        event.accept()
