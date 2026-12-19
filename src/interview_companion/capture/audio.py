"""Audio input stream wrapper with live RMS level meters (FR-06, FR-09)."""

from __future__ import annotations

import queue
import threading

import numpy as np

SAMPLE_RATE = 16_000


class AudioCapturer:
    """Captures mono 16 kHz PCM int16 audio into a bounded queue with live RMS level."""

    def __init__(
        self,
        *,
        device_index: int | None,
        sample_rate: int = SAMPLE_RATE,
        queue_size: int = 200,
    ) -> None:
        self.device_index = device_index
        self.sample_rate = sample_rate
        self.chunk_queue: queue.Queue[np.ndarray | None] = queue.Queue(maxsize=queue_size)
        self._stop_evt = threading.Event()
        self._paused_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._rms: float = 0.0
        self.dropped_chunks = 0
        self.error: str = ""

    @property
    def level(self) -> float:
        """Normalized RMS level in [0.0, 1.0] for UI level meters."""
        return min(1.0, self._rms * 4.5)

    def _push_chunk(self, mono_int16: np.ndarray) -> None:
        if mono_int16.size == 0:
            return
        flt = mono_int16.astype(np.float32) / 32768.0
        self._rms = float(np.sqrt(np.mean(flt * flt)))
        if self._paused_evt.is_set():
            return
        try:
            self.chunk_queue.put_nowait(mono_int16.copy())
        except queue.Full:
            self.dropped_chunks += 1

    def start(self) -> None:
        self._stop_evt.clear()
        self._paused_evt.clear()
        self._rms = 0.0
        self.dropped_chunks = 0
        self.error = ""
        self._thread = threading.Thread(
            target=self._run, name=f"audio-{self.device_index}", daemon=True
        )
        self._thread.start()

    def pause(self) -> None:
        self._paused_evt.set()
        self._rms = 0.0

    def resume(self) -> None:
        self._paused_evt.clear()

    def stop(self) -> None:
        self._stop_evt.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        try:
            self.chunk_queue.put_nowait(None)
        except queue.Full:
            pass

    def _run(self) -> None:
        if self.device_index == -1:
            self._run_windows_wasapi()
            return
        try:
            import sounddevice as sd

            def callback(indata, _frames, _time_info, _status) -> None:
                mono = indata[:, 0] if indata.ndim > 1 else indata
                self._push_chunk(mono)

            with sd.InputStream(
                device=self.device_index,
                samplerate=self.sample_rate,
                channels=1,
                dtype="int16",
                blocksize=1600,
                callback=callback,
            ):
                while not self._stop_evt.is_set():
                    self._stop_evt.wait(0.05)
        except Exception as exc:
            self.error = str(exc)

    def _run_windows_wasapi(self) -> None:
        try:
            import soundcard as sc  # type: ignore[import-not-found]

            spk = sc.default_speaker()
            mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
            with mic.recorder(samplerate=self.sample_rate, channels=1) as rec:
                while not self._stop_evt.is_set():
                    data = rec.record(numframes=1600)
                    pcm = np.clip(data[:, 0] * 32767.0, -32768, 32767).astype(np.int16)
                    self._push_chunk(pcm)
        except Exception as exc:
            self.error = str(exc)
