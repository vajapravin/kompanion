"""Excel (.xlsx) question-bank reader & non-destructive writer (FR-32, AT-12).

Supports BOTH workbook layouts discovered in Phase 0:
  1. Flat table layout (PDF Section 9): header row containing `Q#` and `Question`,
     optional `Section`, `Topic`, `Key points for a good answer`, `Suggested time (min)`,
     `Score (1-5)`, `Answer notes`, `Feedback / follow-up`.
  2. Section-grouped layout (real `AIML Mock Interview Question Bank.xlsx`): inline section
     header rows (`Introduction`, `Beginner`, `Intermediate`, `Challenging`) with question
     numbers restarting at 1 per section, column A=number, B=`Created by`, C=`Question`.
     Output columns (`Score (1-5)`, `Answer notes`, `Feedback / follow-up`) are appended
     in columns D-F if absent when writing `scored_workbook.xlsx`.

Security: accepts `.xlsx` only, loads with `keep_vba=False` (no macro execution),
and writes exclusively to a copy so the source workbook is never modified.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.worksheet.worksheet import Worksheet

from interview_companion.models import AnswerScoreRecord, QuestionItem, QuestionType

_NON_QUESTION_SHEETS = {"planning", "calendar"}
_SECTION_KEYWORDS = {
    "introduction",
    "beginner",
    "intermediate",
    "challenging",
    "advanced",
    "general",
}
_KEY_POINT_ALIASES = ("key points for a good answer", "key points")
_SUGGESTED_TIME_ALIASES = ("suggested time (min)", "suggested time")
_SCORE_ALIASES = ("score (1-5)", "score")
_NOTES_ALIASES = ("answer notes", "notes")
_FEEDBACK_ALIASES = ("feedback / follow-up", "feedback")


def _norm_header(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _infer_question_type(section: str, question: str) -> QuestionType:
    sec = section.lower()
    ql = question.lower()
    if "intro" in sec or "introduce yourself" in ql:
        return "introduction"
    if any(k in sec for k in ("behav", "leadership")):
        return "behavioural" if "behav" in sec else "leadership"
    if any(
        k in ql
        for k in (
            "tell me about a time",
            "walk me through one ai/ml project you led",
            "why do you want to join",
            "first 90 days",
            "deadline is tomorrow",
            "how do you decide, communicate and take ownership",
        )
    ):
        return "behavioural"
    return "technical"


def _parse_key_points(raw: Any) -> list[str]:
    if not raw:
        return []
    text = str(raw).strip()
    if not text:
        return []
    parts = re.split(r"[\n;•]+", text)
    return [p.strip(" -\t") for p in parts if p.strip(" -\t")]


def _validate_xlsx(path: Path) -> None:
    if path.suffix.lower() != ".xlsx":
        raise ValueError(f"Only .xlsx workbooks are accepted (got {path.suffix!r}).")
    if not path.exists():
        raise FileNotFoundError(f"Workbook not found: {path}")


def _find_flat_header_row(ws: Worksheet) -> tuple[int, dict[str, int]] | None:
    """Locate a flat-table header row containing both `Q#` and `Question`."""
    for row_idx in range(1, min(ws.max_row + 1, 25)):
        headers: dict[str, int] = {}
        for col_idx in range(1, min(ws.max_column + 1, 30)):
            val = _norm_header(ws.cell(row=row_idx, column=col_idx).value)
            if val:
                headers[val] = col_idx
        has_qnum = any(k in headers for k in ("q#", "q #", "qid", "id"))
        has_q = "question" in headers
        if has_qnum and has_q:
            return row_idx, headers
    return None


def _col_by_alias(headers: dict[str, int], aliases: tuple[str, ...]) -> int | None:
    for alias in aliases:
        if alias in headers:
            return headers[alias]
    return None


def list_question_sheets(path: Path) -> list[str]:
    _validate_xlsx(path)
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_vba=False)
    try:
        return [name for name in wb.sheetnames if name.strip().lower() not in _NON_QUESTION_SHEETS]
    finally:
        wb.close()


def _detect_sheet_name(wb: openpyxl.Workbook, requested: str | None) -> str:
    if requested:
        if requested not in wb.sheetnames:
            raise ValueError(f"Sheet {requested!r} not found. Available: {wb.sheetnames}")
        return requested
    # Prefer the first non-planning sheet that actually contains question text
    for name in wb.sheetnames:
        if name.strip().lower() in _NON_QUESTION_SHEETS:
            continue
        ws = wb[name]
        items = _read_sheet_questions(ws, name)
        if items:
            return name
    for name in wb.sheetnames:
        if name.strip().lower() not in _NON_QUESTION_SHEETS:
            return name
    return wb.sheetnames[0]


def _parse_int_id(value: Any) -> int | None:
    """Parse integer IDs stored as int, whole float (e.g. 1.0 from Google Sheets), or numeric str."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    try:
        num = float(text)
        if num.is_integer():
            return int(num)
    except ValueError:
        pass
    return None


