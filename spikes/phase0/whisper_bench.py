"""Phase 0 spike: faster-whisper CPU speed & WER benchmark (NFR-03, AT-07).

Synthesizes a short English mock-interview clip via edge-tts (or accepts --audio),
transcribes with faster-whisper on CPU (int8 + VAD + word timestamps), and reports:
  - real-time factor (RTF) and projected 60-minute runtime vs NFR-03 (<= 60 min)
  - word error rate (WER) vs AT-07 (<= 10%)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from pathlib import Path

OUT_DIR = Path(__file__).parent / "out"

SCRIPT = (
    "Explain the KV cache and why it matters for large language model inference. "
    "During autoregressive decoding, each new token attends to the keys and values of all previous tokens. "
    "Instead of recomputing those projections at every step, we cache the key and value tensors in GPU memory. "
    "Memory grows linearly with sequence length, batch size, number of layers, and key-value heads. "
    "Techniques such as grouped query attention and PagedAttention reduce memory usage and fragmentation, "
    "which improves latency and serving throughput under continuous batching."
)


def normalize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def wer(ref_words: list[str], hyp_words: list[str]) -> float:
    """Standard Levenshtein word error rate."""
    n, m = len(ref_words), len(hyp_words)
    if n == 0:
        return 0.0 if m == 0 else 1.0
    dp = list(range(m + 1))
    for i in range(1, n + 1):
        prev = dp[0]
        dp[0] = i
        for j in range(1, m + 1):
            cur = dp[j]
            cost = 0 if ref_words[i - 1] == hyp_words[j - 1] else 1
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + cost)
            prev = cur
    return dp[m] / n


async def synthesize_sample(out_path: Path) -> None:
    import edge_tts

    comm = edge_tts.Communicate(SCRIPT, voice="en-US-AriaNeural")
    await comm.save(str(out_path))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=["tiny", "base", "small"])
    parser.add_argument("--audio", type=Path, default=None, help="Optional existing audio file")
    parser.add_argument("--compute-type", default="int8")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    audio_path = args.audio or (OUT_DIR / "whisper_sample.mp3")
    has_ref = args.audio is None

    if not audio_path.exists():
        print(f"Synthesizing sample interview audio to {audio_path}...")
        asyncio.run(synthesize_sample(audio_path))

    from faster_whisper import WhisperModel
    import shutil
    import subprocess
    import soundfile as sf

    # Decode to 16 kHz mono float32 WAV via ffmpeg to avoid PyAV 19 metadata_errors incompatibility in faster-whisper 1.2.1
    decoded_wav = OUT_DIR / "whisper_sample_16k.wav"
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        subprocess.run(
            [ffmpeg, "-y", "-i", str(audio_path), "-ac", "1", "-ar", "16000", "-f", "wav", str(decoded_wav)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        audio_input, _sr = sf.read(str(decoded_wav), dtype="float32")
    else:
        audio_input = str(audio_path)

    results = []
    ref_words = normalize(SCRIPT)

    for model_name in args.models:
        t_load = time.monotonic()
        model = WhisperModel(model_name, device="cpu", compute_type=args.compute_type)
        load_s = round(time.monotonic() - t_load, 2)

        t0 = time.monotonic()
        segments, info = model.transcribe(
            audio_input,
            language="en",
            vad_filter=True,
            word_timestamps=True,
            initial_prompt="KV cache, grouped query attention, PagedAttention, LoRA, RLHF, continuous batching",
        )
        texts = []
        word_count = 0
        for seg in segments:
            texts.append(seg.text.strip())
            word_count += len(seg.words or [])
        elapsed_s = time.monotonic() - t0
        audio_dur = float(info.duration or 0.001)
        rtf = elapsed_s / audio_dur
        projected_60m_min = round(rtf * 60.0, 2)
        transcript = " ".join(texts)

        entry = {
            "model": model_name,
            "compute_type": args.compute_type,
            "load_s": load_s,
            "audio_duration_s": round(audio_dur, 2),
            "transcribe_s": round(elapsed_s, 2),
            "rtf": round(rtf, 3),
            "projected_60min_audio_minutes": projected_60m_min,
            "nfr03_target_met": projected_60m_min <= 60.0,
            "word_count": word_count,
            "transcript": transcript,
        }
        if has_ref:
            score = wer(ref_words, normalize(transcript))
            entry["wer"] = round(score, 4)
            entry["at07_target_met"] = score <= 0.10
        results.append(entry)
        print(f"[{model_name}] RTF={rtf:.3f} (60m-> {projected_60m_min}m), WER={entry.get('wer')}")

    (OUT_DIR / "whisper_report.json").write_text(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
