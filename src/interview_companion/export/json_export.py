"""JSON report export (FR-33)."""

from __future__ import annotations

from pathlib import Path

from interview_companion.models import SessionResult


def export_json_report(result: SessionResult, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return output_path
