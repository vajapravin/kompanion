"""Unit tests for mixed-audio 2-speaker diarisation helpers (FR-15)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

from interview_companion.models import Word
from interview_companion.pipeline.diarize import (
    apply_cluster_labels,
    cluster_two_speakers,
    export_sample_clip,
    group_word_segments,
    map_clusters_to_roles,
)


def test_cluster_two_speakers_separates_orthogonal_embeddings() -> None:
    embs = np.array(
        [
            [1.0, 0.0, 0.0],
            [0.95, 0.05, 0.0],
            [0.0, 1.0, 0.0],
            [0.05, 0.95, 0.0],
        ],
        dtype=np.float32,
    )
    labels = cluster_two_speakers(embs)
    assert labels[0] == labels[1]
    assert labels[2] == labels[3]
    assert labels[0] != labels[2]


def test_group_map_and_export_sample_clip(tmp_path: Path) -> None:
    words = [
        Word(text="Tell", start=0.0, end=0.3),
        Word(text="me", start=0.35, end=0.6),
        Word(text="Sure", start=2.5, end=2.9),
        Word(text="here", start=2.95, end=3.3),
    ]
    groups = group_word_segments(words, pause_split_s=1.0)
    assert len(groups) == 2

    _tagged, clusters = apply_cluster_labels(groups, [0, 1])
    assert [c.cluster_id for c in clusters] == ["SPEAKER_0", "SPEAKER_1"]
    assert clusters[0].sample_text == "Tell me"

    mapped = map_clusters_to_roles(groups, [0, 1], candidate_cluster="SPEAKER_1")
    assert [w.speaker for w in mapped] == ["interviewer", "interviewer", "candidate", "candidate"]

    audio = np.zeros(16000 * 4, dtype=np.float32)
    clip_path = export_sample_clip(audio, clusters[1], tmp_path / "cand_clip.wav")
    assert clip_path.exists()
    data, sr = sf.read(str(clip_path))
    assert sr == 16000
    assert len(data) > 0
