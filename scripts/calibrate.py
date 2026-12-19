"""Gate 3 calibration replay harness (AT-10, FR-31).

Replays a JSON calibration set of human-scored mock-interview answers against the current
prompt/weights/model and reports MAE, % within 1 point, Pearson r, and Spearman rho.

Gate 3 pass criteria:
  - >= 30 human-scored answers
  - MAE <= 0.70
  - >= 85% within 1.0 point of the human score

Usage:
  python scripts/calibrate.py path/to/golden.json [--model <id>] [--budget 1.5]
  python scripts/calibrate.py path/to/golden.json --evaluate-saved   # score stats from saved ai_score fields
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from interview_companion.config import load_config
from interview_companion.models import AnswerScoreRecord, Exchange, QuestionItem
from interview_companion.pipeline.llm_client import AnthropicToolClient, UsageLedger
from interview_companion.pipeline.score import score_exchange
from interview_companion.review.calibration import compute_calibration_stats
from interview_companion.secrets import get_api_key

GATE3_MIN_COUNT = 30
GATE3_MAX_MAE = 0.70
GATE3_MIN_WITHIN_ONE_PCT = 85.0


def evaluate_gate3(records: list[AnswerScoreRecord]) -> dict[str, object]:
    stats = compute_calibration_stats(records)
    passed = (
        stats.count >= GATE3_MIN_COUNT
        and stats.mae is not None
        and stats.mae <= GATE3_MAX_MAE
        and stats.within_one_pct is not None
        and stats.within_one_pct >= GATE3_MIN_WITHIN_ONE_PCT
    )
    return {
        "count": stats.count,
        "mae": stats.mae,
        "within_one_pct": stats.within_one_pct,
        "pearson_r": stats.pearson_r,
        "spearman_r": stats.spearman_r,
        "gate3_passed": passed,
        "targets": {
            "min_count": GATE3_MIN_COUNT,
            "max_mae": GATE3_MAX_MAE,
            "min_within_one_pct": GATE3_MIN_WITHIN_ONE_PCT,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay a human-scored calibration set (AT-10).")
    parser.add_argument("dataset", type=Path, help="JSON list of calibration items.")
    parser.add_argument(
        "--evaluate-saved", action="store_true", help="Compute stats without calling Claude."
    )
    parser.add_argument("--model", default=None)
    parser.add_argument("--budget", type=float, default=2.0)
    args = parser.parse_args(argv)

    items = json.loads(args.dataset.read_text(encoding="utf-8"))
    if args.evaluate_saved:
        records = [
            AnswerScoreRecord(
                exchange_id=idx,
                answer_score=float(it["ai_score"]),
                human_score=float(it["human_score"]),
            )
            for idx, it in enumerate(items, start=1)
        ]
        print(json.dumps(evaluate_gate3(records), indent=2))
        return 0

    api_key = get_api_key()
    if not api_key:
        raise SystemExit("No Anthropic API key found in OS keychain or ANTHROPIC_API_KEY.")

    cfg = load_config()
    model = args.model or cfg.scoring_model
    client = AnthropicToolClient(api_key)
    ledger = UsageLedger(budget_usd=args.budget)
    records = []

    for idx, it in enumerate(items, start=1):
        ex = Exchange(
            exchange_id=idx,
            start=0.0,
            end=float(it.get("duration_s", 60.0)),
            question_text=it["question"],
            answer_text=it["answer"],
            matched_qid=it.get("qid"),
            section=it.get("section", "General"),
            question_type=it.get("question_type", "technical"),
        )
        q = QuestionItem(
            qid=str(it.get("qid") or idx),
            row_index=idx,
            sheet_name="calibration",
            section=ex.section,
            question=ex.question_text,
            key_points=it.get("key_points", []),
            question_type=ex.question_type,
        )
        rec = score_exchange(
            ex,
            question=q,
            job_description=it.get("job_description", ""),
            weights=cfg.weights.as_dict(),
            client=client,
            model=model,
            ledger=ledger,
            double_scoring=cfg.double_scoring,
        )
        rec.human_score = float(it["human_score"])
        records.append(rec)

    report = evaluate_gate3(records)
    report["model"] = model
    report["estimated_cost_usd"] = ledger.total_cost_usd
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
