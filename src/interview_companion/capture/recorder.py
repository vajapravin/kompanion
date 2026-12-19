"""60-second segmented recorder with pause markers, disk checks, crop fallback, and playback mux."""

from __future__ import annotations

import queue
import shutil
import subprocess
import threading
import wave
from pathlib import Path

import numpy as np

from interview_companion.capture.audio import SAMPLE_RATE, AudioCapturer
from interview_companion.capture.clock import SessionClock
from interview_companion.capture.screen import ScreenCapturer
from interview_companion.store import SessionStore

DEFAULT_SEGMENT_SECONDS = 60.0
MIN_FREE_DISK_GB = 2.0


def check_free_disk_gb(path: Path) -> float:
    probe = path if path.exists() else path.parent
    if not probe.exists():
        probe = Path.home()
    return round(shutil.disk_usage(probe).free / (1024**3), 2)


def build_video_filter(out_w: int, out_h: int, crop_px: int = 0) -> str:
    """Build FFmpeg -vf filter string, applying border crop fallback when requested (FR-02)."""
    if crop_px > 0:
        return f"crop=iw-{2 * crop_px}:ih-{2 * crop_px}:{crop_px}:{crop_px},scale={out_w}:{out_h}"
    return f"scale={out_w}:{out_h}"


def list_segment_files(media_dir: Path, prefix: str, suffix: str) -> list[Path]:
    if not media_dir.exists():
        return []
    return sorted(media_dir.glob(f"{prefix}_*{suffix}"))


