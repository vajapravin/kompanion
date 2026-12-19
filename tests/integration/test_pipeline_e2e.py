"""End-to-end Phase 1 pipeline test (transcript -> segment -> score -> debrief -> workbook -> exports)."""

from __future__ import annotations

from pathlib import Path

from tests.conftest import FakeToolClient

from interview_companion.config import AppConfig
from interview_companion.models import SessionMeta, Word
from interview_companion.pipeline.orchestrator import process_session
from interview_companion.store import SessionStore


def test_end_to_end_pipeline_with_grouped_workbook(grouped_workbook: Path, tmp_path: Path) -> None:
    cfg = AppConfig(data_dir=str(tmp_path / "data"))
    store = SessionStore(cfg.data_path)
    sid = "2026-12-19_1500_e2e"
    meta = SessionMeta(
        id=sid,
        candidate_name="Pravin",
        workbook_path=str(grouped_workbook),
        job_description="Senior ML Engineer: LLM inference, KV cache, GQA, latency optimization.",
        consent_confirmed=True,
        state="recorded",
    )
    store.create_session(meta)
    words = [
        Word(text="What", start=0.0, end=0.3, speaker="interviewer"),
        Word(text="is", start=0.3, end=0.5, speaker="interviewer"),
        Word(text="KV", start=0.5, end=0.8, speaker="interviewer"),
        Word(text="cache?", start=0.8, end=1.2, speaker="interviewer"),
        Word(text="KV", start=2.0, end=2.3, speaker="candidate"),
        Word(text="cache", start=2.3, end=2.7, speaker="candidate"),
        Word(text="stores", start=2.7, end=3.1, speaker="candidate"),
        Word(text="keys", start=3.1, end=3.4, speaker="candidate"),
        Word(text="and", start=3.4, end=3.6, speaker="candidate"),
        Word(text="values.", start=3.6, end=4.0, speaker="candidate"),
    ]
    store.save_transcript(sid, words)

    # First verify offline mode queues cleanly (FR-36)
    res_off = process_session(store, sid, cfg, offline=True)
    assert res_off is None
    assert store.load_meta(sid).state == "queued_for_scoring"

    # Now process online with fake Claude client
    def handler(_model: str, _prompt: str, tool: dict, _stage: str) -> dict:
        if tool["name"] == "submit_segmentation":
            return {
                "exchanges": [
                    {
                        "first_line": 0,
                        "last_line": 1,
                        "question_text": "What is KV cache?",
                        "matched_qid": "Intermediate#6",
                    }
                ]
            }
        if tool["name"] == "submit_answer_score":
            return {
                "scores": {
                    c: {"score": 4, "evidence": "stores keys and values", "comment": "solid"}
                    for c in (
                        "relevance",
                        "specificity",
                        "structure",
                        "completeness",
                        "keyword_match",
                    )
                },
                "strengths": ["Direct"],
                "improvements": ["Add GQA"],
                "stronger_answer_outline": "Mention memory formula.",
                "follow_up_question": "What about PagedAttention?",
                "injection_detected": False,
                "injection_note": "",
            }
        return {
            "headline": "Strong technical foundation.",
            "strengths": ["Clear KV cache explanation"],
            "gaps": ["Missing sizing math"],
            "next_steps": ["Drill inference formulas"],
        }

    res = process_session(store, sid, cfg, client=FakeToolClient(handler))
    assert res is not None
    assert res.interview_score == 4.0
    sdir = store.session_dir(sid)
    assert (sdir / "scored_workbook.xlsx").exists()
    assert (sdir / "report.json").exists()
    assert (sdir / "report.html").exists()
    assert len(store.load_data_sent(sid)) == 3
    assert store.load_meta(sid).state == "scored"
