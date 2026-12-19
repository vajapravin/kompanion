"""Five-criterion rubric scoring, clamping, weighted mean, and evidence checks (Section 6, FR-24–27)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal

from interview_companion.config import DEFAULT_WEIGHTS
from interview_companion.models import (
    CRITERIA,
    AnswerScoreRecord,
    CriterionScore,
    DeliveryMetrics,
    Exchange,
    QuestionItem,
    StarFlags,
    Word,
)
from interview_companion.pipeline.llm_client import (
    ToolCallError,
    ToolUseClient,
    UsageLedger,
    call_tool_validated,
)
from interview_companion.pipeline.metrics import compute_delivery_metrics
from interview_companion.pipeline.privacy import escape_xml_fence, scrub_pii
from interview_companion.pipeline.prompts import (
    SCORING_SYSTEM_PROMPT,
    SCORING_TOOL,
    RawScoreOutput,
)

_WS_NORM_RE = re.compile(r"[^a-z0-9]+")


def _norm_for_quote(text: str) -> str:
    return _WS_NORM_RE.sub(" ", text.lower()).strip()


def clamp_score(value: int | float) -> int:
    return max(1, min(5, int(round(value))))


def compute_weighted_score(
    scores: dict[str, int],
    weights: dict[str, float] | None = None,
) -> float:
    w = weights or DEFAULT_WEIGHTS
    total_weight = sum(float(w.get(c, 0.0)) for c in CRITERIA)
    if total_weight <= 0.0:
        total_weight = float(len(CRITERIA))
        return round(sum(clamp_score(scores[c]) for c in CRITERIA) / total_weight, 2)
    weighted_sum = sum(float(w.get(c, 0.0)) * clamp_score(scores[c]) for c in CRITERIA)
    return round(weighted_sum / total_weight, 2)


def round_workbook_score(answer_score: float) -> int:
    rounded = int(Decimal(str(answer_score)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return max(1, min(5, rounded))


def is_evidence_flagged(evidence: str, answer_text: str) -> bool:
    """Flag empty, overly long (>20 words), or non-verbatim evidence quotes (Section 6)."""
    ev = evidence.strip()
    if not ev:
        return True
    if len(ev.split()) > 20:
        return True
    norm_ev = _norm_for_quote(ev)
    norm_ans = _norm_for_quote(answer_text)
    if not norm_ev:
        return True
    return norm_ev not in norm_ans


def _build_empty_record(
    exchange: Exchange,
    metrics: DeliveryMetrics,
) -> AnswerScoreRecord:
    scores = {
        c: CriterionScore(
            score=1,
            evidence="",
            comment="Empty answer: scored 1 automatically.",
            evidence_flagged=False,
        )
        for c in CRITERIA
    }
    return AnswerScoreRecord(
        exchange_id=exchange.exchange_id,
        qid=exchange.matched_qid,
        section=exchange.section,
        topic=exchange.topic,
        question_type=exchange.question_type,
        question_text=exchange.question_text,
        answer_text="",
        start=exchange.start,
        end=exchange.end,
        status="scored",
        scores=scores,
        answer_score=1.0,
        workbook_score=1,
        metrics=metrics,
        strengths=[],
        improvements=["Provide a substantive answer addressing the question."],
    )


def _merge_double_runs(first: RawScoreOutput, second: RawScoreOutput) -> RawScoreOutput:
    """Average two independent scoring runs when double-scoring mode is enabled."""
    merged_scores = {}
    for c in CRITERIA:
        a = first.scores[c]
        b = second.scores[c]
        avg = clamp_score((a.score + b.score) / 2.0)
        # Prefer the run that has non-empty evidence
        ev = a.evidence if a.evidence.strip() else b.evidence
        merged_scores[c] = a.model_copy(
            update={"score": avg, "evidence": ev, "comment": a.comment or b.comment}
        )
    return first.model_copy(
        update={
            "scores": merged_scores,
            "injection_detected": first.injection_detected or second.injection_detected,
            "injection_note": first.injection_note or second.injection_note,
        }
    )


def score_exchange(
    exchange: Exchange,
    *,
    question: QuestionItem | None = None,
    job_description: str = "",
    weights: dict[str, float] | None = None,
    answer_words: list[Word] | None = None,
    client: ToolUseClient,
    model: str = "claude-sonnet-4-20250514",
    ledger: UsageLedger | None = None,
    double_scoring: bool = False,
    scrub: bool = False,
    participant_names: list[str] | None = None,
    audit_hook=None,
) -> AnswerScoreRecord:
    """Score one exchange independently (NFR-06: failure never discards other answers)."""
    duration_s = max(0.0, exchange.end - exchange.start)
    metrics = compute_delivery_metrics(
        exchange.answer_text,
        answer_words,
        duration_s=duration_s if not answer_words else None,
        suggested_time_min=question.suggested_time_min if question else None,
    )

    if not exchange.answer_text.strip():
        return _build_empty_record(exchange, metrics)

    ans_for_llm = (
        scrub_pii(exchange.answer_text, participant_names) if scrub else exchange.answer_text
    )
    jd_for_llm = scrub_pii(job_description, participant_names) if scrub else job_description
    key_points = question.key_points if question else []

    user_prompt = (
        f"Question type: {exchange.question_type}\n"
        f"{escape_xml_fence('job_description', jd_for_llm or '(none provided)')}\n\n"
        f"{escape_xml_fence('question', exchange.question_text)}\n\n"
        f"{escape_xml_fence('key_points', json.dumps(key_points))}\n\n"
        f"Delivery facts (informational only, do not weight directly): "
        f"{metrics.words} words, {metrics.wpm:.0f} wpm, {metrics.numbers_mentioned} numbers mentioned.\n\n"
        f"{escape_xml_fence('answer_transcript', ans_for_llm)}\n\n"
        "Evaluate the answer using the rubric and submit via `submit_answer_score`."
    )

    try:
        raw = call_tool_validated(
            client,
            model=model,
            system_prompt=SCORING_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            tool=SCORING_TOOL,
            schema=RawScoreOutput,
            ledger=ledger,
            max_tokens=1536,
            stage=f"score_exchange_{exchange.exchange_id}",
            audit_hook=audit_hook,
        )
        if double_scoring:
            second = call_tool_validated(
                client,
                model=model,
                system_prompt=SCORING_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                tool=SCORING_TOOL,
                schema=RawScoreOutput,
                ledger=ledger,
                max_tokens=1536,
                stage=f"score_exchange_{exchange.exchange_id}_run2",
                audit_hook=audit_hook,
            )
            raw = _merge_double_runs(raw, second)
    except ToolCallError as exc:
        return AnswerScoreRecord(
            exchange_id=exchange.exchange_id,
            qid=exchange.matched_qid,
            section=exchange.section,
            topic=exchange.topic,
            question_type=exchange.question_type,
            question_text=exchange.question_text,
            answer_text=exchange.answer_text,
            start=exchange.start,
            end=exchange.end,
            status="unscored",
            unscored_reason=str(exc),
            metrics=metrics,
        )

    # Ensure all 5 criteria exist; if missing any, mark unscored rather than guessing.
    if not all(c in raw.scores for c in CRITERIA):
        missing = [c for c in CRITERIA if c not in raw.scores]
        return AnswerScoreRecord(
            exchange_id=exchange.exchange_id,
            qid=exchange.matched_qid,
            section=exchange.section,
            topic=exchange.topic,
            question_type=exchange.question_type,
            question_text=exchange.question_text,
            answer_text=exchange.answer_text,
            start=exchange.start,
            end=exchange.end,
            status="unscored",
            unscored_reason=f"Missing criteria in tool output: {missing}",
            metrics=metrics,
        )

    scores: dict[str, CriterionScore] = {}
    raw_ints: dict[str, int] = {}
    for c in CRITERIA:
        item = raw.scores[c]
        clamped = clamp_score(item.score)
        raw_ints[c] = clamped
        scores[c] = CriterionScore(
            score=clamped,
            evidence=item.evidence.strip(),
            comment=item.comment.strip(),
            evidence_flagged=is_evidence_flagged(item.evidence, exchange.answer_text),
        )

    ans_score = compute_weighted_score(raw_ints, weights)
    wb_score = round_workbook_score(ans_score)
    star_flags = StarFlags(**raw.star_flags.model_dump()) if raw.star_flags else None

    return AnswerScoreRecord(
        exchange_id=exchange.exchange_id,
        qid=exchange.matched_qid,
        section=exchange.section,
        topic=exchange.topic,
        question_type=exchange.question_type,
        question_text=exchange.question_text,
        answer_text=exchange.answer_text,
        start=exchange.start,
        end=exchange.end,
        status="scored",
        scores=scores,  # type: ignore[arg-type]
        star_flags=star_flags,
        covered_key_points=raw.covered_key_points,
        missed_key_points=raw.missed_key_points,
        matched_keywords=raw.matched_keywords,
        missing_keywords=raw.missing_keywords,
        answer_score=ans_score,
        workbook_score=wb_score,
        metrics=metrics,
        strengths=raw.strengths,
        improvements=raw.improvements,
        stronger_answer_outline=raw.stronger_answer_outline,
        follow_up_question=raw.follow_up_question,
        injection_detected=raw.injection_detected,
        injection_note=raw.injection_note,
    )


def score_all_exchanges(
    exchanges: list[Exchange],
    questions: list[QuestionItem],
    *,
    words: list[Word] | None = None,
    job_description: str = "",
    weights: dict[str, float] | None = None,
    client: ToolUseClient,
    model: str = "claude-sonnet-4-20250514",
    ledger: UsageLedger | None = None,
    double_scoring: bool = False,
    scrub: bool = False,
    participant_names: list[str] | None = None,
    on_record: Callable[[AnswerScoreRecord], None] | None = None,
    audit_hook=None,
) -> list[AnswerScoreRecord]:
    by_qid = {q.qid: q for q in questions}
    records: list[AnswerScoreRecord] = []

    for ex in exchanges:
        ans_words = (
            [
                w
                for w in words
                if ex.start <= w.start <= ex.end and w.speaker in ("candidate", "unknown")
            ]
            if words
            else None
        )
        rec = score_exchange(
            ex,
            question=by_qid.get(ex.matched_qid) if ex.matched_qid else None,
            job_description=job_description,
            weights=weights,
            answer_words=ans_words,
            client=client,
            model=model,
            ledger=ledger,
            double_scoring=double_scoring,
            scrub=scrub,
            participant_names=participant_names,
            audit_hook=audit_hook,
        )
        records.append(rec)
        if on_record:
            on_record(rec)
    return records


def compute_interview_score(records: list[AnswerScoreRecord]) -> float | None:
    scored = [
        r.answer_score for r in records if r.status == "scored" and r.answer_score is not None
    ]
    if not scored:
        return None
    return round(sum(scored) / len(scored), 2)
