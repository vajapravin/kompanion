"""Monotonic session clock handling pause/resume durations and markers (FR-10, FR-22, AT-03)."""

from __future__ import annotations

import time
from collections.abc import Callable

from interview_companion.models import Marker


class SessionClock:
    """Tracks active (non-paused) recording time on one monotonic clock."""

    def __init__(self, time_fn: Callable[[], float] = time.monotonic) -> None:
        self._now = time_fn
        self._started_at: float | None = None
        self._paused_at: float | None = None
        self._total_paused_s: float = 0.0
        self._stopped_at: float | None = None
        self.markers: list[Marker] = []

    @property
    def is_running(self) -> bool:
        return self._started_at is not None and self._stopped_at is None

    @property
    def is_paused(self) -> bool:
        return self._paused_at is not None and self._stopped_at is None

    def start(self) -> None:
        self._started_at = self._now()
        self._paused_at = None
        self._total_paused_s = 0.0
        self._stopped_at = None
        self.markers = []

    def elapsed_s(self) -> float:
        if self._started_at is None:
            return 0.0
        ref = self._stopped_at or self._paused_at or self._now()
        return max(0.0, ref - self._started_at - self._total_paused_s)

    def pause(self) -> Marker:
        if not self.is_running or self.is_paused:
            raise RuntimeError("Cannot pause when not actively recording.")
        now = self._now()
        elapsed = self.elapsed_s()
        self._paused_at = now
        marker = Marker(kind="pause", session_time_s=round(elapsed, 3), monotonic_ts=now)
        self.markers.append(marker)
        return marker

    def resume(self) -> Marker:
        if not self.is_paused or self._paused_at is None:
            raise RuntimeError("Cannot resume when not paused.")
        now = self._now()
        self._total_paused_s += max(0.0, now - self._paused_at)
        self._paused_at = None
        marker = Marker(
            kind="resume",
            session_time_s=round(self.elapsed_s(), 3),
            monotonic_ts=now,
        )
        self.markers.append(marker)
        return marker

    def mark_question(self, note: str = "") -> Marker:
        now = self._now()
        marker = Marker(
            kind="question_mark",
            session_time_s=round(self.elapsed_s(), 3),
            monotonic_ts=now,
            note=note,
        )
        self.markers.append(marker)
        return marker

    def stop(self) -> float:
        if self._started_at is None:
            return 0.0
        if self._paused_at is not None:
            now = self._now()
            self._total_paused_s += max(0.0, now - self._paused_at)
            self._paused_at = None
        self._stopped_at = self._now()
        return self.elapsed_s()
