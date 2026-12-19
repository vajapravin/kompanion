"""Unit tests for exchange merge, split, and Q# reassignment (FR-23)."""

from __future__ import annotations

import pytest

from interview_companion.models import Exchange, QuestionItem
from interview_companion.pipeline.edit_exchanges import (
    merge_exchanges,
    reassign_exchange,
    split_exchange,
)


def _sample_exchanges() -> list[Exchange]:
    return [
        Exchange(
            exchange_id=1,
            start=0.0,
            end=10.0,
            question_text="What is KV cache?",
            answer_text="It stores keys and values for past tokens.",
            matched_qid="Intermediate#6",
            section="Intermediate",
        ),
        Exchange(
            exchange_id=2,
            start=10.5,
            end=20.0,
            question_text="Follow up?",
            answer_text="GQA shrinks KV heads.",
            matched_qid=None,
            section="Unmatched",
        ),
    ]


def test_merge_split_and_reassign() -> None:
    exs = _sample_exchanges()
    merged = merge_exchanges(exs, 1)
    assert len(merged) == 1
    assert merged[0].exchange_id == 1
    assert merged[0].end == 20.0
    assert "GQA shrinks KV heads." in merged[0].answer_text
    assert merged[0].source == "manual"

    split = split_exchange(merged, 1, split_word_index=8, second_question_text="How to shrink?")
    assert len(split) == 2
    assert split[1].question_text == "How to shrink?"
    assert split[1].answer_text == "GQA shrinks KV heads."
    assert split[0].end == split[1].start

    qs = [
        QuestionItem(
            qid="Beginner#1",
            row_index=6,
            sheet_name="Anthropic Interview",
            section="Beginner",
            topic="Bias-variance",
            question="Explain bias-variance.",
        )
    ]
    reassigned = reassign_exchange(split, 2, "Beginner#1", qs)
    assert reassigned[1].matched_qid == "Beginner#1"
    assert reassigned[1].section == "Beginner"
    assert reassigned[1].topic == "Bias-variance"


def test_edit_validation_errors() -> None:
    exs = _sample_exchanges()
    with pytest.raises(ValueError):
        merge_exchanges(exs, 2)  # No following exchange
    with pytest.raises(ValueError):
        split_exchange(exs, 1, split_word_index=0)
    with pytest.raises(ValueError):
        reassign_exchange(exs, 99, None)
