"""Pure-stdlib FSRS-6 adapter for reviewing and previewing cards in cards.json."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from fsrs_exam import (
    DEFAULT_DESIRED_RETENTION as FSRS6_DEFAULT_RETENTION,
    FSRS6_DEFAULT_WEIGHTS,
    fsrs6_review_step,
    resolve_elapsed_days,
    schedule_interval_days,
)
from tracking.config import (
    DEFAULT_DESIRED_RETENTION,
    MAX_DESIRED_RETENTION,
    VALID_RATINGS,
    parse_iso_date,
)

_VALID_STATES = ("new", "learning", "review", "relearning")


@dataclass(frozen=True)
class CardReviewResult:
    """Summary of an FSRS-6 card review update."""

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
    exam_safe: bool = False
    elapsed_days: float = 0.0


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


def _validate_retention_arg(desired_retention: float) -> float:
    if (
        isinstance(desired_retention, bool)
        or not isinstance(desired_retention, (int, float))
        or not math.isfinite(desired_retention)
        or not (0.0 < float(desired_retention) <= MAX_DESIRED_RETENTION)
    ):
        raise ValueError(
            f"desired_retention must be in (0, {MAX_DESIRED_RETENTION}], got {desired_retention!r}."
        )
    return float(desired_retention)


def _extract_card_params(
    fsrs_data: dict[str, Any],
    today: date,
    *,
    now_utc: datetime | None = None,
) -> tuple[str, float | None, float | None, float]:
    raw_state = fsrs_data.get("state", "new")
    if not isinstance(raw_state, str) or raw_state not in _VALID_STATES:
        raise ValueError(f"Invalid card fsrs state {raw_state!r}; expected one of {_VALID_STATES}.")

    if raw_state == "new":
        return raw_state, None, None, 0.0

    stability = _parse_optional_positive_float(fsrs_data.get("stability"), "stability")
    difficulty = _parse_optional_positive_float(fsrs_data.get("difficulty"), "difficulty")
    last_review_raw = fsrs_data.get("last_review")
    due_raw = fsrs_data.get("due")
    virtual_raw = fsrs_data.get("virtual_last_review")

    if last_review_raw is not None:
        parse_iso_date(last_review_raw, "fsrs.last_review")
    if virtual_raw is None and last_review_raw is None and due_raw is not None:
        parse_iso_date(due_raw, "fsrs.due")

    elapsed = resolve_elapsed_days(fsrs_data, today, now_utc=now_utc)
    return raw_state, stability, difficulty, elapsed


def _tau_days(exam_date: date | None, today: date) -> int | None:
    if exam_date is None:
        return None
    return (exam_date - today).days


def _card_fuzz_seed(card_record: dict[str, Any], reps: int, today: date) -> str:
    # Omit rating from seed so previews match applied intervals and preserve monotonicity 1<=2<=3<=4.
    return f"{card_record.get('id', '')}:{reps}:{today.isoformat()}"


def preview_card_intervals(
    card_record: dict[str, Any],
    today: date,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
    *,
    exam_date: date | None = None,
    node_weight: float = 1.0,
    enable_fuzz: bool = True,
    now_utc: datetime | None = None,
) -> dict[str, int]:
    """Compute non-mutating whole-day FSRS-6 interval previews for ratings 1..4."""
    base_dr = _validate_retention_arg(desired_retention)
    fsrs_data = card_record.get("fsrs")
    if not isinstance(fsrs_data, dict):
        return {str(rating): 0 for rating in VALID_RATINGS}

    state, stability, difficulty, elapsed = _extract_card_params(fsrs_data, today, now_utc=now_utc)
    reps = _parse_non_negative_int(fsrs_data.get("reps", 0), "reps")
    tau = _tau_days(exam_date, today)
    seed = _card_fuzz_seed(card_record, reps, today)

    previews: dict[str, int] = {}
    for rating_value in VALID_RATINGS:
        new_s, _new_d = fsrs6_review_step(
            state=state,
            stability=stability,
            difficulty=difficulty,
            elapsed_days=elapsed,
            rating=rating_value,
            weights=FSRS6_DEFAULT_WEIGHTS,
        )
        interval_days, _eff_dr, _safe = schedule_interval_days(
            stability=new_s,
            base_dr=base_dr,
            weight=node_weight,
            tau_days=tau,
            enable_fuzz=enable_fuzz,
            fuzz_seed=seed,
            weights=FSRS6_DEFAULT_WEIGHTS,
        )
        previews[str(rating_value)] = max(1, interval_days)
    return previews


def apply_card_review(
    card_record: dict[str, Any],
    rating_value: int,
    today: date,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
    *,
    exam_date: date | None = None,
    node_weight: float = 1.0,
    enable_fuzz: bool = True,
    now_utc: datetime | None = None,
) -> CardReviewResult:
    """Update card_record['fsrs'] in place using FSRS-6 and return review summary."""
    if isinstance(rating_value, bool) or rating_value not in VALID_RATINGS:
        raise ValueError(f"Rating must be one of {tuple(VALID_RATINGS)}, got {rating_value!r}.")
    base_dr = _validate_retention_arg(desired_retention if desired_retention is not None else FSRS6_DEFAULT_RETENTION)

    fsrs_data = card_record.get("fsrs")
    if not isinstance(fsrs_data, dict):
        raise ValueError(f"Card {card_record.get('id')!r} is missing a valid 'fsrs' object.")

    previous_due = fsrs_data.get("due")
    previous_state, stability, difficulty, elapsed = _extract_card_params(fsrs_data, today, now_utc=now_utc)
    reps_before = _parse_non_negative_int(fsrs_data.get("reps", 0), "reps")
    lapses = _parse_non_negative_int(fsrs_data.get("lapses", 0), "lapses")

    new_s, new_d = fsrs6_review_step(
        state=previous_state,
        stability=stability,
        difficulty=difficulty,
        elapsed_days=elapsed,
        rating=rating_value,
        weights=FSRS6_DEFAULT_WEIGHTS,
    )
    tau = _tau_days(exam_date, today)
    seed = _card_fuzz_seed(card_record, reps_before, today)
    interval_days, effective_dr, exam_safe = schedule_interval_days(
        stability=new_s,
        base_dr=base_dr,
        weight=node_weight,
        tau_days=tau,
        enable_fuzz=enable_fuzz,
        fuzz_seed=seed,
        weights=FSRS6_DEFAULT_WEIGHTS,
    )

    if rating_value == 1:
        new_state = "relearning" if previous_state == "review" else "learning"
        if previous_state == "review":
            lapses += 1
    else:
        new_state = "review"

    reps = reps_before + 1
    new_due_date = today + timedelta(days=interval_days)
    new_due_iso = new_due_date.isoformat()

    new_stability = round(float(new_s), 4)
    new_difficulty = round(float(new_d), 4)

    fsrs_data["stability"] = new_stability
    fsrs_data["difficulty"] = new_difficulty
    fsrs_data["due"] = new_due_iso
    fsrs_data["state"] = new_state
    fsrs_data["reps"] = reps
    fsrs_data["lapses"] = lapses
    fsrs_data["last_review"] = today.isoformat()
    # Explicit review resets any virtual FIRe anchor and implicit extension streak.
    fsrs_data["virtual_last_review"] = None
    fsrs_data["imp_streak"] = 0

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
        desired_retention=round(effective_dr, 4),
        exam_safe=exam_safe,
        elapsed_days=round(elapsed, 6),
    )
