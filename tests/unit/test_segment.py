"""Unit tests for segmentation: markers, fuzzy matching, and Claude tool output (FR-20–22)."""

from __future__ import annotations

from tests.conftest import FakeToolClient

from interview_companion.models import Marker, QuestionItem, Word
from interview_companion.pipeline.segment import (
    fuzzy_match_question,
    segment_by_markers,
    segment_transcript,
)


def _sample_questions() -> list[QuestionItem]:
    return [
        QuestionItem(
            qid="Intermediate#6",
            row_index=8,
            sheet_name="Anthropic Interview",
            section="Intermediate",
            topic="KV cache",
            question="What is the KV cache and why does it matter for LLM inference?",
        ),
        QuestionItem(
            qid="Beginner#1",
            row_index=5,
            sheet_name="Anthropic Interview",
            section="Beginner",
            question="Explain the bias-variance trade-off and overfitting.",
        ),
    ]


def _sample_words() -> list[Word]:
    return [
        Word(text="What", start=0.0, end=0.3, speaker="interviewer"),
        Word(text="is", start=0.3, end=0.5, speaker="interviewer"),
        Word(text="KV", start=0.5, end=0.8, speaker="interviewer"),
        Word(text="cache?", start=0.8, end=1.2, speaker="interviewer"),
        Word(text="It", start=2.0, end=2.2, speaker="candidate"),
        Word(text="stores", start=2.2, end=2.6, speaker="candidate"),
        Word(text="keys", start=2.6, end=2.9, speaker="candidate"),
        Word(text="and", start=2.9, end=3.1, speaker="candidate"),
        Word(text="values.", start=3.1, end=3.6, speaker="candidate"),
        Word(text="Explain", start=10.0, end=10.4, speaker="interviewer"),
        Word(text="bias", start=10.4, end=10.8, speaker="interviewer"),
        Word(text="variance", start=10.8, end=11.3, speaker="interviewer"),
        Word(text="tradeoff", start=11.3, end=11.8, speaker="interviewer"),
        Word(text="Overfitting", start=13.0, end=13.6, speaker="candidate"),
        Word(text="happens", start=13.6, end=14.0, speaker="candidate"),
        Word(text="with", start=14.0, end=14.2, speaker="candidate"),
        Word(text="high", start=14.2, end=14.5, speaker="candidate"),
        Word(text="variance.", start=14.5, end=15.0, speaker="candidate"),
    ]


def test_fuzzy_match_question() -> None:
    qs = _sample_questions()
    matched = fuzzy_match_question("Tell me about KV cache for LLM inference", qs)
    assert matched is not None and matched.qid == "Intermediate#6"
    assert fuzzy_match_question("", qs) is None
    assert fuzzy_match_question("Explain Docker Compose networking", qs) is None


def test_markers_override_auto_segmentation() -> None:
    qs = _sample_questions()
    words = _sample_words()
    markers = [
        Marker(kind="question_mark", session_time_s=0.0),
        Marker(kind="question_mark", session_time_s=9.5),
    ]
    client = FakeToolClient([])
    exchanges = segment_transcript(words, qs, markers=markers, client=client)
    assert len(client.calls) == 0  # Markers override Claude completely
    assert len(exchanges) == 2
    assert exchanges[0].source == "marker"
    assert exchanges[0].matched_qid == "Intermediate#6"
    assert "stores keys and values" in exchanges[0].answer_text
    assert exchanges[1].matched_qid == "Beginner#1"


def test_segment_by_markers_empty() -> None:
    assert segment_by_markers([], [], []) == []
    assert segment_transcript([], _sample_questions()) == []


def test_auto_segmentation_with_fake_client() -> None:
    qs = _sample_questions()
    words = _sample_words()
    client = FakeToolClient(
        [
            {
                "exchanges": [
                    {
                        "first_line": 0,
                        "last_line": 1,
                        "question_text": "What is KV cache?",
                        "matched_qid": "Intermediate#6",
                    },
                    {
                        "first_line": 2,
                        "last_line": 3,
                        "question_text": "Something not in the bank about Kafka?",
                        "matched_qid": None,
                    },
                ]
            }
        ]
    )
    exchanges = segment_transcript(words, qs, client=client, scrub=True)
    assert len(exchanges) == 2
    assert exchanges[0].matched_qid == "Intermediate#6"
    assert exchanges[0].section == "Intermediate"
    assert exchanges[1].matched_qid is None
    assert exchanges[1].section == "Unmatched"
    assert exchanges[0].source == "auto"
