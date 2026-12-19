"""Exchange merge, split, and Q# reassignment operations for the review UI (FR-23)."""

from __future__ import annotations

from interview_companion.models import Exchange, QuestionItem


def _renumber(exchanges: list[Exchange]) -> list[Exchange]:
    return [ex.model_copy(update={"exchange_id": idx}) for idx, ex in enumerate(exchanges, start=1)]


def merge_exchanges(exchanges: list[Exchange], first_exchange_id: int) -> list[Exchange]:
    """Merge exchange `first_exchange_id` with the immediately following exchange."""
    idx = next((i for i, e in enumerate(exchanges) if e.exchange_id == first_exchange_id), None)
    if idx is None or idx + 1 >= len(exchanges):
        raise ValueError(f"Cannot merge exchange {first_exchange_id} with a following exchange.")

    a = exchanges[idx]
    b = exchanges[idx + 1]
    merged = a.model_copy(
        update={
            "start": min(a.start, b.start),
            "end": max(a.end, b.end),
            "question_text": a.question_text,
            "answer_text": " ".join(p for p in (a.answer_text.strip(), b.answer_text.strip()) if p),
            "source": "manual",
        }
    )
    updated = [*exchanges[:idx], merged, *exchanges[idx + 2 :]]
    return _renumber(updated)


def split_exchange(
    exchanges: list[Exchange],
    exchange_id: int,
    *,
    split_word_index: int,
    second_question_text: str = "",
) -> list[Exchange]:
    """Split an exchange's answer_text into two sequential exchanges at `split_word_index`."""
    idx = next((i for i, e in enumerate(exchanges) if e.exchange_id == exchange_id), None)
    if idx is None:
        raise ValueError(f"Exchange {exchange_id} not found.")

    ex = exchanges[idx]
    tokens = ex.answer_text.split()
    if split_word_index <= 0 or split_word_index >= len(tokens):
        raise ValueError("split_word_index must lie strictly inside answer_text words.")

    ratio = split_word_index / len(tokens)
    mid_time = round(ex.start + (ex.end - ex.start) * ratio, 2)
    first = ex.model_copy(
        update={
            "end": mid_time,
            "answer_text": " ".join(tokens[:split_word_index]),
            "source": "manual",
        }
    )
    second = Exchange(
        exchange_id=ex.exchange_id + 1,
        start=mid_time,
        end=ex.end,
        question_text=second_question_text.strip() or "(Split follow-up)",
        answer_text=" ".join(tokens[split_word_index:]),
        matched_qid=None,
        section="Unmatched",
        topic="",
        question_type=ex.question_type,
        source="manual",
    )
    updated = [*exchanges[:idx], first, second, *exchanges[idx + 1 :]]
    return _renumber(updated)


def reassign_exchange(
    exchanges: list[Exchange],
    exchange_id: int,
    matched_qid: str | None,
    questions: list[QuestionItem] | None = None,
) -> list[Exchange]:
    """Reassign an exchange to another question-bank Q# (or None for unmatched)."""
    idx = next((i for i, e in enumerate(exchanges) if e.exchange_id == exchange_id), None)
    if idx is None:
        raise ValueError(f"Exchange {exchange_id} not found.")

    by_qid = {q.qid: q for q in (questions or [])}
    ex = exchanges[idx]
    q = by_qid.get(matched_qid) if matched_qid else None
    updated_ex = ex.model_copy(
        update={
            "matched_qid": matched_qid or None,
            "section": q.section if q else ("Unmatched" if not matched_qid else ex.section),
            "topic": q.topic if q else "",
            "question_type": q.question_type if q else ex.question_type,
            "source": "manual",
        }
    )
    return [*exchanges[:idx], updated_ex, *exchanges[idx + 1 :]]
