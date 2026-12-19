"""Local FastAPI review server bound to 127.0.0.1 with per-launch token auth (NFR-11, FR-30–33)."""

from __future__ import annotations

import hmac
import mimetypes
import secrets
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from interview_companion.export.html_export import render_html_report
from interview_companion.pipeline.edit_exchanges import (
    merge_exchanges,
    reassign_exchange,
    split_exchange,
)
from interview_companion.pipeline.workbook import load_questions
from interview_companion.review.calibration import compute_calibration_stats
from interview_companion.store import SessionStore

STATIC_DIR = Path(__file__).parent / "static"
COOKIE_NAME = "ic_token"
_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "testserver"}


class HumanScorePayload(BaseModel):
    human_score: float = Field(ge=1.0, le=5.0)
    human_notes: str = ""


class SplitPayload(BaseModel):
    split_word_index: int = Field(ge=1)
    second_question_text: str = ""


class ReassignPayload(BaseModel):
    matched_qid: str | None = None


def _parse_host(header_val: str) -> str:
    host = header_val.strip().lower()
    if host.startswith("["):
        return host.split("]", 1)[0] + "]"
    return host.split(":", 1)[0]


def _find_playback_file(session_dir: Path) -> Path | None:
    media_dir = session_dir / "media"
    for name in ("playback.mp4", "playback.mkv", "screen_0001.mkv"):
        cand = media_dir / name
        if cand.exists():
            return cand
    return None