def _read_flat_sheet(
    ws: Worksheet, sheet_name: str, header_row: int, headers: dict[str, int]
) -> list[QuestionItem]:
    col_qid = _col_by_alias(headers, ("q#", "q #", "qid", "id"))
    col_q = headers["question"]
    col_sec = headers.get("section")
    col_topic = headers.get("topic")
    col_author = _col_by_alias(headers, ("created by", "author"))
    col_kp = _col_by_alias(headers, _KEY_POINT_ALIASES)
    col_time = _col_by_alias(headers, _SUGGESTED_TIME_ALIASES)

    items: list[QuestionItem] = []
    for r in range(header_row + 1, ws.max_row + 1):
        q_val = ws.cell(row=r, column=col_q).value
        qid_val = ws.cell(row=r, column=col_qid).value if col_qid else None
        if q_val is None or str(q_val).strip() == "":
            continue
        local_num = _parse_int_id(qid_val)
        qid_str = (
            str(local_num)
            if local_num is not None
            else (str(qid_val).strip() if qid_val is not None else str(len(items) + 1))
        )
        section = (
            str(ws.cell(row=r, column=col_sec).value or "General").strip() if col_sec else "General"
        )
        topic = str(ws.cell(row=r, column=col_topic).value or "").strip() if col_topic else ""
        author = str(ws.cell(row=r, column=col_author).value or "").strip() if col_author else ""
        kp = _parse_key_points(ws.cell(row=r, column=col_kp).value) if col_kp else []
        raw_time = ws.cell(row=r, column=col_time).value if col_time else None
        try:
            suggested_min = float(raw_time) if raw_time not in (None, "") else None
        except (TypeError, ValueError):
            suggested_min = None

        question_text = str(q_val).strip()
        items.append(
            QuestionItem(
                qid=qid_str,
                local_num=local_num,
                row_index=r,
                sheet_name=sheet_name,
                section=section,
                topic=topic,
                author=author,
                question=question_text,
                key_points=kp,
                suggested_time_min=suggested_min,
                question_type=_infer_question_type(section, question_text),
            )
        )
    return items


def _read_grouped_sheet(ws: Worksheet, sheet_name: str) -> list[QuestionItem]:
    """Parse section-grouped layout (`Introduction`, `Beginner`, `Intermediate`, `Challenging`)."""
    items: list[QuestionItem] = []
    current_section = "General"
    for r in range(1, ws.max_row + 1):
        a_val = ws.cell(row=r, column=1).value
        b_val = ws.cell(row=r, column=2).value
        c_val = ws.cell(row=r, column=3).value

        if a_val is None:
            continue
        a_str = str(a_val).strip()
        if not a_str:
            continue

        # Detect inline section header row (non-numeric text in column A)
        local_num = _parse_int_id(a_val)
        if local_num is None:
            norm_a = a_str.lower()
            if norm_a in _SECTION_KEYWORDS or (c_val is None or _norm_header(c_val) == "question"):
                current_section = a_str
            continue

        if c_val is None or str(c_val).strip() == "":
            continue
        question_text = str(c_val).strip()
        author = str(b_val).strip() if b_val is not None else ""
        items.append(
            QuestionItem(
                qid=f"{current_section}#{local_num}",
                local_num=local_num,
                row_index=r,
                sheet_name=sheet_name,
                section=current_section,
                topic="",
                author=author,
                question=question_text,
                key_points=[],
                suggested_time_min=None,
                question_type=_infer_question_type(current_section, question_text),
            )
        )
    return items


def _read_sheet_questions(ws: Worksheet, sheet_name: str) -> list[QuestionItem]:
    flat = _find_flat_header_row(ws)
    if flat is not None:
        return _read_flat_sheet(ws, sheet_name, flat[0], flat[1])
    return _read_grouped_sheet(ws, sheet_name)


