"""CLI entrypoint implementing Appendix C commands (`doctor`, `process`, `rescore`, `review`)."""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import sys
import webbrowser
from pathlib import Path

from interview_companion.config import load_config
from interview_companion.pipeline.orchestrator import process_session
from interview_companion.secrets import has_api_key
from interview_companion.store import SessionStore


def run_doctor() -> int:
    from interview_companion.platform import get_platform_backend

    cfg = load_config()
    data_path = cfg.data_path
    probe_path = data_path if data_path.exists() else data_path.parent
    usage = shutil.disk_usage(probe_path if probe_path.exists() else Path.home())
    free_gb = round(usage.free / (1024**3), 2)
    backend = get_platform_backend()
    perms = backend.check_permissions()
    lb = backend.find_loopback_device()

    checks: dict[str, object] = {
        "platform": backend.name,
        "data_dir": str(data_path),
        "free_disk_gb": free_gb,
        "disk_ok": free_gb >= 2.0,
        "ffmpeg": shutil.which("ffmpeg") or "MISSING",
        "anthropic_api_key_configured": has_api_key(),
        "microphone_detected": perms.microphone,
        "screen_recording_perm": perms.screen_recording,
        "accessibility_perm": perms.accessibility,
        "loopback_detected": lb is not None,
        "loopback_device": lb.name if lb else None,
        "notes": perms.notes,
    }
    try:
        store = SessionStore(data_path)
        checks["sessions_count"] = len(store.list_sessions())
    except OSError as exc:
        checks["sessions_error"] = str(exc)

    print(json.dumps(checks, indent=2))
    return 0


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def cmd_review(session_id: str | None) -> int:
    import uvicorn

    from interview_companion.review.server import create_review_app

    cfg = load_config()
    store = SessionStore(cfg.data_path)
    app, token = create_review_app(store)
    port = _free_port()
    suffix = f"&session={session_id}" if session_id else ""
    url = f"http://127.0.0.1:{port}/?token={token}{suffix}"
    print(f"Review server running at: {url}")
    webbrowser.open(url)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="interview-companion")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("doctor", help="Check audio, FFmpeg, disk space, and API key status.")

    p_proc = sub.add_parser("process", help="Transcribe and score a saved session.")
    p_proc.add_argument("session_id")
    p_proc.add_argument("--mic", type=Path, default=None)
    p_proc.add_argument("--system", type=Path, default=None)
    p_proc.add_argument("--offline", action="store_true")

    p_rescore = sub.add_parser("rescore", help="Re-score a saved session with updated JD/weights.")
    p_rescore.add_argument("session_id")
    p_rescore.add_argument("--jd", type=str, default=None)
    p_rescore.add_argument("--re-segment", action="store_true")

    p_rev = sub.add_parser("review", help="Open the local token-authenticated review page.")
    p_rev.add_argument("session_id", nargs="?", default=None)

    sub.add_parser("list", help="List saved sessions.")
    p_del = sub.add_parser("delete", help="Delete a session and all of its media/results.")
    p_del.add_argument("session_id")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = load_config()

    if args.command == "doctor":
        return run_doctor()

    store = SessionStore(cfg.data_path)
    if args.command == "list":
        print(json.dumps(store.list_sessions(), indent=2))
        return 0
    if args.command == "delete":
        store.delete_session(args.session_id)
        print(f"Deleted session: {args.session_id}")
        return 0
    if args.command == "process":
        res = process_session(
            store,
            args.session_id,
            cfg,
            offline=args.offline,
            mic_audio=args.mic,
            system_audio=args.system,
        )
        print(
            json.dumps(
                {
                    "session_id": args.session_id,
                    "scored": res is not None,
                    "score": res.interview_score if res else None,
                },
                indent=2,
            )
        )
        return 0
    if args.command == "rescore":
        if args.jd is not None:
            meta = store.load_meta(args.session_id)
            meta.job_description = args.jd
            store.save_meta(meta)
        res = process_session(store, args.session_id, cfg, re_segment=args.re_segment)
        print(
            json.dumps(
                {
                    "session_id": args.session_id,
                    "scored": res is not None,
                    "score": res.interview_score if res else None,
                },
                indent=2,
            )
        )
        return 0
    if args.command == "review":
        return cmd_review(args.session_id)

    from interview_companion.ui.app import launch_companion

    return launch_companion()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
