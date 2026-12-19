"""Configuration management backed by TOML in the per-OS user data folder."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from platformdirs import user_data_dir
from pydantic import BaseModel, Field

APP_NAME = "interview_companion"

DEFAULT_WEIGHTS: dict[str, float] = {
    "relevance": 0.25,
    "specificity": 0.20,
    "structure": 0.15,
    "completeness": 0.25,
    "keyword_match": 0.15,
}

# Configurable per-1M-token USD pricing table for pre-flight budget estimation (NFR-17).
DEFAULT_MODEL_PRICING: dict[str, dict[str, float]] = {
    "claude-haiku-5-5": {"input": 1.0, "output": 5.0},
    "claude-sonnet-5-5": {"input": 3.0, "output": 15.0},
    "claude-sonnet-4-20250514": {"input": 3.0, "output": 15.0},
    "claude-haiku-4-5-20251001": {"input": 1.0, "output": 5.0},
}


class WeightsConfig(BaseModel):
    relevance: float = Field(default=0.25, ge=0.0)
    specificity: float = Field(default=0.20, ge=0.0)
    structure: float = Field(default=0.15, ge=0.0)
    completeness: float = Field(default=0.25, ge=0.0)
    keyword_match: float = Field(default=0.15, ge=0.0)

    def as_dict(self) -> dict[str, float]:
        return self.model_dump()


class AppConfig(BaseModel):
    data_dir: str = Field(default_factory=lambda: user_data_dir(APP_NAME))
    # Configurable Claude models (no secret keys ever stored here; NFR-09)
    segmentation_model: str = "claude-haiku-4-5-20251001"
    scoring_model: str = "claude-sonnet-4-20250514"
    debrief_model: str = "claude-sonnet-4-20250514"
    budget_usd: float = Field(default=2.0, gt=0.0)
    double_scoring: bool = False
    scrub_pii: bool = False

    # Transcription defaults
    whisper_model: Literal["tiny", "base", "small", "medium", "large-v3"] = "small"
    whisper_device: Literal["cpu", "cuda", "mps", "auto"] = "cpu"
    whisper_compute_type: str = "int8"
    custom_vocabulary: str = (
        "LoRA, QLoRA, KV cache, GQA, PagedAttention, RLHF, DPO, PPO, "
        "FlashAttention, MoE, speculative decoding, continuous batching, RAG"
    )

    # Capture & UI defaults
    candidate_track: Literal["mic", "system", "mixed"] = "mic"
    monitor_index: int = 1
    capture_width: int = 1280
    capture_fps: int = 10
    border_thickness: int = 4
    border_color_ready: str = "#22c55e"
    border_color_recording: str = "#ef4444"
    border_color_paused: str = "#f59e0b"
    control_bar_idle_hide_s: int = 0
    hotkey_record: str = "<ctrl>+<alt>+r"
    hotkey_pause: str = "<ctrl>+<alt>+p"
    hotkey_stop: str = "<ctrl>+<alt>+s"
    hotkey_mark_question: str = "<ctrl>+<alt>+q"

    # Data retention
    media_retention_days: int = Field(default=30, ge=0)
    delete_media_after_scoring: bool = False

    # Scoring weights
    weights: WeightsConfig = Field(default_factory=WeightsConfig)

    @property
    def data_path(self) -> Path:
        return Path(self.data_dir).expanduser()

    @property
    def config_path(self) -> Path:
        return self.data_path / "config.toml"


def _toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def save_config(cfg: AppConfig, path: Path | None = None) -> Path:
    target = path or cfg.config_path
    target.parent.mkdir(parents=True, exist_ok=True)
    data = cfg.model_dump()
    weights = data.pop("weights")
    lines = [f"{k} = {_toml_value(v)}" for k, v in data.items()]
    lines.append("")
    lines.append("[weights]")
    lines.extend(f"{k} = {_toml_value(v)}" for k, v in weights.items())
    lines.append("")
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def load_config(path: Path | None = None) -> AppConfig:
    target = path or (Path(user_data_dir(APP_NAME)) / "config.toml")
    if not target.exists():
        return AppConfig()
    with target.open("rb") as fh:
        raw = tomllib.load(fh)
    return AppConfig.model_validate(raw)
