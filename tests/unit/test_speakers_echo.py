"""Unit tests for speaker track labelling and echo suppression (FR-14, AT-06)."""

from __future__ import annotations

import numpy as np

from interview_companion.models import Word
from interview_companion.pipeline.speakers import (
    assign_track_roles,
    group_into_utterances,
    merge_and_sort_words,
    suppress_echo_duplicates,
)


def test_assign_track_roles_and_echo_suppression() -> None:
    sr = 16000
    # Louder on system track -> keep system copy, drop mic echo
    sys_audio = np.full(sr * 2, 0.4, dtype=np.float32)
    mic_audio = np.full(sr * 2, 0.02, dtype=np.float32)

    sys_words = [
        Word(text="Explain", start=0.1, end=0.5, track="system"),
        Word(text="LoRA", start=0.55, end=0.9, track="system"),
    ]
    mic_words = [
        Word(text="Explain", start=0.15, end=0.52, track="mic"),
        Word(text="LoRA", start=0.60, end=0.95, track="mic"),
    ]
    kept_mic, kept_sys, dropped = suppress_echo_duplicates(
        mic_words, sys_words, mic_audio=mic_audio, system_audio=sys_audio, sample_rate=sr
    )
    assert dropped == 2
    assert len(kept_mic) == 0
    assert len(kept_sys) == 2

    merged = merge_and_sort_words(kept_mic, kept_sys)
    labelled = assign_track_roles(merged, candidate_track="mic")
    assert all(w.speaker == "interviewer" for w in labelled)

    utts = group_into_utterances(labelled)
    assert len(utts) == 1
    assert utts[0]["text"] == "Explain LoRA"


def test_mixed_mode_keeps_unknown_role() -> None:
    words = [Word(text="hello", start=0.0, end=0.4, track="mixed")]
    labelled = assign_track_roles(words, candidate_track="mixed")
    assert labelled[0].speaker == "unknown"
