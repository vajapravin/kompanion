"""Session debrief aggregation & Claude summary builder (FR-27, FR-29)."""

from __future__ import annotations

import json
from collections import defaultdict

from interview_companion.models import CRITERIA, AnswerScoreRecord, Debrief
from interview_companion.pipeline.llm_client import (
    BudgetExceededError,
    ToolCallError,
    ToolUseClient,
    UsageLedger,
    call_tool_validated,
)
from interview_companion.pipeline.privacy import escape_xml_fence
from interview_companion.pipeline.prompts import (
    DEBRIEF_SYSTEM_PROMPT,
    DEBRIEF_TOOL,
    RawDebriefOutput,
)


def compute_aggregates(
    records: list[AnswerScoreRecord],
) -> tuple[dict[str, float], dict[str, float]]:
    scored = [r for r in records if r.status == "scored" and r.answer_score is not None]
    crit_avg: dict[str, float] = {}
    for c in CRITERIA:
        vals = [r.scores[c].score for r in scored if c in r.scores]
        if vals:
            crit_avg[c] = round(sum(vals) / len(vals), 2)

    by_sec: dict[str, list[float]] = defaultdict(list)
    for r in scored:
        if r.answer_score is not None:
            by_sec[r.section].append(r.answer_score)
    sec_avg = {sec: round(sum(vals) / len(vals), 2) for sec, vals in by_sec.items()}
    return crit_avg, sec_avg


def build_debrief(
    records: list[AnswerScoreRecord],
    *,
    client: ToolUseClient | None = None,
    model: str = "claude-sonnet-4-20250514",
    ledger: UsageLedger | None = None,
    audit_hook=None,
) -> Debrief:
    crit_avg, sec_avg = compute_aggregates(records)
    scored = [r for r in records if r.status == "scored" and r.answer_score is not None]
    if not scored:
        return Debrief(
            headline="No scored answers available yet.",
            criterion_averages=crit_avg,
            section_averages=sec_avg,
        )

    if client is None:
        return Debrief(
            headline=f"Completed {len(scored)} scored answers.",
            criterion_averages=crit_avg,
            section_averages=sec_avg,
        )

    compact = [
        {
            "exchange": r.exchange_id,
            "qid": r.qid,
            "section": r.section,
            "answer_score": r.answer_score,
            "strengths": r.strengths[:2],
            "improvements": r.improvements[:2],
        }
        for r in scored
    ]
    user_prompt = (
        f"{escape_xml_fence('interview_results', json.dumps(compact, indent=2))}\n\n"
        f"Criterion averages: {json.dumps(crit_avg)}\n"
        f"Section averages: {json.dumps(sec_avg)}\n"
        "Summarise this session via `submit_debrief`."
    )
    try:
        raw = call_tool_validated(
            client,
            model=model,
            system_prompt=DEBRIEF_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            tool=DEBRIEF_TOOL,
            schema=RawDebriefOutput,
            ledger=ledger,
            max_tokens=1024,
            stage="debrief",
            audit_hook=audit_hook,
        )
        return Debrief(
            headline=raw.headline,
            strengths=raw.strengths,
            gaps=raw.gaps,
            next_steps=raw.next_steps,
            criterion_averages=crit_avg,
            section_averages=sec_avg,
        )
    except (ToolCallError, BudgetExceededError):
        return Debrief(
            headline=f"Completed {len(scored)} scored answers (summary call unavailable).",
            criterion_averages=crit_avg,
            section_averages=sec_avg,
        )
