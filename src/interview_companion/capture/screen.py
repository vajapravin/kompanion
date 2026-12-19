"""Threaded screen capture feeding a bounded queue so disk I/O never blocks UI (FR-08, NFR-02)."""

from __future__ import annotations

import queue
import threading
import time

import mss


class ScreenCapturer:
    """Grabs frames from a chosen monitor into a bounded queue at a target FPS."""

    def __init__(
        self,
        *,
        monitor_index: int = 1,
        fps: int = 10,
        queue_size: int = 30,
    ) -> None:
        self.monitor_index = monitor_index
        self.fps = max(1, fps)
        self.frame_queue: queue.Queue[tuple[bytes, int, int] | None] = queue.Queue(
            maxsize=queue_size
        )
        self._stop_evt = threading.Event()
        self._paused_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self.dropped_frames = 0
        self.captured_frames = 0
        self.capture_size: tuple[int, int] = (0, 0)
        self.error: str = ""

    def probe_size(self) -> tuple[int, int]:
        with mss.MSS() as sct:
            idx = min(self.monitor_index, len(sct.monitors) - 1)
            mon = sct.monitors[idx]
            raw = sct.grab(mon)
            self.capture_size = (raw.width, raw.height)
            return self.capture_size

    def start(self) -> None:
        self._stop_evt.clear()
        self._paused_evt.clear()
        self.dropped_frames = 0
        self.captured_frames = 0
        self.error = ""
        self._thread = threading.Thread(target=self._run, name="screen-capture", daemon=True)
        self._thread.start()

    def pause(self) -> None:
        self._paused_evt.set()

    def resume(self) -> None:
        self._paused_evt.clear()

    def stop(self) -> None:
        self._stop_evt.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        try:
            self.frame_queue.put_nowait(None)
        except queue.Full:
            pass

    def _run(self) -> None:
        interval = 1.0 / self.fps
        try:
            with mss.MSS() as sct:
                idx = min(self.monitor_index, len(sct.monitors) - 1)
                mon = sct.monitors[idx]
                next_tick = time.monotonic()
                while not self._stop_evt.is_set():
                    if self._paused_evt.is_set():
                        time.sleep(0.05)
                        next_tick = time.monotonic()
                        continue
                    now = time.monotonic()
                    if now < next_tick:
                        time.sleep(min(next_tick - now, 0.01))
                        continue
                    raw = sct.grab(mon)
                    self.capture_size = (raw.width, raw.height)
                    item = (bytes(raw.raw), raw.width, raw.height)
                    try:
                        self.frame_queue.put_nowait(item)
                        self.captured_frames += 1
                    except queue.Full:
                        self.dropped_frames += 1
                    next_tick += interval
                    behind = time.monotonic() - next_tick
                    if behind > interval:
                        missed = int(behind // interval)
                        self.dropped_frames += missed
                        next_tick += missed * interval
        except Exception as exc:
            self.error = str(exc)
