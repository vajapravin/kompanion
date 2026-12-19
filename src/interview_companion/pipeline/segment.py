"""Q&A segmentation and semantic question-bank matching (FR-20, FR-21, FR-22)."""

from __future__ import annotations

import json

from rapidfuzz import fuzz

from interview_companion.models import Exchange, Marker, QuestionItem, Word
from interview_companion.pipeline.llm_client import (
    ToolUseClient,
    UsageLedger,
    call_tool_validated,
)
from interview_companion.pipeline.privacy import escape_xml_fence, scrub_pii
from interview_companion.pipeline.prompts import (
    SEGMENTATION_SYSTEM_PROMPT,
    SEGMENTATION_TOOL,
    RawSegmentationOutput,
)
from interview_companion.pipeline.speakers import group_into_utterances


def fuzzy_match_question(
    question_text: str,
    questions: list[QuestionItem],
    *,
    min_score: float = 58.0,
) -> QuestionItem | None:
    """Fast local fuzzy pre-match fallback (rapidfuzz token_set_ratio)."""
    if not question_text.strip() or not questions:
        return None
    best_item: QuestionItem | None = None
    best_score = 0.0
    for q in questions:
        score = max(
            fuzz.token_set_ratio(question_text, q.question),
            fuzz.partial_ratio(question_text, q.question) * 0.9,
        )
        if score > best_score:
            best_score = score
            best_item = q
    return best_item if best_score >= min_score else None


def segment_by_markers(
    words: list[Word],
    markers: list[Marker],
    questions: list[QuestionItem],
) -> list[Exchange]:
    """Split transcript deterministically using user question_mark timestamps (FR-22)."""
    qmarks = sorted(
        [m.session_time_s for m in markers if m.kind == "question_mark"],
    )
    if not qmarks or not words:
        return []

    ordered = sorted(words, key=lambda w: (w.start, w.end))
    end_limit = ordered[-1].end + 0.01
    boundaries = [*qmarks, end_limit]
    by_qid = {q.qid: q for q in questions}
    exchanges: list[Exchange] = []

    for idx in range(len(qmarks)):
        t_start = boundaries[idx]
        t_end = boundaries[idx + 1]
        chunk = [w for w in ordered if t_start <= w.start < t_end]
        if not chunk:
            continue
        interviewer_words = [w.text for w in chunk if w.speaker == "interviewer"]
        candidate_words = [w.text for w in chunk if w.speaker == "candidate"]

        # If speakers aren't separated, keep full chunk as answer text and first sentence as question
        if interviewer_words or candidate_words:
            q_text = " ".join(interviewer_words).strip()
            a_text = " ".join(candidate_words).strip()
        else:
            full = " ".join(w.text for w in chunk).strip()
            if "?" in full:
                head, tail = full.split("?", 1)
                q_text, a_text = (head.strip() + "?"), tail.strip()
            else:
                q_text, a_text = "", full

        matched = fuzzy_match_question(q_text, questions)
        matched_q = by_qid.get(matched.qid) if matched else None
        exchanges.append(
            Exchange(
                exchange_id=idx + 1,
                start=chunk[0].start,
                end=chunk[-1].end,
                question_text=q_text or (matched_q.question if matched_q else ""),
                answer_text=a_text,
                matched_qid=matched_q.qid if matched_q else None,
                section=matched_q.section if matched_q else "Unmatched",
                topic=matched_q.topic if matched_q else "",
                question_type=matched_q.question_type if matched_q else "technical",
                source="marker",
            )
        )
    return exchanges


def segment_transcript(
    words: list[Word],
    questions: list[QuestionItem],
    *,
    markers: list[Marker] | None = None,
    client: ToolUseClient | None = None,
    model: str = "claude-haiku-4-5-20251001",
    ledger: UsageLedger | None = None,
    scrub: bool = False,
    participant_names: list[str] | None = None,
    audit_hook=None,
) -> list[Exchange]:
    """Segment words into Q&A exchanges.

    Priority:
      1. If `question_mark` markers exist, they override automatic segmentation (FR-22).
      2. Otherwise, call Claude forced tool use with numbered transcript lines (FR-20, FR-21).
    """
    if not words:
        return []

    if markers and any(m.kind == "question_mark" for m in markers):
        return segment_by_markers(words, markers, questions)

    utterances = group_into_utterances(words)
    if not utterances:
        return []

    if client is None:
        raise ValueError("A Claude ToolUseClient is required for automatic segmentation.")

    lines_text = "\n".join(
        f"[{u['line']}] ({u['speaker']}, {float(u['start']):.1f}s-{float(u['end']):.1f}s): {u['text']}"
        for u in utterances
    )
    if scrub:
        lines_text = scrub_pii(lines_text, participant_names)

    compact_bank = [
        {"qid": q.qid, "section": q.section, "question": q.question[:220]} for q in questions
    ]
    user_prompt = (
        f"{escape_xml_fence('transcript_lines', lines_text)}\n\n"
        f"{escape_xml_fence('question_bank', json.dumps(compact_bank, indent=2))}\n\n"
        "Split the transcript into sequential question-and-answer exchanges and match each to a `qid` or null."
    )

    parsed = call_tool_validated(
        client,
        model=model,
        system_prompt=SEGMENTATION_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        tool=SEGMENTATION_TOOL,
        schema=RawSegmentationOutput,
        ledger=ledger,
        max_tokens=2048,
        stage="segmentation",
        audit_hook=audit_hook,
    )

    by_qid = {q.qid: q for q in questions}
    max_line = len(utterances) - 1
    exchanges: list[Exchange] = []

    for idx, item in enumerate(parsed.exchanges, start=1):
        first = max(0, min(item.first_line, max_line))
        last = max(first, min(item.last_line, max_line))
        slice_utts = utterances[first : last + 1]

        candidate_parts = [str(u["text"]) for u in slice_utts if u["speaker"] == "candidate"]
        if not candidate_parts:
            # If speakers are mixed/unknown, exclude only the first line if there are multiple lines
            if len(slice_utts) > 1:
                candidate_parts = [str(u["text"]) for u in slice_utts[1:]]
            else:
                candidate_parts = [str(slice_utts[0]["text"])]

        qid = item.matched_qid if item.matched_qid in by_qid else None
        matched_q = by_qid.get(qid) if qid else None
        if matched_q is None:
            # Soft fallback if Claude returned a slightly different ID string
            fuzzy = fuzzy_match_question(item.question_text, questions, min_score=75.0)
            if fuzzy is not None:
                matched_q = fuzzy
                qid = fuzzy.qid

        exchanges.append(
            Exchange(
                exchange_id=idx,
                start=float(slice_utts[0]["start"]),
                end=float(slice_utts[-1]["end"]),
                question_text=item.question_text.strip(),
                answer_text=" ".join(candidate_parts).strip(),
                matched_qid=qid,
                section=matched_q.section if matched_q else "Unmatched",
                topic=matched_q.topic if matched_q else "",
                question_type=matched_q.question_type if matched_q else "technical",
                source="auto",
            )
        )
    return exchanges
