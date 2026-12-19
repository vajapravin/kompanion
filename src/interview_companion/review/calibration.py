"""Human-vs-AI score agreement statistics (FR-31, AT-10)."""

from __future__ import annotations

import math

from interview_companion.models import AnswerScoreRecord, CalibrationStats


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0.0 or dy == 0.0:
        return None
    return round(num / (dx * dy), 3)


def _ranks(values: list[float]) -> list[float]:
    indexed = sorted(enumerate(values), key=lambda p: p[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def compute_calibration_stats(records: list[AnswerScoreRecord]) -> CalibrationStats:
    pairs = [
        (r.answer_score, r.human_score)
        for r in records
        if r.answer_score is not None and r.human_score is not None
    ]
    if not pairs:
        return CalibrationStats()

    ai_scores = [p[0] for p in pairs]
    human_scores = [p[1] for p in pairs]
    diffs = [abs(a - h) for a, h in pairs]
    mae = sum(diffs) / len(diffs)
    within_one = sum(1 for d in diffs if d <= 1.0) / len(diffs) * 100.0
    return CalibrationStats(
        count=len(pairs),
        mae=round(mae, 3),
        within_one_pct=round(within_one, 1),
        pearson_r=_pearson(ai_scores, human_scores),
        spearman_r=_pearson(_ranks(ai_scores), _ranks(human_scores)),
    )
