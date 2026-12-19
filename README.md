# AI Interview Companion (`kompanion`)

Local-first Python desktop companion that records mock interviews, transcribes locally with `faster-whisper`, segments and scores answers on five criteria with Claude, writes results to a copy of your Excel question bank, and serves a local token-protected review web UI.

## Quick Setup (under 10 minutes)

### 1. Python Environment

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev,transcribe,desktop]"
# Optional mixed-audio diarisation & voice enrolment (Apache-2.0 SpeechBrain):
# pip install -e ".[diarize]"
```

### 2. Platform Audio & FFmpeg

**macOS 13+**
```bash
brew install ffmpeg
brew install --cask blackhole-2ch  # reboot macOS afterward
```
After rebooting, open **Audio MIDI Setup** and create a **Multi-Output Device** combining your headphones/speakers and `BlackHole 2ch`, then grant **Screen Recording**, **Microphone**, and (for global hotkeys) **Accessibility** permissions in System Settings > Privacy & Security.

**Windows 10 (2004+) / Windows 11**
```powershell
winget install Gyan.FFmpeg
pip install -e ".[windows]"        # installs soundcard (WASAPI loopback) + dxcam
```

### 3. Store Anthropic API Key in OS Keychain

```bash
python -c "import getpass, keyring; keyring.set_password('interview_companion', 'anthropic_api_key', getpass.getpass('API key: '))"
```

## Usage

```bash
python -m interview_companion                        # launch desktop companion (border + control bar)
python -m interview_companion doctor                 # check mic, loopback, FFmpeg, disk, permissions, API key
python -m interview_companion list                   # list saved sessions
python -m interview_companion process <session_id>   # transcribe & score a session (--offline to queue)
python -m interview_companion rescore <session_id>   # re-score with updated JD or --re-segment
python -m interview_companion review [session_id]    # open local token-protected review UI
python -m interview_companion delete <session_id>    # permanently delete session & media
```

### Default Global Hotkeys
- Record: `<ctrl>+<alt>+r`
- Pause / Resume: `<ctrl>+<alt>+p`
- Stop: `<ctrl>+<alt>+s`
- Mark Question Start: `<ctrl>+<alt>+q`

## Calibration (Gate 3)

After scoring >=30 answers in the review UI (or building a JSON calibration set):

```bash
python scripts/calibrate.py golden.json --evaluate-saved   # offline stats
python scripts/calibrate.py golden.json --budget 1.5       # live replay
```

## Tests & Linting

```bash
ruff check src tests scripts
ruff format --check src tests scripts
pytest tests/unit tests/contract tests/integration \
  --cov=interview_companion.pipeline.segment \
  --cov=interview_companion.pipeline.score \
  --cov=interview_companion.pipeline.workbook \
  --cov-report=term-missing --cov-fail-under=80
```

## Disclaimer

Scores are AI-generated estimates for mock-interview practice only and must not be used for hiring decisions. Raw audio and video never leave your machine; only transcript text and the job description are sent to the Claude API.
