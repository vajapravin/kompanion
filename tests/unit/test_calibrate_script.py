"""Unit test for Gate 3 calibration evaluation helper (AT-10)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from interview_companion.models import AnswerScoreRecord


def _load_calibrate():
    path = Path(__file__).parents[2] / "scripts" / "calibrate.py"
    spec = importlib.util.spec_from_file_location("calibrate", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_evaluate_gate3_pass_and_fail() -> None:
    mod = _load_calibrate()
    passing = [
        AnswerScoreRecord(exchange_id=i, answer_score=3.5, human_score=4.0) for i in range(1, 31)
    ]
    res_pass = mod.evaluate_gate3(passing)
    assert res_pass["count"] == 30
    assert res_pass["mae"] == 0.5
    assert res_pass["within_one_pct"] == 100.0
    assert res_pass["gate3_passed"] is True

    too_small = passing[:10]
    assert mod.evaluate_gate3(too_small)["gate3_passed"] is False

    high_err = [
        AnswerScoreRecord(exchange_id=i, answer_score=1.0, human_score=4.0) for i in range(1, 31)
    ]
    assert mod.evaluate_gate3(high_err)["gate3_passed"] is False
