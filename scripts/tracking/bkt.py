"""Bayesian Knowledge Tracing (BKT) calculations and wheel-spinning detection."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Any

from tracking.config import (
    BKT_P_G,
    BKT_P_L0,
    BKT_P_S,
    BKT_P_T,
    MASTERY_STREAK_TARGET,
    WHEEL_SPINNING_ATTEMPTS,
)


@dataclass(frozen=True)
class BktUpdateResult:
    """Summary of a single BKT update applied to a mastery node."""

    node_id: str
    is_correct: bool
    previous_p: float
    new_p: float
    attempts_in_window: int
    consecutive_correct: int
    wheel_spinning: bool
    window_closed: bool
    last_studied: str


def _require_unit_probability(value: object, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Field '{field_name}' must be a number in [0, 1], got {value!r}.")
    prob = float(value)
    if not math.isfinite(prob) or not (0.0 <= prob <= 1.0):
        raise ValueError(f"Field '{field_name}' must be in [0, 1], got {prob}.")
    return prob


def _require_non_negative_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"Field '{field_name}' must be a non-negative integer, got {value!r}.")
    return value


def compute_bkt_next(
    current_p_mastery: float,
    is_correct: bool,
    p_l0: float = BKT_P_L0,
    p_t: float = BKT_P_T,
    p_g: float = BKT_P_G,
    p_s: float = BKT_P_S,
) -> float:
    """Compute next P(L) using the classic 4-parameter BKT update."""
    current = _require_unit_probability(current_p_mastery, "bkt_p_mastery")
    # Unstudied nodes start at 0.0 in mastery.json; after any attempt P(L) >= P(T) > 0.0.
    prior = p_l0 if current == 0.0 else current

    if is_correct:
        likelihood_known = prior * (1.0 - p_s)
        denominator = likelihood_known + (1.0 - prior) * p_g
    else:
        likelihood_known = prior * p_s
        denominator = likelihood_known + (1.0 - prior) * (1.0 - p_g)

    if denominator == 0.0:
        raise ValueError("BKT denominator evaluated to zero; check BKT parameters.")

    posterior = likelihood_known / denominator
    next_p = posterior + (1.0 - posterior) * p_t
    return round(min(max(next_p, 0.0), 1.0), 4)


def apply_bkt_attempt(
    node_state: dict[str, Any],
    node_id: str,
    is_correct: bool,
    today: date,
) -> BktUpdateResult:
    """Mutate only BKT/window fields of a node state record after one graded attempt."""
    previous_p = _require_unit_probability(node_state.get("bkt_p_mastery", 0.0), "bkt_p_mastery")
    attempts = _require_non_negative_int(node_state.get("attempts_in_window", 0), "attempts_in_window")
    streak = _require_non_negative_int(node_state.get("consecutive_correct", 0), "consecutive_correct")
    wheel_spinning_raw = node_state.get("wheel_spinning", False)
    if not isinstance(wheel_spinning_raw, bool):
        raise ValueError(f"Field 'wheel_spinning' must be a boolean, got {wheel_spinning_raw!r}.")
    wheel_spinning = wheel_spinning_raw

    new_p = compute_bkt_next(previous_p, is_correct)
    attempts += 1
    streak = streak + 1 if is_correct else 0

    if streak >= MASTERY_STREAK_TARGET:
        window_closed = True
        attempts = 0
        wheel_spinning = False
    else:
        window_closed = False
        if attempts >= WHEEL_SPINNING_ATTEMPTS:
            wheel_spinning = True

    last_studied = today.isoformat()
    consec_fails = 0 if is_correct else _require_non_negative_int(node_state.get("consec_fails", 0), "consec_fails") + 1
    node_state["bkt_p_mastery"] = new_p
    node_state["attempts_in_window"] = attempts
    node_state["consecutive_correct"] = streak
    node_state["consec_fails"] = consec_fails
    node_state["wheel_spinning"] = wheel_spinning
    node_state["last_studied"] = last_studied

    return BktUpdateResult(
        node_id=node_id,
        is_correct=is_correct,
        previous_p=previous_p,
        new_p=new_p,
        attempts_in_window=attempts,
        consecutive_correct=streak,
        wheel_spinning=wheel_spinning,
        window_closed=window_closed,
        last_studied=last_studied,
    )
