"""Core Pydantic v2 data schemas for sessions, transcripts, exchanges, scoring, and debrief."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

CriterionName = Literal[
    "relevance",
    "specificity",
    "structure",
    "completeness",
    "keyword_match",
]

CRITERIA: tuple[CriterionName, ...] = (
    "relevance",
    "specificity",
    "structure",
    "completeness",
    "keyword_match",
)

SpeakerRole = Literal["interviewer", "candidate", "unknown"]
QuestionType = Literal["technical", "behavioural", "introduction", "leadership", "other"]
SessionState = Literal[
    "created",
    "recording",
    "paused",
    "recorded",
    "processing",
    "queued_for_scoring",
    "scored",
    "error",
]


class Word(BaseModel):
    text: str
    start: float = Field(ge=0.0)
    end: float = Field(ge=0.0)
    speaker: SpeakerRole = "unknown"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    track: Literal["mic", "system", "mixed"] | None = None


class Marker(BaseModel):
    kind: Literal["pause", "resume", "question_mark"]
    session_time_s: float = Field(ge=0.0)
    monotonic_ts: float = 0.0
    note: str = ""


class QuestionItem(BaseModel):
    """Unified question-bank entry supporting both flat and section-grouped Excel layouts."""

    qid: str  # Stable ID: "Beginner#6" (section-grouped) or "28" (flat)
    local_num: int | None = None
    row_index: int
    sheet_name: str
    section: str = "General"
    topic: str = ""
    author: str = ""
    question: str
    key_points: list[str] = Field(default_factory=list)
    suggested_time_min: float | None = None
    question_type: QuestionType = "technical"


class Exchange(BaseModel):
    exchange_id: int
    start: float = Field(ge=0.0)
    end: float = Field(ge=0.0)
    question_text: str
    answer_text: str
    matched_qid: str | None = None
    section: str = "Unmatched"
    topic: str = ""
    question_type: QuestionType = "technical"
    source: Literal["auto", "marker", "manual"] = "auto"


class DeliveryMetrics(BaseModel):
    words: int = 0
    duration_s: float = 0.0
    wpm: float = 0.0
    fillers: int = 0
    filler_rate_per_min: float = 0.0
    longest_pause_s: float = 0.0
    numbers_mentioned: int = 0
    suggested_time_s: float | None = None
    time_vs_suggested: float | None = None


class CriterionScore(BaseModel):
    score: int = Field(ge=1, le=5)
    evidence: str = ""
    comment: str = ""
    evidence_flagged: bool = False


class StarFlags(BaseModel):
    situation: bool = False
    task: bool = False
    action: bool = False
    result: bool = False


class AnswerScoreRecord(BaseModel):
    exchange_id: int
    qid: str | None = None
    section: str = "Unmatched"
    topic: str = ""
    question_type: QuestionType = "technical"
    question_text: str = ""
    answer_text: str = ""
    start: float = 0.0
    end: float = 0.0
    status: Literal["scored", "unscored"] = "scored"
    unscored_reason: str = ""
    scores: dict[CriterionName, CriterionScore] = Field(default_factory=dict)
    star_flags: StarFlags | None = None
    covered_key_points: list[str] = Field(default_factory=list)
    missed_key_points: list[str] = Field(default_factory=list)
    matched_keywords: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    answer_score: float | None = None
    workbook_score: int | None = None
    metrics: DeliveryMetrics = Field(default_factory=DeliveryMetrics)
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    stronger_answer_outline: str = ""
    follow_up_question: str = ""
    injection_detected: bool = False
    injection_note: str = ""
    human_score: float | None = Field(default=None, ge=1.0, le=5.0)
    human_notes: str = ""


class Debrief(BaseModel):
    headline: str = ""
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    criterion_averages: dict[str, float] = Field(default_factory=dict)
    section_averages: dict[str, float] = Field(default_factory=dict)


class CalibrationStats(BaseModel):
    count: int = 0
    mae: float | None = None
    within_one_pct: float | None = None
    pearson_r: float | None = None
    spearman_r: float | None = None


class SessionMeta(BaseModel):
    id: str
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    candidate_name: str = ""
    candidate_track: Literal["mic", "system", "mixed"] = "mic"
    job_description: str = ""
    workbook_path: str | None = None
    sheet_name: str | None = None
    weights: dict[str, float] = Field(default_factory=dict)
    segmentation_model: str = ""
    scoring_model: str = ""
    debrief_model: str = ""
    consent_confirmed: bool = False
    consent_timestamp: str | None = None
    state: SessionState = "created"
    last_error: str = ""
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    media_deleted_at: str | None = None


class SessionResult(BaseModel):
    session_id: str
    generated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    disclaimer: str = (
        "Scores are AI-generated estimates for mock-interview practice only and must not "
        "be used for hiring decisions."
    )
    interview_score: float | None = None
    answers: list[AnswerScoreRecord] = Field(default_factory=list)
    debrief: Debrief = Field(default_factory=Debrief)
    calibration: CalibrationStats = Field(default_factory=CalibrationStats)
    models_used: dict[str, str] = Field(default_factory=dict)
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    injection_warnings: list[dict[str, object]] = Field(default_factory=list)
