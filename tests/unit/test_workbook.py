"""Unit tests for Excel workbook adapter covering flat AND section-grouped layouts (FR-32, AT-12)."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from interview_companion.models import AnswerScoreRecord, DeliveryMetrics
from interview_companion.pipeline.workbook import (
    list_question_sheets,
    load_questions,
    write_scored_workbook,
)


def test_flat_workbook_read_write_preserves_formulas_and_validation(
    flat_workbook: Path, tmp_path: Path
) -> None:
    assert list_question_sheets(flat_workbook) == ["Interview", "Summary"]
    sheet, qs = load_questions(flat_workbook, "Interview")
    assert sheet == "Interview"
    assert [q.qid for q in qs] == ["1", "28", "29"]
    assert qs[1].key_points == [
        "stores keys and values of past tokens",
        "memory grows with context and batch",
        "GQA or PagedAttention",
    ]
    assert qs[0].question_type == "introduction"

    out_path = tmp_path / "scored_flat.xlsx"
    rec = AnswerScoreRecord(
        exchange_id=1,
        qid="28",
        section="Intermediate",
        answer_score=3.6,
        workbook_score=4,
        metrics=DeliveryMetrics(words=100, wpm=140.0, fillers=1, numbers_mentioned=2),
        covered_key_points=["stores keys and values of past tokens"],
        missed_key_points=["GQA or PagedAttention"],
        strengths=["Clear core concept"],
        improvements=["Add GQA"],
        follow_up_question="How does PagedAttention help?",
    )
    write_scored_workbook(flat_workbook, out_path, [rec], sheet_name="Interview")

    wb = openpyxl.load_workbook(out_path, keep_vba=False)
    ws = wb["Interview"]
    assert ws["G3"].value == 4
    assert "Clear core concept" in ws["I3"].value
    assert "AI weighted score: 3.60/5" in ws["H3"].value
    # Untouched rows & sheets & formulas preserved
    assert ws["G2"].value is None
    assert wb["Summary"]["B1"].value == "=AVERAGE(Interview!G2:G4)"
    assert len(ws.data_validations.dataValidation) == 1
    wb.close()

    # Original workbook untouched
    orig = openpyxl.load_workbook(flat_workbook, keep_vba=False)
    assert orig["Interview"]["G3"].value is None
    orig.close()


def test_grouped_workbook_mirrors_real_question_bank(
    grouped_workbook: Path, tmp_path: Path
) -> None:
    sheets = list_question_sheets(grouped_workbook)
    assert "Planning" not in sheets
    assert "Anthropic Interview" in sheets

    resolved, qs = load_questions(grouped_workbook)
    assert resolved == "Anthropic Interview"
    assert [q.qid for q in qs] == ["Introduction#1", "Beginner#1", "Intermediate#6"]
    assert qs[0].question_type == "introduction"
    assert qs[2].author == "Pravin"

    out_path = tmp_path / "scored_grouped.xlsx"
    rec = AnswerScoreRecord(
        exchange_id=1,
        qid="Intermediate#6",
        section="Intermediate",
        answer_score=4.2,
        workbook_score=4,
        strengths=["Great formula"],
    )
    write_scored_workbook(grouped_workbook, out_path, [rec])

    wb = openpyxl.load_workbook(out_path, keep_vba=False)
    ws = wb["Anthropic Interview"]
    assert ws["D1"].value == "Score (1-5)"
    assert ws["E1"].value == "Answer notes"
    assert ws["F1"].value == "Feedback / follow-up"
    assert ws["D8"].value == 4
    assert "Great formula" in ws["F8"].value
    # Planning & OpenAI sheets untouched
    assert wb["Planning"]["A1"].value == "What covered in interview."
    assert wb["OpenAI Interview"]["C1"].value == "Question"
    wb.close()


def test_workbook_security_guards(flat_workbook: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Refusing to overwrite"):
        write_scored_workbook(flat_workbook, flat_workbook, [])

    bad = tmp_path / "macro.xlsm"
    bad.write_bytes(b"fake")
    with pytest.raises(ValueError, match="Only .xlsx"):
        load_questions(bad)
