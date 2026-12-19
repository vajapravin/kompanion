# Third-Party Notices

AI Interview Companion uses open-source libraries locally and calls the commercial Anthropic Claude API strictly for transcript-text segmentation, scoring, and debrief generation (user's own API key).

## Python Dependencies

| Package | Purpose | Licence |
| --- | --- | --- |
| `anthropic` | Claude API SDK | MIT |
| `pydantic` | Schema validation | MIT |
| `fastapi` | Local review web server | MIT |
| `uvicorn` | ASGI server for review UI | BSD-3-Clause |
| `openpyxl` | Excel `.xlsx` read/write | MIT |
| `rapidfuzz` | Fuzzy question pre-matching | MIT |
| `keyring` | OS keychain secret storage | MIT |
| `platformdirs` | Per-OS config/data directories | MIT |
| `numpy` | Audio array math | BSD-3-Clause |
| `soundfile` | PCM/WAV audio reading & writing | BSD-3-Clause |
| `faster-whisper` / `ctranslate2` | Local Whisper transcription | MIT |
| `speechbrain` / `torch` (optional `diarize` extra) | Mixed-audio speaker diarisation (Phase 3) | Apache-2.0 / BSD-3-Clause |
| `PySide6` (Qt for Python) | Desktop overlay, control bar, settings (Phase 2) | LGPL-3.0 |
| `mss` | Screen capture (Phase 2) | MIT |
| `sounddevice` | Mic & loopback audio capture (Phase 2) | MIT |
| `pyobjc-framework-Cocoa` (macOS) | Overlay capture exclusion (Phase 2) | MIT |
| `pynput` | Global hotkeys (Phase 4) | LGPL-3.0 |
| `soundcard` (Windows) | WASAPI loopback capture (Phase 2) | BSD-3-Clause |
| `dxcam` (Windows, optional) | Fast Windows screen capture (Phase 2) | MIT |
| `Pillow` | Image helper | HPND / MIT-CMU |
| `psutil` | CPU/memory diagnostics | BSD-3-Clause |
| `pytest` / `pytest-cov` / `ruff` / `httpx` | Dev testing & linting | MIT / BSD-3-Clause |

## System Tools & Models

| Component | Purpose | Licence Note |
| --- | --- | --- |
| OpenAI Whisper models (`tiny`/`base`/`small`) | Local speech-to-text weights | MIT |
| `ffmpeg` (Homebrew `ffmpeg 9.1_1` on dev Mac) | Audio/video decoding, encoding, muxing | LGPL/GPL — Homebrew default links `x264` (GPL). Suitable for local personal use; review LGPL build flags before distributing binaries. |
| BlackHole 2ch (optional macOS driver) | System-audio loopback device | GPL-3.0 (user-installed system driver, not bundled) |
| Anthropic Claude API | Text-only segmentation, scoring, debrief | Commercial API (user's own key & terms) |
