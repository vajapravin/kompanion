"""Unit tests for SessionStore (FR-34, FR-38, NFR-04, AT-16)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from interview_companion.models import SessionMeta
from interview_companion.store import SessionStore, make_session_id


def test_store_lifecycle_and_delete(tmp_path: Path) -> None:
    store = SessionStore(tmp_path)
    sid = make_session_id("Haleem A.")
    meta = SessionMeta(id=sid, candidate_name="Haleem A.", state="recording")
    sdir = store.create_session(meta)
    assert (sdir / "meta.json").exists()
    assert len(store.list_sessions()) == 1
    assert [m.id for m in store.find_unfinished_sessions()] == [sid]

    store.delete_session(sid)
    assert not sdir.exists()
    assert store.list_sessions() == []


def test_store_rejects_path_traversal(tmp_path: Path) -> None:
    store = SessionStore(tmp_path)
    with pytest.raises(ValueError):
        store.session_dir("../evil")


def test_store_retention_purges_old_media(tmp_path: Path) -> None:
    store = SessionStore(tmp_path)
    old_ts = (datetime.now(UTC) - timedelta(days=45)).isoformat()
    meta = SessionMeta(id="old_session", created_at=old_ts, state="scored")
    sdir = store.create_session(meta)
    (sdir / "media" / "screen_0001.mkv").write_bytes(b"x" * 2048)
    store.save_meta(meta)

    purged = store.purge_expired_media(retention_days=30)
    assert purged == ["old_session"]
    assert not (sdir / "media").exists()
    assert store.load_meta("old_session").media_deleted_at is not None
