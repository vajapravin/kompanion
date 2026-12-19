"""Integration tests for FastAPI review server auth, Host/Origin checks, Range seek & exports."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from interview_companion.models import (
    AnswerScoreRecord,
    CriterionScore,
    Debrief,
    Exchange,
    SessionMeta,
    SessionResult,
)
from interview_companion.review.server import create_review_app
from interview_companion.store import SessionStore


def _seed_store(tmp_path: Path) -> tuple[SessionStore, str]:
    store = SessionStore(tmp_path)
    sid = "2026-12-19_1400_test"
    meta = SessionMeta(id=sid, candidate_name="Tester", state="scored")
    sdir = store.create_session(meta)
    (sdir / "media" / "playback.mp4").write_bytes(b"0123456789ABCDEF" * 100)
    store.append_data_sent(sid, {"stage": "score", "user_prompt": "hello"})

    res = SessionResult(
        session_id=sid,
        interview_score=3.5,
        debrief=Debrief(headline="Solid practice."),
        answers=[
            AnswerScoreRecord(
                exchange_id=1,
                qid="28",
                section="Intermediate",
                question_text="What is KV cache?",
                answer_text="Caches keys and values.",
                answer_score=3.5,
                workbook_score=4,
                scores={
                    "relevance": CriterionScore(score=4, evidence="keys and values", comment="good")
                },
            )
        ],
    )
    store.save_result(res)
    store.save_exchanges(
        sid,
        [
            Exchange(
                exchange_id=1,
                start=0.0,
                end=10.0,
                question_text="What is KV cache?",
                answer_text="Caches keys and values for faster decoding.",
                matched_qid="28",
                section="Intermediate",
            )
        ],
    )
    return store, sid


def test_review_server_security_and_endpoints(tmp_path: Path) -> None:
    store, sid = _seed_store(tmp_path)
    app, token = create_review_app(store, token="secret-tok-123")
    client = TestClient(app)

    # Unauthorized without token
    assert client.get("/").status_code == 401
    assert client.get("/api/sessions").status_code == 401

    # Reject evil Host header
    assert (
        client.get(
            "/api/sessions", headers={"Host": "evil.com", "Authorization": f"Bearer {token}"}
        ).status_code
        == 403
    )

    # Exchange query token -> cookie
    r_index = client.get(f"/?token={token}")
    assert r_index.status_code == 200

    # Reject cross-origin POST
    assert (
        client.post(
            f"/api/sessions/{sid}/answers/1/human-score",
            headers={"Origin": "https://evil.example"},
            json={"human_score": 4.0},
        ).status_code
        == 403
    )

    # Authorized API checks using cookie set above
    assert len(client.get("/api/sessions").json()) == 1
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["has_video"] is True
    assert client.get(f"/api/sessions/{sid}/data-sent").json()[0]["stage"] == "score"

    # Human score POST updates calibration
    hs = client.post(
        f"/api/sessions/{sid}/answers/1/human-score",
        json={"human_score": 4.0, "human_notes": "Agreed"},
    )
    assert hs.status_code == 200
    assert hs.json()["calibration"]["count"] == 1
    assert hs.json()["calibration"]["mae"] == 0.5

    # HTTP 206 partial content video range seek
    vr = client.get(f"/api/sessions/{sid}/video", headers={"Range": "bytes=0-15"})
    assert vr.status_code == 206
    assert vr.content == b"0123456789ABCDEF"

    # Exports
    assert client.get(f"/api/sessions/{sid}/export/json").status_code == 200
    html_resp = client.get(f"/api/sessions/{sid}/export/html")
    assert html_resp.status_code == 200
    assert "practice only" in html_resp.text

    # Exchange split / merge / reassign (FR-23)
    sp = client.post(
        f"/api/sessions/{sid}/exchanges/1/split",
        json={"split_word_index": 3, "second_question_text": "Why faster?"},
    )
    assert sp.status_code == 200
    assert len(sp.json()["exchanges"]) == 2
    ra = client.post(
        f"/api/sessions/{sid}/exchanges/1/reassign",
        json={"matched_qid": "Intermediate#6"},
    )
    assert ra.status_code == 200
    assert ra.json()["exchanges"][0]["matched_qid"] == "Intermediate#6"
    mg = client.post(f"/api/sessions/{sid}/exchanges/1/merge-next")
    assert mg.status_code == 200
    assert len(mg.json()["exchanges"]) == 1

    # Delete session
    assert client.delete(f"/api/sessions/{sid}").status_code == 200
    assert client.get("/api/sessions").json() == []
