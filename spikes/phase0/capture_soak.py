"""Phase 0 spike: screen + mic + system-audio capture & FFmpeg encoding benchmark.

Checks FR-08, FR-09, NFR-01 (<15% of 1 CPU core), NFR-05 (<500 MB/hr).

Usage:
  python spikes/phase0/capture_soak.py --list-devices
  python spikes/phase0/capture_soak.py --duration 15
  python spikes/phase0/capture_soak.py --duration 15 --video-only   # if mic permission not yet granted
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import mss
import numpy as np
import psutil
import sounddevice as sd
import soundfile as sf
from PIL import Image

OUT_DIR = Path(__file__).parent / "out"
TARGET_WIDTH = 1280
TARGET_FPS = 10
SAMPLE_RATE = 16000


def list_audio_devices() -> dict:
    devices = sd.query_devices()
    entries = []
    loopback_candidates = []
    for idx, dev in enumerate(devices):
        name = str(dev["name"])
        entry = {
            "index": idx,
            "name": name,
            "max_input_channels": int(dev["max_input_channels"]),
            "max_output_channels": int(dev["max_output_channels"]),
            "default_samplerate": float(dev["default_samplerate"]),
        }
        entries.append(entry)
        low = name.lower()
        if any(k in low for k in ("blackhole", "loopback", "soundflower", "vb-cable", "stereo mix")):
            if entry["max_input_channels"] > 0:
                loopback_candidates.append(entry)
    return {
        "default_input": sd.default.device[0],
        "default_output": sd.default.device[1],
        "loopback_candidates": loopback_candidates,
        "devices": entries,
    }


def record_audio_track(device_index: int, duration: float, out_path: Path, stats: dict) -> None:
    chunks: list[np.ndarray] = []
    try:
        info = sd.query_devices(device_index)
        channels = min(1, int(info["max_input_channels"]))
        if channels <= 0:
            stats["error"] = f"Device {device_index} has no input channels"
            return

        def callback(indata, frames, _time_info, status) -> None:
            if status:
                stats["status_warnings"] = stats.get("status_warnings", 0) + 1
            chunks.append(indata.copy())

        with sd.InputStream(
            device=device_index,
            samplerate=SAMPLE_RATE,
            channels=channels,
            dtype="int16",
            callback=callback,
        ):
            time.sleep(duration)

        if chunks:
            data = np.concatenate(chunks, axis=0)
            sf.write(str(out_path), data, SAMPLE_RATE, subtype="PCM_16")
            rms = float(np.sqrt(np.mean((data.astype(np.float32) / 32768.0) ** 2)))
            stats["frames"] = int(data.shape[0])
            stats["seconds"] = round(data.shape[0] / SAMPLE_RATE, 2)
            stats["rms"] = round(rms, 5)
            stats["bytes"] = out_path.stat().st_size
        else:
            stats["error"] = "No audio frames received (check macOS Microphone permission)"
    except Exception as exc:
        stats["error"] = str(exc)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--duration", type=float, default=15.0, help="Duration in seconds")
    parser.add_argument("--fps", type=int, default=TARGET_FPS)
    parser.add_argument("--width", type=int, default=TARGET_WIDTH)
    parser.add_argument("--encoder", default="libx264", help="libx264 or h264_videotoolbox")
    parser.add_argument("--video-only", action="store_true")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dev_info = list_audio_devices()
    if args.list_devices:
        print(json.dumps(dev_info, indent=2))
        return 0

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("ERROR: ffmpeg not found on PATH", file=sys.stderr)
        return 2

    with mss.mss() as sct:
        mon = sct.monitors[1]
        src_w, src_h = mon["width"], mon["height"]
        # Grab once to confirm real pixel dimensions (Retina 2x scaling on macOS)
        sample = np.array(sct.grab(mon))
        cap_h, cap_w = sample.shape[:2]

    out_w = args.width
    out_h = int(round(cap_h * (out_w / cap_w)))
    out_h -= out_h % 2  # H.264 requires even height

    mkv_path = OUT_DIR / "soak_screen.mkv"
    cmd = [
        ffmpeg,
        "-y",
        "-f", "rawvideo",
        "-pix_fmt", "bgra",
        "-s", f"{cap_w}x{cap_h}",
        "-r", str(args.fps),
        "-i", "-",
        "-vf", f"scale={out_w}:{out_h}",
        "-c:v", args.encoder,
    ]
    if args.encoder == "libx264":
        cmd += ["-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p"]
    else:
        cmd += ["-b:v", "600k", "-pix_fmt", "yuv420p"]
    cmd.append(str(mkv_path))

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    mic_stats: dict = {"skipped": args.video_only}
    sys_stats: dict = {"skipped": True}
    threads: list[threading.Thread] = []

    if not args.video_only and dev_info["default_input"] is not None:
        t_mic = threading.Thread(
            target=record_audio_track,
            args=(int(dev_info["default_input"]), args.duration, OUT_DIR / "soak_mic.wav", mic_stats),
            daemon=True,
        )
        threads.append(t_mic)
        t_mic.start()

    if not args.video_only and dev_info["loopback_candidates"]:
        lb_idx = int(dev_info["loopback_candidates"][0]["index"])
        sys_stats = {"device": dev_info["loopback_candidates"][0]["name"]}
        t_sys = threading.Thread(
            target=record_audio_track,
            args=(lb_idx, args.duration, OUT_DIR / "soak_system.wav", sys_stats),
            daemon=True,
        )
        threads.append(t_sys)
        t_sys.start()

    self_proc = psutil.Process()
    ff_proc = psutil.Process(proc.pid)
    self_proc.cpu_percent(None)
    ff_proc.cpu_percent(None)
    cpu_samples: list[float] = []

    t0 = time.monotonic()
    frame_interval = 1.0 / args.fps
    frames_written = 0
    dropped_frames = 0
    next_tick = t0

    with mss.mss() as sct:
        mon = sct.monitors[1]
        while True:
            now = time.monotonic()
            if now - t0 >= args.duration:
                break
            if now < next_tick:
                time.sleep(min(next_tick - now, 0.01))
                continue

            raw = sct.grab(mon)
            # Zero-copy BGRA bytes piped straight to FFmpeg (let FFmpeg scale & convert)
            proc.stdin.write(raw.raw)
            frames_written += 1

            next_tick += frame_interval
            behind = time.monotonic() - next_tick
            if behind > frame_interval:
                missed = int(behind // frame_interval)
                dropped_frames += missed
                next_tick += missed * frame_interval

            if frames_written % args.fps == 0:
                c = self_proc.cpu_percent(None)
                try:
                    c += ff_proc.cpu_percent(None)
                except psutil.NoSuchProcess:
                    pass
                cpu_samples.append(c)

    elapsed = time.monotonic() - t0
    proc.stdin.close()
    stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    rc = proc.wait(timeout=15)

    for t in threads:
        t.join(timeout=5)

    mkv_bytes = mkv_path.stat().st_size if mkv_path.exists() else 0
    mb_per_hour = round((mkv_bytes / max(elapsed, 0.001)) * 3600 / (1024 * 1024), 1)
    target_frames = int(round(args.duration * args.fps))
    report = {
        "os": platform.platform(),
        "duration_s": round(elapsed, 2),
        "encoder": args.encoder,
        "logical_screen": [src_w, src_h],
        "captured_px": [cap_w, cap_h],
        "encoded_px": [out_w, out_h],
        "ffmpeg_returncode": rc,
        "frames_written": frames_written,
        "target_frames": target_frames,
        "dropped_frames": dropped_frames,
        "cpu_pct_of_one_core_avg": round(sum(cpu_samples) / max(len(cpu_samples), 1), 1),
        "cpu_pct_of_one_core_max": round(max(cpu_samples, default=0.0), 1),
        "mkv_bytes": mkv_bytes,
        "projected_video_mb_per_hour": mb_per_hour,
        "mic_track": mic_stats,
        "system_audio_track": sys_stats,
        "loopback_device_detected": bool(dev_info["loopback_candidates"]),
        "nfr01_cpu_target_met": (sum(cpu_samples) / max(len(cpu_samples), 1)) < 15.0,
        "nfr05_size_target_met": mb_per_hour < 500.0,
    }
    if rc != 0:
        report["ffmpeg_stderr_tail"] = stderr[-800:]

    (OUT_DIR / "capture_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0 if rc == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
