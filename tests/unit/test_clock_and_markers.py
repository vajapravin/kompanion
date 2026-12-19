"""Unit tests for SessionClock pause/resume timeline and markers (FR-10, FR-22, AT-03)."""

from __future__ import annotations

import pytest

from interview_companion.capture.clock import SessionClock


class FakeTime:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def test_clock_excludes_paused_intervals_and_logs_markers() -> None:
    ft = FakeTime()
    clock = SessionClock(time_fn=ft)
    assert clock.elapsed_s() == 0.0

    clock.start()
    ft.advance(10.0)
    assert clock.elapsed_s() == 10.0

    m_pause = clock.pause()
    assert m_pause.kind == "pause"
    assert m_pause.session_time_s == 10.0
    ft.advance(25.0)
    assert clock.elapsed_s() == 10.0  # Frozen while paused

    m_resume = clock.resume()
    assert m_resume.kind == "resume"
    assert m_resume.session_time_s == 10.0
    ft.advance(5.0)
    m_q = clock.mark_question("Q2")
    assert m_q.session_time_s == 15.0

    total = clock.stop()
    assert total == 15.0
    assert [m.kind for m in clock.markers] == ["pause", "resume", "question_mark"]


def test_clock_invalid_transitions_raise() -> None:
    clock = SessionClock()
    with pytest.raises(RuntimeError):
        clock.pause()
    with pytest.raises(RuntimeError):
        clock.resume()
    clock.start()
    clock.pause()
    with pytest.raises(RuntimeError):
        clock.pause()
    # Stopping while paused closes cleanly
    assert clock.stop() >= 0.0
