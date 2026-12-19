"""Local Whisper transcription via faster-whisper with FFmpeg PCM decoding (FR-17, FR-18, FR-19).

Decodes audio via FFmpeg to 16 kHz mono float32 WAV before passing a numpy array to
faster-whisper, avoiding the PyAV 19.x `metadata_errors` incompatibility caught in Phase 0.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import numpy as np
import soundfile as sf

from interview_companion.models import Word

SAMPLE_RATE = 16_000


def decode_to_16k_mono(audio_path: Path) -> np.ndarray:
    """Decode any FFmpeg-readable audio/video file to 16 kHz mono float32 numpy array."""
    if not audio_path.exists():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    # Fast path if already 16 kHz mono WAV
    if audio_path.suffix.lower() == ".wav":
        try:
            info = sf.info(str(audio_path))
            if info.samplerate == SAMPLE_RATE and info.channels == 1:
                data, _ = sf.read(str(audio_path), dtype="float32")
                return data
        except Exception:
            pass

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            "ffmpeg is required to decode non-16kHz audio files. Install via Homebrew/winget."
        )

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(audio_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                str(SAMPLE_RATE),
                "-f",
                "wav",
                str(tmp_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        data, _ = sf.read(str(tmp_path), dtype="float32")
        return data
    finally:
        tmp_path.unlink(missing_ok=True)


def concat_wav_segments(segment_paths: list[Path], out_path: Path) -> Path:
    """Concatenate ordered audio segments into a single 16 kHz mono WAV."""
    arrays = [decode_to_16k_mono(p) for p in segment_paths if p.exists()]
    if not arrays:
        raise ValueError("No valid audio segments to concatenate.")
    merged = np.concatenate(arrays, axis=0)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), merged, SAMPLE_RATE, subtype="PCM_16")
    return out_path


def transcribe_audio(
    audio_path: Path,
    *,
    track: Literal["mic", "system", "mixed"] = "mixed",
    model_size: str = "small",
    device: str = "cpu",
    compute_type: str = "int8",
    language: str = "en",
    custom_vocabulary: str = "",
    vad_filter: bool = True,
    progress_cb: Callable[[float, str], None] | None = None,
) -> list[Word]:
    """Transcribe a single audio file locally with word timestamps and VAD."""
    from faster_whisper import WhisperModel

    audio = decode_to_16k_mono(audio_path)
    duration_s = max(len(audio) / SAMPLE_RATE, 0.001)

    if progress_cb:
        progress_cb(0.0, f"Loading faster-whisper model '{model_size}' ({device}/{compute_type})")
    model = WhisperModel(model_size, device=device, compute_type=compute_type)

    segments, _info = model.transcribe(
        audio,
        language=language,
        vad_filter=vad_filter,
        word_timestamps=True,
        initial_prompt=custom_vocabulary.strip() or None,
    )

    words: list[Word] = []
    for seg in segments:
        if progress_cb:
            progress_cb(min(float(seg.end) / duration_s, 1.0), seg.text.strip()[:80])
        if seg.words:
            for w in seg.words:
                cleaned = w.word.strip()
                if not cleaned:
                    continue
                words.append(
                    Word(
                        text=cleaned,
                        start=max(0.0, float(w.start)),
                        end=max(float(w.start), float(w.end)),
                        speaker="unknown",
                        confidence=min(1.0, max(0.0, float(getattr(w, "probability", 1.0)))),
                        track=track,
                    )
                )
        else:
            # Fallback if word timestamps are absent for a short segment
            tokens = seg.text.strip().split()
            if tokens:
                step = max(float(seg.end) - float(seg.start), 0.01) / len(tokens)
                for i, tok in enumerate(tokens):
                    st = float(seg.start) + i * step
                    words.append(
                        Word(
                            text=tok,
                            start=max(0.0, st),
                            end=max(st, st + step),
                            speaker="unknown",
                            confidence=1.0,
                            track=track,
                        )
                    )

    if progress_cb:
        progress_cb(1.0, f"Transcribed {len(words)} words from {track}")
    return words
