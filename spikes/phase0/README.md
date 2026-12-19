# Phase 0 Feasibility Spike

Throwaway scripts to validate Gate 0 (go / no-go) on macOS 15+ and Windows 10/11 before building the full application.

## Scripts

1. **`overlay_exclusion.py`** (AT-01, AT-02, FR-01, FR-02)
   - Automated `mss` capture exclusion probe (saves PNGs + JSON in `out/`):
     ```bash
     .venv/bin/python spikes/phase0/overlay_exclusion.py
     ```
   - Interactive test for click-through (AT-01) and Zoom / Meet / QuickTime screen sharing (AT-02):
     ```bash
     .venv/bin/python spikes/phase0/overlay_exclusion.py --interactive
     ```

2. **`capture_soak.py`** (FR-08, FR-09, NFR-01, NFR-05)
   - List audio input/output & loopback candidates:
     ```bash
     .venv/bin/python spikes/phase0/capture_soak.py --list-devices
     ```
   - 15-second capture & FFmpeg H.264 benchmark (pass `--duration 3600` for full 60-min soak):
     ```bash
     .venv/bin/python spikes/phase0/capture_soak.py --duration 15
     ```

3. **`whisper_bench.py`** (NFR-03, AT-07)
   - Benchmark `faster-whisper` CPU `int8` RTF and WER on synthetic English audio:
     ```bash
     .venv/bin/python spikes/phase0/whisper_bench.py --models tiny base small
     ```

4. **`claude_score_probe.py`** (FR-24, NFR-10)
   - Dry run (schema + token estimate, no API call):
     ```bash
     .venv/bin/python spikes/phase0/claude_score_probe.py --dry-run
     ```
   - Live run (requires `ANTHROPIC_API_KEY` or OS Keychain entry):
     ```bash
     .venv/bin/python spikes/phase0/claude_score_probe.py --model <model-id>
     ```

## Gate 0 Exit Criteria

- Overlay absent from captured video and shared screen (or crop fallback + warning confirmed).
- Capture runs cleanly without frame drops, `<15%` of 1 CPU core, `<500 MB/hr`.
- Whisper `small` (or chosen default) projects `<=60 min` for a 60-min interview on CPU.
- Claude forced-tool-use scores 10 sample answers plausibly and flags the prompt-injection item.
