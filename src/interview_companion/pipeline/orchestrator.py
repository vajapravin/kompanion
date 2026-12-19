"""End-to-end processing pipeline orchestrator (Phase 1 MVP + FR-36 offline queue)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from interview_companion.config import AppConfig
from interview_companion.export.html_export import export_html_report
from interview_companion.export.json_export import export_json_report
from interview_companion.models import (
    AnswerScoreRecord,
    QuestionItem,
    SessionResult,
    Word,
)
from interview_companion.pipeline.debrief import build_debrief
from interview_companion.pipeline.llm_client import (
    AnthropicToolClient,
    ToolCallError,
    ToolUseClient,
    UsageLedger,
)
from interview_companion.pipeline.score import compute_interview_score, score_all_exchanges
from interview_companion.pipeline.segment import segment_transcript
from interview_companion.pipeline.speakers import (
    assign_track_roles,
    merge_and_sort_words,
    suppress_echo_duplicates,
)
from interview_companion.pipeline.transcribe import decode_to_16k_mono, transcribe_audio
from interview_companion.pipeline.workbook import load_questions, write_scored_workbook
from interview_companion.secrets import get_api_key
from interview_companion.store import SessionStore


def _resolve_client(client: ToolUseClient | None) -> ToolUseClient | None:
    if client is not None:
        return client
    api_key = get_api_key()
    if not api_key:
        return None
    return AnthropicToolClient(api_key)


def run_transcription_stage(
    store: SessionStore,
    session_id: str,
    cfg: AppConfig,
    *,
    mic_audio: Path | None = None,
    system_audio: Path | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
) -> list[Word]:
    meta = store.load_meta(session_id)
    sdir = store.session_dir(session_id)
    media_dir = sdir / "media"

    mic_path = mic_audio or (media_dir / "mic.wav")
    sys_path = system_audio or (media_dir / "system.wav")

    mic_words: list[Word] = []
    sys_words: list[Word] = []
    mic_arr = None
    sys_arr = None

    if mic_path.exists():
        mic_arr = decode_to_16k_mono(mic_path)
        mic_words = transcribe_audio(
            mic_path,
            track="mic",
            model_size=cfg.whisper_model,
            device=cfg.whisper_device,
            compute_type=cfg.whisper_compute_type,
            custom_vocabulary=cfg.custom_vocabulary,
            progress_cb=progress_cb,
        )
    if sys_path.exists():
        sys_arr = decode_to_16k_mono(sys_path)
        sys_words = transcribe_audio(
            sys_path,
            track="system",
            model_size=cfg.whisper_model,
            device=cfg.whisper_device,
            compute_type=cfg.whisper_compute_type,
            custom_vocabulary=cfg.custom_vocabulary,
            progress_cb=progress_cb,
        )

    if mic_words and sys_words:
        mic_words, sys_words, _dropped = suppress_echo_duplicates(
            mic_words,
            sys_words,
            mic_audio=mic_arr,
            system_audio=sys_arr,
        )

    merged = merge_and_sort_words(mic_words, sys_words)
    labelled = assign_track_roles(merged, meta.candidate_track)
    store.save_transcript(session_id, labelled)
    return labelled


def process_session(
    store: SessionStore,
    session_id: str,
    cfg: AppConfig,
    *,
    client: ToolUseClient | None = None,
    re_transcribe: bool = False,
    re_segment: bool = False,
    offline: bool = False,
    mic_audio: Path | None = None,
    system_audio: Path | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
) -> SessionResult | None:
    """Run transcribe -> label -> segment -> score -> debrief -> workbook -> export."""
    meta = store.load_meta(session_id)
    sdir = store.session_dir(session_id)
    meta.state = "processing"
    meta.last_error = ""
    store.save_meta(meta)

    words = store.load_transcript(session_id)
    if re_transcribe or not words:
        if (
            mic_audio
            or system_audio
            or (sdir / "media" / "mic.wav").exists()
            or (sdir / "media" / "system.wav").exists()
        ):
            words = run_transcription_stage(
                store,
                session_id,
                cfg,
                mic_audio=mic_audio,
                system_audio=system_audio,
                progress_cb=progress_cb,
            )

    if offline:
        meta.state = "queued_for_scoring"
        store.save_meta(meta)
        return None

    active_client = _resolve_client(client)
    if active_client is None:
        meta.state = "queued_for_scoring"
        meta.last_error = "No Anthropic API key configured; queued for scoring."
        store.save_meta(meta)
        return None

    questions: list[QuestionItem] = []
    resolved_sheet: str | None = meta.sheet_name
    wb_path = Path(meta.workbook_path) if meta.workbook_path else None
    if wb_path and wb_path.exists():
        resolved_sheet, questions = load_questions(wb_path, meta.sheet_name)
        meta.sheet_name = resolved_sheet

    ledger = UsageLedger(budget_usd=cfg.budget_usd)
    audit_hook = lambda entry: store.append_data_sent(session_id, entry)  # noqa: E731

    try:
        exchanges = store.load_exchanges(session_id)
        if re_segment or not exchanges:
            markers = store.load_markers(session_id)
            exchanges = segment_transcript(
                words,
                questions,
                markers=markers,
                client=active_client,
                model=meta.segmentation_model or cfg.segmentation_model,
                ledger=ledger,
                scrub=cfg.scrub_pii,
                participant_names=[meta.candidate_name] if meta.candidate_name else None,
                audit_hook=audit_hook,
            )
            store.save_exchanges(session_id, exchanges)

        weights = meta.weights or cfg.weights.as_dict()
        partial_records: list[AnswerScoreRecord] = []

        def _persist_partial(rec: AnswerScoreRecord) -> None:
            partial_records.append(rec)
            store.save_result(
                SessionResult(
                    session_id=session_id,
                    interview_score=compute_interview_score(partial_records),
                    answers=list(partial_records),
                    models_used={
                        "segmentation": meta.segmentation_model or cfg.segmentation_model,
                        "scoring": meta.scoring_model or cfg.scoring_model,
                        "debrief": meta.debrief_model or cfg.debrief_model,
                    },
                    total_input_tokens=ledger.total_input_tokens,
                    total_output_tokens=ledger.total_output_tokens,
                    estimated_cost_usd=ledger.total_cost_usd,
                )
            )

        records = score_all_exchanges(
            exchanges,
            questions,
            words=words,
            job_description=meta.job_description,
            weights=weights,
            client=active_client,
            model=meta.scoring_model or cfg.scoring_model,
            ledger=ledger,
            double_scoring=cfg.double_scoring,
            scrub=cfg.scrub_pii,
            participant_names=[meta.candidate_name] if meta.candidate_name else None,
            on_record=_persist_partial,
            audit_hook=audit_hook,
        )

        debrief = build_debrief(
            records,
            client=active_client,
            model=meta.debrief_model or cfg.debrief_model,
            ledger=ledger,
            audit_hook=audit_hook,
        )

        injection_warnings = [
            {"exchange_id": r.exchange_id, "qid": r.qid, "note": r.injection_note}
            for r in records
            if r.injection_detected
        ]
        result = SessionResult(
            session_id=session_id,
            interview_score=compute_interview_score(records),
            answers=records,
            debrief=debrief,
            models_used={
                "segmentation": meta.segmentation_model or cfg.segmentation_model,
                "scoring": meta.scoring_model or cfg.scoring_model,
                "debrief": meta.debrief_model or cfg.debrief_model,
            },
            total_input_tokens=ledger.total_input_tokens,
            total_output_tokens=ledger.total_output_tokens,
            estimated_cost_usd=ledger.total_cost_usd,
            injection_warnings=injection_warnings,
        )
        store.save_result(result)

        if wb_path and wb_path.exists():
            write_scored_workbook(
                wb_path,
                sdir / "scored_workbook.xlsx",
                records,
                sheet_name=resolved_sheet,
            )

        export_json_report(result, sdir / "report.json")
        export_html_report(result, sdir / "report.html")

        meta.state = "scored"
        meta.total_input_tokens = ledger.total_input_tokens
        meta.total_output_tokens = ledger.total_output_tokens
        meta.estimated_cost_usd = ledger.total_cost_usd
        store.save_meta(meta)

        if cfg.delete_media_after_scoring:
            store.delete_media(session_id)

        return result
    except ToolCallError as exc:
        meta.state = "queued_for_scoring"
        meta.last_error = str(exc)
        store.save_meta(meta)
        return None
    except Exception as exc:
        meta.state = "error"
        meta.last_error = str(exc)
        store.save_meta(meta)
        raise