def load_questions(path: Path, sheet_name: str | None = None) -> tuple[str, list[QuestionItem]]:
    """Read questions from an `.xlsx` workbook, returning `(resolved_sheet_name, questions)`."""
    _validate_xlsx(path)
    wb = openpyxl.load_workbook(path, data_only=True, keep_vba=False)
    try:
        resolved = _detect_sheet_name(wb, sheet_name)
        return resolved, _read_sheet_questions(wb[resolved], resolved)
    finally:
        wb.close()


def _format_answer_notes(record: AnswerScoreRecord) -> str:
    lines: list[str] = []
    if record.answer_score is not None:
        lines.append(f"AI weighted score: {record.answer_score:.2f}/5")
    if record.metrics.words:
        lines.append(
            f"Delivery: {record.metrics.words} words, {record.metrics.wpm:.0f} wpm, "
            f"{record.metrics.fillers} fillers, {record.metrics.numbers_mentioned} numbers"
        )
    if record.covered_key_points:
        lines.append("Covered: " + "; ".join(record.covered_key_points))
    if record.missed_key_points:
        lines.append("Missed: " + "; ".join(record.missed_key_points))
    if record.injection_detected:
        lines.append(f"Flag: possible prompt injection ({record.injection_note})")
    return "\n".join(lines)


def _format_feedback(record: AnswerScoreRecord) -> str:
    parts: list[str] = []
    if record.strengths:
        parts.append("Strengths: " + "; ".join(record.strengths))
    if record.improvements:
        parts.append("Improve: " + "; ".join(record.improvements))
    if record.follow_up_question:
        parts.append(f"Follow-up: {record.follow_up_question}")
    return "\n".join(parts)


def write_scored_workbook(
    source_path: Path,
    output_path: Path,
    records: list[AnswerScoreRecord],
    *,
    sheet_name: str | None = None,
) -> Path:
    """Write Score (1-5), Answer notes, and Feedback into a COPY of the workbook (FR-32, AT-12)."""
    _validate_xlsx(source_path)
    if source_path.resolve() == output_path.resolve():
        raise ValueError("Refusing to overwrite the original workbook; output_path must be a copy.")

    # Load without data_only so formulas in all sheets remain completely intact.
    wb = openpyxl.load_workbook(source_path, keep_vba=False)
    try:
        resolved = _detect_sheet_name(wb, sheet_name)
        ws = wb[resolved]

        flat = _find_flat_header_row(ws)
        if flat is not None:
            header_row, headers = flat
            col_score = _col_by_alias(headers, _SCORE_ALIASES)
            col_notes = _col_by_alias(headers, _NOTES_ALIASES)
            col_fb = _col_by_alias(headers, _FEEDBACK_ALIASES)
            next_col = max(headers.values(), default=ws.max_column) + 1
            if col_score is None:
                col_score = next_col
                ws.cell(row=header_row, column=col_score, value="Score (1-5)")
                next_col += 1
            if col_notes is None:
                col_notes = next_col
                ws.cell(row=header_row, column=col_notes, value="Answer notes")
                next_col += 1
            if col_fb is None:
                col_fb = next_col
                ws.cell(row=header_row, column=col_fb, value="Feedback / follow-up")
            questions = _read_flat_sheet(ws, resolved, header_row, headers)
        else:
            # Section-grouped layout: put output column labels on row 1 (D1-F1) if blank
            col_score, col_notes, col_fb = 4, 5, 6
            if ws.cell(row=1, column=col_score).value is None:
                ws.cell(row=1, column=col_score, value="Score (1-5)")
            if ws.cell(row=1, column=col_notes).value is None:
                ws.cell(row=1, column=col_notes, value="Answer notes")
            if ws.cell(row=1, column=col_fb).value is None:
                ws.cell(row=1, column=col_fb, value="Feedback / follow-up")
            questions = _read_grouped_sheet(ws, resolved)

        by_qid: dict[str, QuestionItem] = {q.qid: q for q in questions}
        for rec in records:
            if not rec.qid or rec.qid not in by_qid:
                continue
            row_idx = by_qid[rec.qid].row_index
            if rec.workbook_score is not None:
                ws.cell(row=row_idx, column=col_score, value=int(rec.workbook_score))
            ws.cell(row=row_idx, column=col_notes, value=_format_answer_notes(rec))
            ws.cell(row=row_idx, column=col_fb, value=_format_feedback(rec))

        output_path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(output_path)
    finally:
        wb.close()
    return output_path
