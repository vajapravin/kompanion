"""Session library dialog: list, reopen in review UI, re-score, purge media, delete (FR-34, FR-38)."""

from __future__ import annotations

import subprocess
import sys

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from interview_companion.store import SessionStore


class SessionsDialog(QDialog):
    def __init__(self, store: SessionStore, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("Session Library")
        self.setMinimumSize(720, 380)

        root = QVBoxLayout(self)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Session ID", "Candidate", "State", "Answers", "Score", "Media (MB)"]
        )
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        root.addWidget(self.table)

        actions = QHBoxLayout()
        btn_review = QPushButton("Open Review")
        btn_rescore = QPushButton("Re-score")
        btn_purge = QPushButton("Delete Media")
        btn_delete = QPushButton("Delete Session")
        btn_refresh = QPushButton("Refresh")

        btn_review.clicked.connect(self._open_review)
        btn_rescore.clicked.connect(self._rescore)
        btn_purge.clicked.connect(self._delete_media)
        btn_delete.clicked.connect(self._delete_session)
        btn_refresh.clicked.connect(self.refresh)

        for b in (btn_review, btn_rescore, btn_purge, btn_delete, btn_refresh):
            actions.addWidget(b)
        root.addLayout(actions)

        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.rejected.connect(self.reject)
        root.addWidget(close_box)
        self.refresh()

    def _selected_id(self) -> str | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.text() if item else None

    def refresh(self) -> None:
        sessions = self.store.list_sessions()
        self.table.setRowCount(len(sessions))
        for r, s in enumerate(sessions):
            mb = round(float(s.get("media_bytes") or 0) / (1024 * 1024), 1)
            score = s.get("interview_score")
            vals = [
                str(s["id"]),
                str(s.get("candidate_name") or ""),
                str(s.get("state") or ""),
                str(s.get("answer_count") or 0),
                f"{score:.2f}" if isinstance(score, (int, float)) else "—",
                f"{mb:.1f}",
            ]
            for c, val in enumerate(vals):
                self.table.setItem(r, c, QTableWidgetItem(val))

    def _open_review(self) -> None:
        sid = self._selected_id()
        if not sid:
            return
        subprocess.Popen(
            [sys.executable, "-m", "interview_companion", "review", sid],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _rescore(self) -> None:
        sid = self._selected_id()
        if not sid:
            return
        subprocess.Popen(
            [sys.executable, "-m", "interview_companion", "rescore", sid],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        QMessageBox.information(self, "Re-scoring Started", f"Queued '{sid}' for re-scoring.")

    def _delete_media(self) -> None:
        sid = self._selected_id()
        if not sid:
            return
        freed = self.store.delete_media(sid)
        QMessageBox.information(
            self,
            "Media Deleted",
            f"Removed raw media for '{sid}' ({freed / (1024 * 1024):.1f} MB).",
        )
        self.refresh()

    def _delete_session(self) -> None:
        sid = self._selected_id()
        if not sid:
            return
        reply = QMessageBox.question(
            self,
            "Delete Session?",
            f"Permanently delete '{sid}' (media, transcript, results, and index entry)?",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.store.delete_session(sid)
            self.refresh()
