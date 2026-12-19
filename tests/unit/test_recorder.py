"""Unit tests for segmented recorder helpers (FR-02 crop fallback, FR-11 rotation, NFR-05 disk)."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from interview_companion.capture.recorder import (
    _WavSegmentWriter,
    build_video_filter,
    check_free_disk_gb,
    finalize_session_media,
    list_segment_files,
)


def test_build_video_filter_with_and_without_crop() -> None:
    assert build_video_filter(1280, 720, 0) == "scale=1280:720"
    assert build_video_filter(1280, 720, 6) == "crop=iw-12:ih-12:6:6,scale=1280:720"


def test_wav_segment_rotation_and_finalize(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    writer = _WavSegmentWriter(media_dir, "mic", segment_seconds=0.5, sample_rate=16000)
    chunk = np.zeros(8000, dtype=np.int16)  # 0.5s per chunk
    writer.write(chunk)
    writer.write(chunk)
    writer.close()

    segs = list_segment_files(media_dir, "mic", ".wav")
    assert [p.name for p in segs] == ["mic_0001.wav", "mic_0002.wav"]

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    outputs = finalize_session_media(media_dir)
    assert outputs["mic"] is not None and outputs["mic"].exists()
    data, sr = sf.read(str(outputs["mic"]), dtype="int16")
    assert sr == 16000
    assert len(data) == 16000


def test_check_free_disk_gb(tmp_path: Path) -> None:
    assert check_free_disk_gb(tmp_path) > 0.0