def concat_media_segments(segments: list[Path], out_path: Path) -> Path | None:
    """Losslessly concatenate MKV or WAV segments using FFmpeg concat demuxer."""
    valid = [p for p in segments if p.exists() and p.stat().st_size > 0]
    if not valid:
        return None
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    list_file = out_path.with_suffix(".concat.txt")
    lines = [f"file '{p.resolve().as_posix()}'" for p in valid]
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_file),
                "-c",
                "copy",
                str(out_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return out_path
    finally:
        list_file.unlink(missing_ok=True)


def finalize_session_media(media_dir: Path) -> dict[str, Path | None]:
    """Join 60s segments into mic.wav, system.wav, and a muxed playback.mp4 for review seeking."""
    screen_segs = list_segment_files(media_dir, "screen", ".mkv")
    mic_segs = list_segment_files(media_dir, "mic", ".wav")
    sys_segs = list_segment_files(media_dir, "system", ".wav")

    video_joined = concat_media_segments(screen_segs, media_dir / "screen_joined.mkv")
    mic_joined = concat_media_segments(mic_segs, media_dir / "mic.wav")
    sys_joined = concat_media_segments(sys_segs, media_dir / "system.wav")

    playback_path: Path | None = None
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg and video_joined:
        target = media_dir / "playback.mp4"
        cmd = [ffmpeg, "-y", "-i", str(video_joined)]
        if mic_joined and sys_joined:
            cmd += [
                "-i",
                str(mic_joined),
                "-i",
                str(sys_joined),
                "-filter_complex",
                "[1:a][2:a]amix=inputs=2:duration=longest:dropout_transition=0[aout]",
                "-map",
                "0:v",
                "-map",
                "[aout]",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
            ]
        elif mic_joined or sys_joined:
            audio_src = mic_joined or sys_joined
            assert audio_src is not None
            cmd += [
                "-i",
                str(audio_src),
                "-map",
                "0:v",
                "-map",
                "1:a",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
            ]
        else:
            cmd += ["-c:v", "copy", "-movflags", "+faststart"]
        cmd.append(str(target))
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if res.returncode == 0:
            playback_path = target
            video_joined.unlink(missing_ok=True)
        else:
            playback_path = video_joined

    return {"mic": mic_joined, "system": sys_joined, "playback": playback_path}


class _WavSegmentWriter:
    """Writes mono 16 kHz int16 PCM into numbered ~60s WAV segments."""

    def __init__(
        self, media_dir: Path, prefix: str, segment_seconds: float, sample_rate: int = SAMPLE_RATE
    ) -> None:
        self.media_dir = media_dir
        self.prefix = prefix
        self.max_frames = max(1, int(segment_seconds * sample_rate))
        self.sample_rate = sample_rate
        self._seg_index = 0
        self._frames_in_seg = 0
        self._wf: wave.Wave_write | None = None

    def _rotate(self) -> None:
        self.close()
        self._seg_index += 1
        self._frames_in_seg = 0
        path = self.media_dir / f"{self.prefix}_{self._seg_index:04d}.wav"
        wf = wave.open(str(path), "wb")
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(self.sample_rate)
        self._wf = wf

    def write(self, pcm_int16: np.ndarray) -> None:
        if self._wf is None or self._frames_in_seg >= self.max_frames:
            self._rotate()
        assert self._wf is not None
        self._wf.writeframes(pcm_int16.astype(np.int16).tobytes())
        self._frames_in_seg += int(pcm_int16.size)

    def close(self) -> None:
        if self._wf is not None:
            self._wf.close()
            self._wf = None


class SessionRecorder:
    """Orchestrates synchronized screen + mic + system-audio 60s segmented recording."""

    def __init__(
        self,
        store: SessionStore,
        session_id: str,
        *,
        monitor_index: int = 1,
        width: int = 1280,
        fps: int = 10,
        crop_px: int = 0,
        segment_seconds: float = DEFAULT_SEGMENT_SECONDS,
        mic_device_index: int | None = None,
        system_device_index: int | None = None,
        enable_screen: bool = True,
    ) -> None:
        self.store = store
        self.session_id = session_id
        self.media_dir = store.session_dir(session_id) / "media"
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.width = width
        self.fps = max(1, fps)
        self.crop_px = max(0, crop_px)
        self.segment_seconds = segment_seconds
        self.enable_screen = enable_screen

        self.clock = SessionClock()
        self.screen = (
            ScreenCapturer(monitor_index=monitor_index, fps=self.fps) if enable_screen else None
        )
        self.mic = (
            AudioCapturer(device_index=mic_device_index) if mic_device_index is not None else None
        )
        self.system = (
            AudioCapturer(device_index=system_device_index)
            if system_device_index is not None
            else None
        )

        self._stop_evt = threading.Event()
        self._threads: list[threading.Thread] = []
        self._ff_proc: subprocess.Popen[bytes] | None = None
        self._seg_index = 0
        self._frames_in_seg = 0

    def _open_video_segment(self, cap_w: int, cap_h: int) -> None:
        self._close_video_segment()
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return
        self._seg_index += 1
        self._frames_in_seg = 0
        out_w = self.width
        out_h = int(round(cap_h * (out_w / max(cap_w, 1))))
        out_h -= out_h % 2
        out_path = self.media_dir / f"screen_{self._seg_index:04d}.mkv"
        vf = build_video_filter(out_w, max(2, out_h), self.crop_px)
        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgra",
            "-s",
            f"{cap_w}x{cap_h}",
            "-r",
            str(self.fps),
            "-i",
            "-",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "28",
            "-pix_fmt",
            "yuv420p",
            str(out_path),
        ]
        self._ff_proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

    def _close_video_segment(self) -> None:
        if self._ff_proc is not None:
            try:
                if self._ff_proc.stdin:
                    self._ff_proc.stdin.close()
                self._ff_proc.wait(timeout=10)
            except Exception:
                self._ff_proc.kill()
            self._ff_proc = None

    def _video_writer_loop(self) -> None:
        assert self.screen is not None
        max_frames = max(1, int(self.segment_seconds * self.fps))
        while True:
            try:
                item = self.screen.frame_queue.get(timeout=0.25)
            except queue.Empty:
                if self._stop_evt.is_set():
                    break
                continue
            if item is None:
                break
            raw_bytes, cap_w, cap_h = item
            if self._ff_proc is None or self._frames_in_seg >= max_frames:
                self._open_video_segment(cap_w, cap_h)
            if self._ff_proc and self._ff_proc.stdin:
                try:
                    self._ff_proc.stdin.write(raw_bytes)
                    self._frames_in_seg += 1
                except BrokenPipeError:
                    self._close_video_segment()
        self._close_video_segment()

    def _audio_writer_loop(self, capturer: AudioCapturer, prefix: str) -> None:
        writer = _WavSegmentWriter(self.media_dir, prefix, self.segment_seconds)
        try:
            while True:
                try:
                    chunk = capturer.chunk_queue.get(timeout=0.25)
                except queue.Empty:
                    if self._stop_evt.is_set():
                        break
                    continue
                if chunk is None:
                    break
                writer.write(chunk)
        finally:
            writer.close()

    def start(self) -> None:
        self._stop_evt.clear()
        self.clock.start()
        meta = self.store.load_meta(self.session_id)
        meta.state = "recording"
        self.store.save_meta(meta)

        if self.screen:
            self.screen.start()
            t = threading.Thread(target=self._video_writer_loop, name="video-writer", daemon=True)
            self._threads.append(t)
            t.start()
        if self.mic:
            self.mic.start()
            t = threading.Thread(
                target=self._audio_writer_loop,
                args=(self.mic, "mic"),
                name="mic-writer",
                daemon=True,
            )
            self._threads.append(t)
            t.start()
        if self.system:
            self.system.start()
            t = threading.Thread(
                target=self._audio_writer_loop,
                args=(self.system, "system"),
                name="sys-writer",
                daemon=True,
            )
            self._threads.append(t)
            t.start()

    def pause(self) -> None:
        self.clock.pause()
        if self.screen:
            self.screen.pause()
        if self.mic:
            self.mic.pause()
        if self.system:
            self.system.pause()
        self.store.save_markers(self.session_id, self.clock.markers)
        meta = self.store.load_meta(self.session_id)
        meta.state = "paused"
        self.store.save_meta(meta)

    def resume(self) -> None:
        self.clock.resume()
        if self.screen:
            self.screen.resume()
        if self.mic:
            self.mic.resume()
        if self.system:
            self.system.resume()
        self.store.save_markers(self.session_id, self.clock.markers)
        meta = self.store.load_meta(self.session_id)
        meta.state = "recording"
        self.store.save_meta(meta)

    def mark_question(self) -> None:
        self.clock.mark_question()
        self.store.save_markers(self.session_id, self.clock.markers)

    def stop(self, *, finalize: bool = True) -> dict[str, Path | None]:
        self._stop_evt.set()
        self.clock.stop()
        if self.screen:
            self.screen.stop()
        if self.mic:
            self.mic.stop()
        if self.system:
            self.system.stop()
        for t in self._threads:
            t.join(timeout=10.0)
        self._threads.clear()
        self.store.save_markers(self.session_id, self.clock.markers)

        outputs = finalize_session_media(self.media_dir) if finalize else {}
        meta = self.store.load_meta(self.session_id)
        meta.state = "recorded"
        self.store.save_meta(meta)
        return outputs

    @property
    def mic_level(self) -> float:
        return self.mic.level if self.mic else 0.0

    @property
    def system_level(self) -> float:
        return self.system.level if self.system else 0.0

    @property
    def dropped_frames(self) -> int:
        return self.screen.dropped_frames if self.screen else 0
