"""Headless Qt smoke tests for overlay state styles, control bar, and consent gate (FR-04, FR-07, FR-37, NFR-14)."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_format_elapsed() -> None:
    from interview_companion.ui.control_bar import format_elapsed

    assert format_elapsed(0) == "00:00"
    assert format_elapsed(65) == "01:05"
    assert format_elapsed(3661) == "01:01:01"


def test_overlay_control_bar_and_consent_offscreen() -> None:
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    QtCore = pytest.importorskip("PySide6.QtCore")

    from interview_companion.config import AppConfig
    from interview_companion.ui.consent_dialog import ConsentDialog
    from interview_companion.ui.control_bar import ControlBar
    from interview_companion.ui.overlay import BorderOverlay

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    geo = QtCore.QRect(0, 0, 1280, 720)
    overlay = BorderOverlay(geo, AppConfig())
    bar = ControlBar(geo)

    # Accessible line style check (NFR-14)
    overlay.set_state("recording")
    assert overlay._pen_for_state().style() == QtCore.Qt.PenStyle.SolidLine
    overlay.set_state("paused")
    assert overlay._pen_for_state().style() == QtCore.Qt.PenStyle.DashLine

    # Control bar state transitions (FR-04, FR-06)
    bar.set_recording_state("recording")
    assert not bar.btn_record.isEnabled()
    assert bar.btn_pause.isEnabled()
    assert bar.btn_stop.isEnabled()
    bar.set_recording_state("paused")
    assert bar.btn_pause.text() == "Resume"
    bar.update_status(125.0, 0.5, 0.25)
    assert bar.timer_label.text() == "02:05"
    assert bar.mic_meter.value() == 50
    bar.set_recording_state("ready")
    assert bar.btn_record.isEnabled()

    # Collapsible handle (FR-03)
    assert not bar.is_collapsed
    bar.toggle_collapsed()
    assert bar.is_collapsed
    bar.toggle_collapsed()
    assert not bar.is_collapsed

    # Consent gate requires explicit checkbox (FR-37)
    consent = ConsentDialog(default_candidate="Pravin")
    ok_btn = consent.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
    assert not ok_btn.isEnabled()
    consent.checkbox.setChecked(True)
    assert ok_btn.isEnabled()
    assert consent.candidate_name == "Pravin"

    overlay.close()
    bar.close()
    app.processEvents()
