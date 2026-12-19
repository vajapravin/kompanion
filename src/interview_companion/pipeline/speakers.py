"""Speaker role assignment, echo duplicate suppression, and utterance grouping (FR-14, AT-06)."""

from __future__ import annotations

import re
from typing import Literal

import numpy as np

from interview_companion.models import SpeakerRole, Word

_NORM_RE = re.compile(r"[^a-z0-9]+")


def _norm_token(text: str) -> str:
    return _NORM_RE.sub("", text.lower())


def assign_track_roles(
    words: list[Word],
    candidate_track: Literal["mic", "system", "mixed"],
) -> list[Word]:
    """Label each word as interviewer/candidate based on its source audio track (FR-14)."""
    labelled: list[Word] = []
    for w in words:
        role: SpeakerRole
        if candidate_track == "mixed" or w.track not in ("mic", "system"):
            role = "unknown"
        elif w.track == candidate_track:
            role = "candidate"
        else:
            role = "interviewer"
        labelled.append(w.model_copy(update={"speaker": role}))
    return labelled


def window_rms(audio: np.ndarray, sample_rate: int, start_s: float, end_s: float) -> float:
    """Compute RMS loudness over [start_s, end_s] in mono float32 audio."""
    i0 = max(0, int(start_s * sample_rate))
    i1 = min(len(audio), max(i0 + 1, int(end_s * sample_rate)))
    if i0 >= len(audio) or i1 <= i0:
        return 0.0
    segment = audio[i0:i1].astype(np.float32)
    return float(np.sqrt(np.mean(segment * segment)))


def suppress_echo_duplicates(
    mic_words: list[Word],
    system_words: list[Word],
    *,
    mic_audio: np.ndarray | None = None,
    system_audio: np.ndarray | None = None,
    sample_rate: int = 16_000,
    time_tolerance_s: float = 0.65,
) -> tuple[list[Word], list[Word], int]:
    """Remove echoed duplicate words appearing on both tracks near the same timestamp.

    When both tracks contain the same normalized word within `time_tolerance_s`, keep the copy
    from the louder track (using RMS audio energy when supplied, else confidence).
    """
    drop_mic: set[int] = set()
    drop_sys: set[int] = set()

    for i, mw in enumerate(mic_words):
        mnorm = _norm_token(mw.text)
        if not mnorm:
            continue
        for j, sw in enumerate(system_words):
            if j in drop_sys:
                continue
            if abs(mw.start - sw.start) > time_tolerance_s:
                if sw.start > mw.start + time_tolerance_s:
                    break
                continue
            if _norm_token(sw.text) != mnorm:
                continue

            if mic_audio is not None and system_audio is not None:
                m_loud = window_rms(mic_audio, sample_rate, mw.start, mw.end)
                s_loud = window_rms(system_audio, sample_rate, sw.start, sw.end)
            else:
                m_loud = mw.confidence
                s_loud = sw.confidence

            if m_loud >= s_loud:
                drop_sys.add(j)
            else:
                drop_mic.add(i)
                break

    kept_mic = [w for idx, w in enumerate(mic_words) if idx not in drop_mic]
    kept_sys = [w for idx, w in enumerate(system_words) if idx not in drop_sys]
    return kept_mic, kept_sys, len(drop_mic) + len(drop_sys)


def merge_and_sort_words(mic_words: list[Word], system_words: list[Word]) -> list[Word]:
    return sorted([*mic_words, *system_words], key=lambda w: (w.start, w.end))


def group_into_utterances(
    words: list[Word], *, pause_split_s: float = 1.5
) -> list[dict[str, object]]:
    """Group consecutive words from the same speaker into readable numbered transcript lines."""
    if not words:
        return []
    ordered = sorted(words, key=lambda w: (w.start, w.end))
    utterances: list[dict[str, object]] = []
    cur: list[Word] = [ordered[0]]

    for w in ordered[1:]:
        prev = cur[-1]
        same_speaker = w.speaker == prev.speaker
        gap = w.start - prev.end
        if same_speaker and gap <= pause_split_s:
            cur.append(w)
        else:
            utterances.append(
                {
                    "line": len(utterances),
                    "speaker": cur[0].speaker,
                    "start": cur[0].start,
                    "end": cur[-1].end,
                    "text": " ".join(x.text for x in cur),
                }
            )
            cur = [w]

    utterances.append(
        {
            "line": len(utterances),
            "speaker": cur[0].speaker,
            "start": cur[0].start,
            "end": cur[-1].end,
            "text": " ".join(x.text for x in cur),
        }
    )
    return utterances
