"""Adapter around the py-fsrs library for reviewing cards in state/goals/<goal_id>/cards.json."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fsrs import Card, Rating, Scheduler, State

from tracking.config import (
    DEFAULT_DESIRED_RETENTION,
    MAX_DESIRED_RETENTION,
    VALID_RATINGS,
    parse_iso_datetime_utc,
)

# py-fsrs 6.x has only Learning/Review/Relearning (no State.New).
_STATE_FROM_STR = {
    "new": State.Learning,
    "learning": State.Learning,
    "review": State.Review,
    "relearning": State.Relearning,
}
_STATE_TO_STR = {
    State.Learning: "learning",
    State.Review: "review",
    State.Relearning: "relearning",
}


@dataclass(frozen=True)
class CardReviewResult:
    """Summary of an FSRS card review update."""

    card_id: str
    node_id: str
    rating: int
    rating_name: str
    previous_state: str
    new_state: str
    stability: float
    difficulty: float
    previous_due: str | None
    new_due: str
    interval_days: int
    reps: int
    lapses: int
    desired_retention: float


def _parse_optional_positive_float(value: object, field_name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Card fsrs field '{field_name}' must be a number or null, got {value!r}.")
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        raise ValueError(f"Card fsrs field '{field_name}' must be positive, got {number}.")
    return number


def _parse_non_negative_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"Card fsrs field '{field_name}' must be a non-negative integer, got {value!r}.")
    return value


def _build_fsrs_card(fsrs_data: dict[str, Any], review_dt: datetime) -> tuple[Card, str]:
    raw_state = fsrs_data.get("state", "new")
    if not isinstance(raw_state, str) or raw_state not in _STATE_FROM_STR:
        raise ValueError(
            f"Invalid card fsrs state {raw_state!r}; expected one of {tuple(_STATE_FROM_STR)}."
        )

    due_raw = fsrs_data.get("due")
    due_dt = parse_iso_datetime_utc(due_raw, "fsrs.due") if due_raw is not None else review_dt

    if raw_state == "new":
        return (
            Card(
                state=State.Learning,
                step=0,
                stability=None,
                difficulty=None,
                due=due_dt,
                last_review=None,
            ),
            raw_state,
        )

    stability = _parse_optional_positive_float(fsrs_data.get("stability"), "stability")
    difficulty = _parse_optional_positive_float(fsrs_data.get("difficulty"), "difficulty")
    fsrs_state = _STATE_FROM_STR[raw_state]
    step = None if fsrs_state == State.Review else 0

    last_review_raw = fsrs_data.get("last_review")
    last_review_dt: datetime | None = None
    if last_review_raw is not None:
        last_review_dt = parse_iso_datetime_utc(last_review_raw, "fsrs.last_review")
    elif stability is not None:
        # Legacy cards without last_review need an estimate so py-fsrs v6 does not report retrievability=0.
        last_review_dt = due_dt - timedelta(days=max(1, round(stability)))

    return (
        Card(
            state=fsrs_state,
            step=step,
            stability=stability,
            difficulty=difficulty,
            due=due_dt,
            last_review=last_review_dt,
        ),
        raw_state,
    )


def apply_card_review(
    card_record: dict[str, Any],
    rating_value: int,
    today: date,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
) -> CardReviewResult:
    """Update card_record['fsrs'] in place using py-fsrs and return review summary."""
    if isinstance(rating_value, bool) or rating_value not in VALID_RATINGS:
        raise ValueError(f"Rating must be one of {tuple(VALID_RATINGS)}, got {rating_value!r}.")
    if (
        isinstance(desired_retention, bool)
        or not isinstance(desired_retention, (int, float))
        or not math.isfinite(desired_retention)
        or not (0.0 < float(desired_retention) <= MAX_DESIRED_RETENTION)
    ):
        raise ValueError(
            f"desired_retention must be in (0, {MAX_DESIRED_RETENTION}], got {desired_retention!r}."
        )

    fsrs_data = card_record.get("fsrs")
    if not isinstance(fsrs_data, dict):
        raise ValueError(f"Card {card_record.get('id')!r} is missing a valid 'fsrs' object.")

    review_dt = datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
    previous_due = fsrs_data.get("due")
    fsrs_card, previous_state = _build_fsrs_card(fsrs_data, review_dt)

    # Empty learning/relearning steps and disabled fuzzing yield deterministic whole-day YYYY-MM-DD intervals.
    scheduler = Scheduler(
        desired_retention=float(desired_retention),
        learning_steps=(),
        relearning_steps=(),
        enable_fuzzing=False,
    )
    updated_card, _review_log = scheduler.review_card(
        card=fsrs_card,
        rating=Rating(rating_value),
        review_datetime=review_dt,
    )

    if updated_card.stability is None or updated_card.difficulty is None:
        raise RuntimeError("FSRS scheduler returned empty stability or difficulty.")

    new_state = _STATE_TO_STR[updated_card.state]
    new_due_date = updated_card.due.date()
    new_due_iso = new_due_date.isoformat()
    interval_days = (new_due_date - today).days

    reps = _parse_non_negative_int(fsrs_data.get("reps", 0), "reps") + 1
    lapses = _parse_non_negative_int(fsrs_data.get("lapses", 0), "lapses")
    if rating_value == Rating.Again.value and previous_state == "review":
        lapses += 1

    new_stability = round(float(updated_card.stability), 4)
    new_difficulty = round(float(updated_card.difficulty), 4)

    fsrs_data["stability"] = new_stability
    fsrs_data["difficulty"] = new_difficulty
    fsrs_data["due"] = new_due_iso
    fsrs_data["state"] = new_state
    fsrs_data["reps"] = reps
    fsrs_data["lapses"] = lapses
    fsrs_data["last_review"] = today.isoformat()

    return CardReviewResult(
        card_id=str(card_record.get("id", "")),
        node_id=str(card_record.get("node_id", "")),
        rating=rating_value,
        rating_name=VALID_RATINGS[rating_value],
        previous_state=previous_state,
        new_state=new_state,
        stability=new_stability,
        difficulty=new_difficulty,
        previous_due=str(previous_due) if previous_due is not None else None,
        new_due=new_due_iso,
        interval_days=interval_days,
        reps=reps,
        lapses=lapses,
        desired_retention=float(desired_retention),
    )
