"""Local session folder storage & SQLite index (Section 9, FR-34, FR-38, NFR-04, NFR-08)."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from interview_companion.models import Exchange, Marker, SessionMeta, SessionResult, Word

_SAFE_SLUG = re.compile(r"[^a-z0-9]+")


def make_session_id(candidate_name: str = "", when: datetime | None = None) -> str:
    ts = (when or datetime.now(UTC)).strftime("%Y-%m-%d_%H%M%S")
    slug = _SAFE_SLUG.sub("_", candidate_name.lower()).strip("_")[:24] or "session"
    return f"{ts}_{slug}"


class SessionStore:
    """Manages plain-file session directories and the SQLite listing index."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir).expanduser()
        self.sessions_dir = self.data_dir / "sessions"
        self.index_path = self.data_dir / "index.sqlite"
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.index_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    candidate_name TEXT DEFAULT '',
                    candidate_track TEXT DEFAULT 'mic',
                    state TEXT NOT NULL,
                    answer_count INTEGER DEFAULT 0,
                    interview_score REAL,
                    workbook_path TEXT,
                    media_bytes INTEGER DEFAULT 0,
                    media_deleted_at TEXT,
                    last_error TEXT DEFAULT ''
                )
                """
            )
            conn.commit()

    def session_dir(self, session_id: str) -> Path:
        # Reject path traversal
        if "/" in session_id or "\\" in session_id or ".." in session_id:
            raise ValueError(f"Invalid session id: {session_id}")
        return self.sessions_dir / session_id

    def create_session(self, meta: SessionMeta) -> Path:
        sdir = self.session_dir(meta.id)
        (sdir / "media").mkdir(parents=True, exist_ok=True)
        (sdir / "logs").mkdir(parents=True, exist_ok=True)
        self.save_meta(meta)
        return sdir

    def save_meta(self, meta: SessionMeta) -> None:
        sdir = self.session_dir(meta.id)
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "meta.json").write_text(meta.model_dump_json(indent=2), encoding="utf-8")
        self._upsert_index(meta)

    def load_meta(self, session_id: str) -> SessionMeta:
        path = self.session_dir(session_id) / "meta.json"
        return SessionMeta.model_validate_json(path.read_text(encoding="utf-8"))

    def _media_bytes(self, session_id: str) -> int:
        mdir = self.session_dir(session_id) / "media"
        if not mdir.exists():
            return 0
        return sum(p.stat().st_size for p in mdir.rglob("*") if p.is_file())

    def _upsert_index(
        self,
        meta: SessionMeta,
        *,
        answer_count: int | None = None,
        interview_score: float | None = None,
    ) -> None:
        existing_count = answer_count
        existing_score = interview_score
        if existing_count is None or existing_score is None:
            res_path = self.session_dir(meta.id) / "result.json"
            if res_path.exists():
                try:
                    res = SessionResult.model_validate_json(res_path.read_text(encoding="utf-8"))
                    existing_count = len(res.answers) if existing_count is None else existing_count
                    existing_score = (
                        res.interview_score if existing_score is None else existing_score
                    )
                except Exception:
                    pass
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                    id, created_at, candidate_name, candidate_track, state,
                    answer_count, interview_score, workbook_path, media_bytes,
                    media_deleted_at, last_error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    candidate_name=excluded.candidate_name,
                    candidate_track=excluded.candidate_track,
                    state=excluded.state,
                    answer_count=excluded.answer_count,
                    interview_score=excluded.interview_score,
                    workbook_path=excluded.workbook_path,
                    media_bytes=excluded.media_bytes,
                    media_deleted_at=excluded.media_deleted_at,
                    last_error=excluded.last_error
                """,
                (
                    meta.id,
                    meta.created_at,
                    meta.candidate_name,
                    meta.candidate_track,
                    meta.state,
                    existing_count or 0,
                    existing_score,
                    meta.workbook_path,
                    self._media_bytes(meta.id),
                    meta.media_deleted_at,
                    meta.last_error,
                ),
            )
            conn.commit()

    def save_markers(self, session_id: str, markers: list[Marker]) -> None:
        path = self.session_dir(session_id) / "markers.json"
        path.write_text(json.dumps([m.model_dump() for m in markers], indent=2), encoding="utf-8")

    def load_markers(self, session_id: str) -> list[Marker]:
        path = self.session_dir(session_id) / "markers.json"
        if not path.exists():
            return []
        return [
            Marker.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))
        ]

    def save_transcript(self, session_id: str, words: list[Word]) -> None:
        path = self.session_dir(session_id) / "transcript.json"
        path.write_text(json.dumps([w.model_dump() for w in words], indent=2), encoding="utf-8")

    def load_transcript(self, session_id: str) -> list[Word]:
        path = self.session_dir(session_id) / "transcript.json"
        if not path.exists():
            return []
        return [Word.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))]

    def save_exchanges(self, session_id: str, exchanges: list[Exchange]) -> None:
        path = self.session_dir(session_id) / "exchanges.json"
        path.write_text(json.dumps([e.model_dump() for e in exchanges], indent=2), encoding="utf-8")

    def load_exchanges(self, session_id: str) -> list[Exchange]:
        path = self.session_dir(session_id) / "exchanges.json"
        if not path.exists():
            return []
        return [
            Exchange.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))
        ]

    def save_result(self, result: SessionResult) -> None:
        path = self.session_dir(result.session_id) / "result.json"
        path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        if (self.session_dir(result.session_id) / "meta.json").exists():
            meta = self.load_meta(result.session_id)
            self._upsert_index(
                meta,
                answer_count=len(result.answers),
                interview_score=result.interview_score,
            )

    def load_result(self, session_id: str) -> SessionResult | None:
        path = self.session_dir(session_id) / "result.json"
        if not path.exists():
            return None
        return SessionResult.model_validate_json(path.read_text(encoding="utf-8"))

    def append_data_sent(self, session_id: str, entry: dict[str, Any]) -> None:
        path = self.session_dir(session_id) / "data_sent.json"
        existing: list[dict[str, Any]] = []
        if path.exists():
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                existing = []
        existing.append(entry)
        path.write_text(json.dumps(existing, indent=2), encoding="utf-8")

    def load_data_sent(self, session_id: str) -> list[dict[str, Any]]:
        path = self.session_dir(session_id) / "data_sent.json"
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM sessions ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def find_unfinished_sessions(self) -> list[SessionMeta]:
        """Detect sessions left in recording/paused state after an unexpected crash (NFR-04)."""
        unfinished: list[SessionMeta] = []
        for row in self.list_sessions():
            if row["state"] in ("recording", "paused"):
                try:
                    unfinished.append(self.load_meta(row["id"]))
                except Exception:
                    continue
        return unfinished

    def delete_media(self, session_id: str) -> int:
        mdir = self.session_dir(session_id) / "media"
        freed = 0
        if mdir.exists():
            for p in mdir.rglob("*"):
                if p.is_file():
                    freed += p.stat().st_size
            shutil.rmtree(mdir)
        meta = self.load_meta(session_id)
        meta.media_deleted_at = datetime.now(UTC).isoformat()
        self.save_meta(meta)
        return freed

    def purge_expired_media(self, retention_days: int) -> list[str]:
        if retention_days <= 0:
            return []
        cutoff = datetime.now(UTC) - timedelta(days=retention_days)
        purged: list[str] = []
        for row in self.list_sessions():
            if row["media_deleted_at"] or not row["media_bytes"]:
                continue
            try:
                created = datetime.fromisoformat(row["created_at"])
                if created.tzinfo is None:
                    created = created.replace(tzinfo=UTC)
                if created < cutoff:
                    self.delete_media(row["id"])
                    purged.append(row["id"])
            except Exception:
                continue
        return purged

    def delete_session(self, session_id: str) -> None:
        """Delete a session's media, transcript, results, and index entry in one action (FR-38)."""
        sdir = self.session_dir(session_id)
        if sdir.exists():
            shutil.rmtree(sdir)
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            conn.commit()
