"""Unit tests for calibration agreement statistics (FR-31, AT-10)."""

from __future__ import annotations

from interview_companion.models import AnswerScoreRecord
from interview_companion.review.calibration import compute_calibration_stats


def test_calibration_stats_exact() -> None:
    records = [
        AnswerScoreRecord(exchange_id=1, answer_score=2.0, human_score=2.0),
        AnswerScoreRecord(exchange_id=2, answer_score=3.0, human_score=3.5),
        AnswerScoreRecord(exchange_id=3, answer_score=4.5, human_score=4.0),
        AnswerScoreRecord(exchange_id=4, answer_score=1.5, human_score=3.0),
    ]
    stats = compute_calibration_stats(records)
    assert stats.count == 4
    assert stats.mae == 0.625
    assert stats.within_one_pct == 75.0
    assert stats.pearson_r is not None and stats.pearson_r > 0.7
    assert stats.spearman_r is not None and stats.spearman_r > 0.7


def test_calibration_empty() -> None:
    stats = compute_calibration_stats([])
    assert stats.count == 0
    assert stats.mae is None