def create_review_app(store: SessionStore, *, token: str | None = None) -> tuple[FastAPI, str]:
    launch_token = token or secrets.token_urlsafe(32)
    app = FastAPI(title="AI Interview Companion Review", docs_url=None, redoc_url=None)

    def _is_authorized(request: Request) -> bool:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            cand = auth[7:].strip()
            if hmac.compare_digest(cand, launch_token):
                return True
        query_tok = request.query_params.get("token", "")
        if query_tok and hmac.compare_digest(query_tok, launch_token):
            return True
        cookie_tok = request.cookies.get(COOKIE_NAME, "")
        if cookie_tok and hmac.compare_digest(cookie_tok, launch_token):
            return True
        return False

    @app.middleware("http")
    async def security_guard(request: Request, call_next: Any) -> Response:
        host = _parse_host(request.headers.get("host", ""))
        if host and host not in _ALLOWED_HOSTS:
            return JSONResponse({"detail": "Invalid Host header"}, status_code=403)

        origin = request.headers.get("origin")
        if origin and request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin_host = origin.split("://", 1)[-1].split("/", 1)[0]
            if _parse_host(origin_host) not in _ALLOWED_HOSTS:
                return JSONResponse({"detail": "Cross-origin request rejected"}, status_code=403)

        if request.url.path.startswith("/api/") and not _is_authorized(request):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        return await call_next(request)

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request) -> Response:
        if not _is_authorized(request):
            return HTMLResponse(
                "<h3>Unauthorized</h3><p>Open the review URL with its launch token.</p>",
                status_code=401,
            )
        html_file = STATIC_DIR / "index.html"
        resp = HTMLResponse(html_file.read_text(encoding="utf-8"))
        resp.set_cookie(COOKIE_NAME, launch_token, httponly=True, samesite="strict")
        return resp

    @app.get("/static/{filename}")
    def static_asset(filename: str) -> FileResponse:
        if "/" in filename or ".." in filename:
            raise HTTPException(status_code=404)
        path = STATIC_DIR / filename
        if not path.exists():
            raise HTTPException(status_code=404)
        return FileResponse(path)

    @app.get("/api/sessions")
    def list_sessions() -> list[dict[str, Any]]:
        return store.list_sessions()

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str) -> dict[str, Any]:
        try:
            meta = store.load_meta(session_id)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        result = store.load_result(session_id)
        sdir = store.session_dir(session_id)
        return {
            "meta": meta.model_dump(),
            "result": result.model_dump() if result else None,
            "has_video": _find_playback_file(sdir) is not None,
            "has_workbook": (sdir / "scored_workbook.xlsx").exists(),
        }

    @app.get("/api/sessions/{session_id}/data-sent")
    def get_data_sent(session_id: str) -> list[dict[str, Any]]:
        return store.load_data_sent(session_id)

    @app.post("/api/sessions/{session_id}/exchanges/{exchange_id}/merge-next")
    def api_merge_exchange(session_id: str, exchange_id: int) -> dict[str, Any]:
        exchanges = store.load_exchanges(session_id)
        try:
            updated = merge_exchanges(exchanges, exchange_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.save_exchanges(session_id, updated)
        return {"exchanges": [e.model_dump() for e in updated]}

    @app.post("/api/sessions/{session_id}/exchanges/{exchange_id}/split")
    def api_split_exchange(
        session_id: str,
        exchange_id: int,
        payload: SplitPayload,
    ) -> dict[str, Any]:
        exchanges = store.load_exchanges(session_id)
        try:
            updated = split_exchange(
                exchanges,
                exchange_id,
                split_word_index=payload.split_word_index,
                second_question_text=payload.second_question_text,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.save_exchanges(session_id, updated)
        return {"exchanges": [e.model_dump() for e in updated]}

    @app.post("/api/sessions/{session_id}/exchanges/{exchange_id}/reassign")
    def api_reassign_exchange(
        session_id: str,
        exchange_id: int,
        payload: ReassignPayload,
    ) -> dict[str, Any]:
        meta = store.load_meta(session_id)
        questions = []
        if meta.workbook_path and Path(meta.workbook_path).exists():
            _sheet, questions = load_questions(Path(meta.workbook_path), meta.sheet_name)
        exchanges = store.load_exchanges(session_id)
        try:
            updated = reassign_exchange(exchanges, exchange_id, payload.matched_qid, questions)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.save_exchanges(session_id, updated)
        result = store.load_result(session_id)
        if result is not None:
            for ans in result.answers:
                if ans.exchange_id == exchange_id:
                    new_ex = updated[exchange_id - 1]
                    ans.qid = new_ex.matched_qid
                    ans.section = new_ex.section
                    ans.topic = new_ex.topic
                    break
            store.save_result(result)
        return {"exchanges": [e.model_dump() for e in updated]}

    @app.post("/api/sessions/{session_id}/answers/{exchange_id}/human-score")
    def save_human_score(
        session_id: str,
        exchange_id: int,
        payload: HumanScorePayload,
    ) -> dict[str, Any]:
        result = store.load_result(session_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Session has no scoring result.")
        target = next((a for a in result.answers if a.exchange_id == exchange_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail="Exchange not found.")
        target.human_score = payload.human_score
        target.human_notes = payload.human_notes
        result.calibration = compute_calibration_stats(result.answers)
        store.save_result(result)
        return {
            "exchange_id": exchange_id,
            "human_score": target.human_score,
            "calibration": result.calibration.model_dump(),
        }

    @app.get("/api/sessions/{session_id}/export/json")
    def download_json(session_id: str) -> Response:
        result = store.load_result(session_id)
        if result is None:
            raise HTTPException(status_code=404)
        return Response(
            content=result.model_dump_json(indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{session_id}_report.json"'},
        )

    @app.get("/api/sessions/{session_id}/export/html")
    def download_html(session_id: str) -> Response:
        result = store.load_result(session_id)
        if result is None:
            raise HTTPException(status_code=404)
        return Response(
            content=render_html_report(result),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{session_id}_report.html"'},
        )

    @app.get("/api/sessions/{session_id}/export/workbook")
    def download_workbook(session_id: str) -> FileResponse:
        path = store.session_dir(session_id) / "scored_workbook.xlsx"
        if not path.exists():
            raise HTTPException(status_code=404)
        return FileResponse(
            path,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=f"{session_id}_scored_workbook.xlsx",
        )

    @app.get("/api/sessions/{session_id}/video")
    def stream_video(session_id: str, request: Request) -> Response:
        video_path = _find_playback_file(store.session_dir(session_id))
        if video_path is None:
            raise HTTPException(status_code=404, detail="No video file for this session.")

        file_size = video_path.stat().st_size
        mime_type, _ = mimetypes.guess_type(str(video_path))
        mime_type = mime_type or "video/mp4"
        range_header = request.headers.get("range")
        if not range_header or not range_header.startswith("bytes="):
            return FileResponse(video_path, media_type=mime_type)

        start_str, _, end_str = range_header[6:].partition("-")
        start = int(start_str) if start_str else 0
        end = int(end_str) if end_str else file_size - 1
        end = min(end, file_size - 1)
        if start > end or start >= file_size:
            raise HTTPException(status_code=416, detail="Range not satisfiable")
        chunk_len = end - start + 1

        def _iter_file():
            with video_path.open("rb") as fh:
                fh.seek(start)
                remaining = chunk_len
                while remaining > 0:
                    data = fh.read(min(65536, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(chunk_len),
        }
        return StreamingResponse(
            _iter_file(), status_code=206, media_type=mime_type, headers=headers
        )

    @app.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str) -> dict[str, str]:
        store.delete_session(session_id)
        return {"deleted": session_id}

    return app, launch_token
