"""Click-through, always-on-top border overlay with state colors & accessible styles (FR-01, FR-07, NFR-14)."""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from interview_companion.config import AppConfig

OverlayState = Literal["ready", "recording", "paused"]


class BorderOverlay(QWidget):
    """Frameless, transparent, click-through window outlining the captured monitor."""

    def __init__(self, geometry: QRect, cfg: AppConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self._state: OverlayState = "ready"
        self.thickness = max(2, int(cfg.border_thickness))

        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setGeometry(geometry)

    @property
    def state(self) -> OverlayState:
        return self._state

    def set_state(self, state: OverlayState) -> None:
        self._state = state
        self.update()

    def _pen_for_state(self) -> QPen:
        if self._state == "recording":
            color = QColor(self.cfg.border_color_recording)
            style = Qt.PenStyle.SolidLine
        elif self._state == "paused":
            color = QColor(self.cfg.border_color_paused)
            style = Qt.PenStyle.DashLine  # Accessible non-color cue (NFR-14)
        else:
            color = QColor(self.cfg.border_color_ready)
            style = Qt.PenStyle.SolidLine
        pen = QPen(color)
        pen.setWidth(self.thickness)
        pen.setStyle(style)
        return pen

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setPen(self._pen_for_state())
        half = self.thickness // 2
        painter.drawRect(half, half, self.width() - self.thickness, self.height() - self.thickness)
