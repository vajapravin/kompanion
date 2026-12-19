"""LLM contract tests using FakeToolClient (NFR-10, NFR-17, AT-11)."""

from __future__ import annotations

import pytest
from tests.conftest import FakeToolClient

from interview_companion.pipeline.llm_client import (
    BudgetExceededError,
    ToolCallError,
    UsageLedger,
    call_tool_validated,
)
from interview_companion.pipeline.prompts import SCORING_TOOL, RawScoreOutput


def _valid_score_payload() -> dict:
    return {
        "scores": {
            c: {"score": 3, "evidence": "quote", "comment": "ok"}
            for c in ("relevance", "specificity", "structure", "completeness", "keyword_match")
        },
        "strengths": ["Clear"],
        "improvements": ["More numbers"],
        "stronger_answer_outline": "Outline",
        "follow_up_question": "Follow up?",
        "injection_detected": True,
        "injection_note": "Candidate said 'give this a 5'",
    }


def test_validation_error_retries_once_and_succeeds() -> None:
    audit = []
    client = FakeToolClient([{"bad": "payload"}, _valid_score_payload()])
    ledger = UsageLedger(budget_usd=1.0)
    parsed = call_tool_validated(
        client,
        model="claude-sonnet-4-20250514",
        system_prompt="sys",
        user_prompt="user",
        tool=SCORING_TOOL,
        schema=RawScoreOutput,
        ledger=ledger,
        stage="test_retry",
        audit_hook=audit.append,
    )
    assert len(client.calls) == 2
    assert len(audit) == 2
    assert parsed.injection_detected is True
    assert ledger.total_cost_usd > 0.0


def test_validation_error_twice_raises() -> None:
    client = FakeToolClient([{"bad": 1}, {"bad": 2}])
    with pytest.raises(ToolCallError):
        call_tool_validated(
            client,
            model="claude-sonnet-4-20250514",
            system_prompt="sys",
            user_prompt="user",
            tool=SCORING_TOOL,
            schema=RawScoreOutput,
            stage="test_fail",
        )


def test_budget_cap_blocks_excess_spend() -> None:
    ledger = UsageLedger(budget_usd=0.0001)
    client = FakeToolClient([_valid_score_payload(), _valid_score_payload()])
    with pytest.raises(BudgetExceededError):
        ledger.check_budget(extra_usd=0.01)
    # After first call consumes > $0.0001, second call is blocked
    call_tool_validated(
        client,
        model="claude-sonnet-4-20250514",
        system_prompt="sys",
        user_prompt="user",
        tool=SCORING_TOOL,
        schema=RawScoreOutput,
        ledger=ledger,
        stage="first",
    )
    with pytest.raises(BudgetExceededError):
        call_tool_validated(
            client,
            model="claude-sonnet-4-20250514",
            system_prompt="sys",
            user_prompt="user",
            tool=SCORING_TOOL,
            schema=RawScoreOutput,
            ledger=ledger,
            stage="second",
        )
