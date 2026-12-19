"""Unit tests for Phase 4 optional voice enrolment and global hotkey manager (FR-05, FR-16)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from interview_companion.pipeline.enrolment import (
    load_enrolment_embedding,
    match_candidate_cluster,
    save_enrolment_embedding,
)
from interview_companion.ui.hotkeys import GlobalHotkeyManager


def test_enrolment_save_load_and_match(tmp_path: Path) -> None:
    emb = np.array([3.0, 4.0, 0.0], dtype=np.float32)
    path = save_enrolment_embedding(emb, tmp_path / "voice.npy")
    loaded = load_enrolment_embedding(path)
    assert np.isclose(np.linalg.norm(loaded), 1.0)

    centroids = {
        "SPEAKER_0": np.array([0.0, 0.0, 1.0], dtype=np.float32),
        "SPEAKER_1": np.array([0.6, 0.8, 0.0], dtype=np.float32),
    }
    assert match_candidate_cluster(loaded, centroids) == "SPEAKER_1"
    assert match_candidate_cluster(loaded, {"SPEAKER_0": np.array([-1.0, 0.0, 0.0])}) is None
    assert match_candidate_cluster(loaded, {}) is None


def test_hotkey_manager_graceful_fallback() -> None:
    mgr = GlobalHotkeyManager(record_hotkey="<ctrl>+<alt>+r", on_record=lambda: None)
    # Without pynput installed or Accessibility granted, start() must not crash.
    ok = mgr.start()
    assert isinstance(ok, bool)
    assert mgr.status_message
    mgr.stop()
    assert mgr.active is False
