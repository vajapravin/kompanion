"""Local delivery metrics computed strictly from word timestamps and text (FR-28).

These metrics inform the user in the report/review UI and do NOT modify the rubric score in v1.
"""

from __future__ import annotations

import re

from interview_companion.models import DeliveryMetrics, Word

SINGLE_FILLERS = {"um", "uh", "erm", "ah", "hmm", "like", "basically", "actually", "literally"}
MULTI_FILLERS = ("you know", "i mean", "sort of", "kind of")
_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?%?[kKmMbBxX]?\b")
_WORD_RE = re.compile(r"[a-zA-Z0-9']+")


def count_fillers(text: str) -> int:
    low = text.lower()
    total = 0
    for phrase in MULTI_FILLERS:
        total += len(re.findall(rf"\b{re.escape(phrase)}\b", low))
    tokens = _WORD_RE.findall(low)
    for tok in tokens:
        if tok in SINGLE_FILLERS:
            total += 1
    return total


def count_numbers(text: str) -> int:
    return len(_NUMBER_RE.findall(text))


def compute_delivery_metrics(
    answer_text: str,
    answer_words: list[Word] | None = None,
    *,
    duration_s: float | None = None,
    suggested_time_min: float | None = None,
) -> DeliveryMetrics:
    tokens = _WORD_RE.findall(answer_text)
    word_count = len(tokens)
    fillers = count_fillers(answer_text)
    numbers = count_numbers(answer_text)

    longest_pause = 0.0
    computed_dur = duration_s
    if answer_words:
        ordered = sorted(answer_words, key=lambda w: (w.start, w.end))
        if computed_dur is None:
            computed_dur = max(0.0, ordered[-1].end - ordered[0].start)
        for prev, curr in zip(ordered, ordered[1:], strict=False):
            gap = max(0.0, curr.start - prev.end)
            if gap > longest_pause:
                longest_pause = gap

    dur = max(computed_dur or 0.0, 0.0)
    wpm = (word_count / (dur / 60.0)) if dur > 0.0 else 0.0
    filler_rate = (fillers / (dur / 60.0)) if dur > 0.0 else 0.0

    suggested_s = (suggested_time_min * 60.0) if suggested_time_min else None
    time_ratio = (dur / suggested_s) if (suggested_s and suggested_s > 0.0) else None

    return DeliveryMetrics(
        words=word_count,
        duration_s=round(dur, 2),
        wpm=round(wpm, 1),
        fillers=fillers,
        filler_rate_per_min=round(filler_rate, 2),
        longest_pause_s=round(longest_pause, 2),
        numbers_mentioned=numbers,
        suggested_time_s=round(suggested_s, 1) if suggested_s is not None else None,
        time_vs_suggested=round(time_ratio, 2) if time_ratio is not None else None,
    )
