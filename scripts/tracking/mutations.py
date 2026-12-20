"""Targeted state mutations for logging errors and updating mastery nodes."""

from __future__ import annotations

import copy
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from tracking.bkt import BktUpdateResult, apply_bkt_attempt
from tracking.config import (
    HYPERCORRECTION_DAYS,
    VALID_CARD_TYPES,
    VALID_CBM_VALUES,
    VALID_ERROR_TYPES,
    VALID_GATE_FLAGS,
    VALID_LEVELS,
    VALID_STATUSES,
    format_unknown_node_error,
    parse_iso_date,
)

# Sentinel distinguishes an omitted --next-review flag from explicitly clearing it to null.
UNSET: Any = object()


@dataclass(frozen=True)
class ErrorLogResult:
    """Summary of an appended error record."""

    record: dict[str, Any]
    total_errors: int


@dataclass(frozen=True)
class NodeUpdateResult:
    """Summary of fields updated on a mastery node."""

    node_id: str
    changes: dict[str, tuple[Any, Any]]


@dataclass(frozen=True)
class CardAddResult:
    """Summary of an appended FSRS flashcard record."""

    record: dict[str, Any]
    total_cards: int


@dataclass(frozen=True)
class StepRecordResult:
    """Combined outcome of a single record-step transaction."""

    node_id: str
    cbm_confidence: int | None
    bkt_result: BktUpdateResult | None
    node_result: NodeUpdateResult | None
    error_result: ErrorLogResult | None


def _require_non_empty_text(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"Field '{field_name}' must be a non-empty string.")
    return cleaned


def _next_prefixed_id(records: list[dict[str, Any]], tag: str, today: date) -> str:
    day_token = today.strftime("%Y%m%d")
    prefix = f"{tag}-{day_token}-"
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    max_seq = 0
    for item in records:
        raw_id = item.get("id")
        if isinstance(raw_id, str):
            match = pattern.match(raw_id)
            if match:
                max_seq = max(max_seq, int(match.group(1)))
    return f"{prefix}{max_seq + 1:03d}"


def _next_error_id(errors: list[dict[str, Any]], today: date) -> str:
    return _next_prefixed_id(errors, "err", today)


def append_error_record(
    errors_data: dict[str, Any],
    mastery: dict[str, Any],
    *,
    node_id: str,
    error_type: str,
    what_happened: str,
    root_cause: str,
    fix_action: str,
    today: date,
    cbm_confidence: int | None = None,
) -> ErrorLogResult:
    """Validate and append one SPEC-compliant error record to errors_data['errors']."""
    if node_id not in mastery["nodes"]:
        raise ValueError(format_unknown_node_error(node_id, mastery["nodes"].keys(), "mastery.json"))
    if error_type not in VALID_ERROR_TYPES:
        raise ValueError(f"Invalid error type {error_type!r}; expected one of {VALID_ERROR_TYPES}.")
    if cbm_confidence is not None and (
        isinstance(cbm_confidence, bool) or cbm_confidence not in VALID_CBM_VALUES
    ):
        raise ValueError(f"Invalid cbm_confidence {cbm_confidence!r}; expected one of {VALID_CBM_VALUES}.")

    clean_what = _require_non_empty_text(what_happened, "what_happened")
    clean_cause = _require_non_empty_text(root_cause, "root_cause")
    clean_fix = _require_non_empty_text(fix_action, "fix_action")

    errors_list = errors_data["errors"]
    err_id = _next_error_id(errors_list, today)
    hypercorrection_due = (
        (today + timedelta(days=HYPERCORRECTION_DAYS)).isoformat() if cbm_confidence == 3 else None
    )

    record = {
        "id": err_id,
        "date": today.isoformat(),
        "node_id": node_id,
        "type": error_type,
        "cbm_confidence": cbm_confidence,
        "hypercorrection_due": hypercorrection_due,
        "what_happened": clean_what,
        "root_cause": clean_cause,
        "fix_action": clean_fix,
        "resolved": False,
    }
    errors_list.append(record)
    return ErrorLogResult(record=record, total_errors=len(errors_list))


def _validate_gate_flags(flags: Sequence[str] | None, label: str) -> list[str]:
    if not flags:
        return []
    result: list[str] = []
    for flag in flags:
        if flag not in VALID_GATE_FLAGS:
            raise ValueError(f"Invalid flag {flag!r} in {label}; expected one of {VALID_GATE_FLAGS}.")
        if flag not in result:
            result.append(flag)
    return result


def apply_node_update(
    mastery: dict[str, Any],
    *,
    node_id: str,
    status: str | None = None,
    level: str | None = None,
    gate_true: Sequence[str] | None = None,
    gate_false: Sequence[str] | None = None,
    next_review: Any = UNSET,
    last_studied: str | None = None,
) -> NodeUpdateResult:
    """Validate and apply targeted updates to a node in mastery.json without partial writes."""
    node_state = mastery["nodes"].get(node_id)
    if not isinstance(node_state, dict):
        raise ValueError(format_unknown_node_error(node_id, mastery["nodes"].keys(), "mastery.json"))

    to_true = _validate_gate_flags(gate_true, "--gate-true")
    to_false = _validate_gate_flags(gate_false, "--gate-false")
    overlap = set(to_true) & set(to_false)
    if overlap:
        raise ValueError(f"Gate flag(s) cannot be set both true and false: {sorted(overlap)}.")

    if (
        status is None
        and level is None
        and not to_true
        and not to_false
        and next_review is UNSET
        and last_studied is None
    ):
        raise ValueError("No updates specified; provide at least one field flag.")

    if status is not None and status not in VALID_STATUSES:
        raise ValueError(f"Invalid status {status!r}; expected one of {VALID_STATUSES}.")
    if level is not None and level not in VALID_LEVELS:
        raise ValueError(f"Invalid level {level!r}; expected one of {VALID_LEVELS}.")

    normalized_next_review: Any = UNSET
    if next_review is not UNSET:
        normalized_next_review = (
            None if next_review is None else parse_iso_date(next_review, "--next-review").isoformat()
        )
    normalized_last_studied = (
        None if last_studied is None else parse_iso_date(last_studied, "--last-studied").isoformat()
    )

    existing_gate = node_state.get("gate")
    if not isinstance(existing_gate, dict):
        raise ValueError(f"Node {node_id!r} is missing a valid 'gate' object in mastery.json.")

    # Validate mastery gate on a copy so a rejected transition leaves node_state untouched.
    candidate_gate = dict(existing_gate)
    for flag in to_true:
        candidate_gate[flag] = True
    for flag in to_false:
        candidate_gate[flag] = False

    if status == "mastered":
        missing_flags = [flag for flag in VALID_GATE_FLAGS if not bool(candidate_gate.get(flag, False))]
        if missing_flags:
            raise ValueError(
                f"Cannot set node {node_id!r} to 'mastered': incomplete gate flags {missing_flags}."
            )

    changes: dict[str, tuple[Any, Any]] = {}
    if status is not None:
        changes["status"] = (node_state.get("status"), status)
        node_state["status"] = status
    if level is not None:
        changes["level"] = (node_state.get("level"), level)
        node_state["level"] = level
    for flag in to_true:
        prev = bool(existing_gate.get(flag, False))
        existing_gate[flag] = True
        changes[f"gate.{flag}"] = (prev, True)
    for flag in to_false:
        prev = bool(existing_gate.get(flag, False))
        existing_gate[flag] = False
        changes[f"gate.{flag}"] = (prev, False)
    if normalized_next_review is not UNSET:
        changes["next_review"] = (node_state.get("next_review"), normalized_next_review)
        node_state["next_review"] = normalized_next_review
    if normalized_last_studied is not None:
        changes["last_studied"] = (node_state.get("last_studied"), normalized_last_studied)
        node_state["last_studied"] = normalized_last_studied

    return NodeUpdateResult(node_id=node_id, changes=changes)


def append_card_record(
    cards_data: dict[str, Any],
    mastery: dict[str, Any],
    *,
    node_id: str,
    front: str,
    back: str,
    today: date,
    card_type: str = "concept",
) -> CardAddResult:
    """Validate and append a new FSRS flashcard record to cards_data['cards']."""
    if node_id not in mastery["nodes"]:
        raise ValueError(format_unknown_node_error(node_id, mastery["nodes"].keys(), "mastery.json"))
    if card_type not in VALID_CARD_TYPES:
        raise ValueError(f"Invalid card type {card_type!r}; expected one of {VALID_CARD_TYPES}.")

    clean_front = _require_non_empty_text(front, "front")
    clean_back = _require_non_empty_text(back, "back")

    cards_list = cards_data["cards"]
    card_id = _next_prefixed_id(cards_list, "card", today)
    record = {
        "id": card_id,
        "node_id": node_id,
        "type": card_type,
        "front": clean_front,
        "back": clean_back,
        "fsrs": {
            "stability": None,
            "difficulty": None,
            "due": today.isoformat(),
            "state": "new",
            "reps": 0,
            "lapses": 0,
        },
    }
    cards_list.append(record)
    return CardAddResult(record=record, total_cards=len(cards_list))


def apply_step_record(
    mastery: dict[str, Any],
    errors_data: dict[str, Any] | None,
    *,
    node_id: str,
    today: date,
    is_correct: bool | None = None,
    cbm_confidence: int | None = None,
    status: str | None = None,
    level: str | None = None,
    gate_true: Sequence[str] | None = None,
    gate_false: Sequence[str] | None = None,
    next_review: Any = UNSET,
    last_studied: str | None = None,
    error_type: str | None = None,
    what_happened: str | None = None,
    root_cause: str | None = None,
    fix_action: str | None = None,
) -> StepRecordResult:
    """Atomically validate and apply BKT, node fields, and/or error logging in one step."""
    node_state = mastery["nodes"].get(node_id)
    if not isinstance(node_state, dict):
        raise ValueError(format_unknown_node_error(node_id, mastery["nodes"].keys(), "mastery.json"))
    if cbm_confidence is not None and (
        isinstance(cbm_confidence, bool) or cbm_confidence not in VALID_CBM_VALUES
    ):
        raise ValueError(f"Invalid cbm_confidence {cbm_confidence!r}; expected one of {VALID_CBM_VALUES}.")

    error_fields = (error_type, what_happened, root_cause, fix_action)
    has_error = any(field is not None for field in error_fields)
    if has_error and not all(field is not None for field in error_fields):
        raise ValueError(
            "Logging an error requires all four flags: --error-type, --what, --cause, --fix."
        )
    if is_correct is True and has_error:
        raise ValueError("Cannot combine --correct true with --error-type.")
    if has_error and errors_data is None:
        raise ValueError("errors_data is required when logging an error.")

    has_node_updates = any(
        (
            status is not None,
            level is not None,
            bool(gate_true),
            bool(gate_false),
            next_review is not UNSET,
            last_studied is not None,
        )
    )
    if is_correct is None and not has_node_updates and not has_error:
        raise ValueError("No updates specified; provide --correct, node flags, or error flags.")

    # Stage changes on copies so any validation failure aborts without partial mutations.
    candidate_mastery = {"nodes": {node_id: copy.deepcopy(node_state)}}
    bkt_result: BktUpdateResult | None = None
    node_result: NodeUpdateResult | None = None
    error_result: ErrorLogResult | None = None
    candidate_errors: dict[str, Any] | None = None

    if is_correct is not None:
        bkt_result = apply_bkt_attempt(
            candidate_mastery["nodes"][node_id],
            node_id=node_id,
            is_correct=is_correct,
            today=today,
        )
    if has_node_updates:
        node_result = apply_node_update(
            candidate_mastery,
            node_id=node_id,
            status=status,
            level=level,
            gate_true=gate_true,
            gate_false=gate_false,
            next_review=next_review,
            last_studied=last_studied,
        )
    if has_error and errors_data is not None:
        assert error_type is not None and what_happened is not None
        assert root_cause is not None and fix_action is not None
        candidate_errors = {"errors": copy.deepcopy(errors_data["errors"])}
        error_result = append_error_record(
            candidate_errors,
            candidate_mastery,
            node_id=node_id,
            error_type=error_type,
            what_happened=what_happened,
            root_cause=root_cause,
            fix_action=fix_action,
            today=today,
            cbm_confidence=cbm_confidence,
        )

    if bkt_result is not None or node_result is not None:
        mastery["nodes"][node_id] = candidate_mastery["nodes"][node_id]
    if error_result is not None and candidate_errors is not None and errors_data is not None:
        errors_data["errors"] = candidate_errors["errors"]

    return StepRecordResult(
        node_id=node_id,
        cbm_confidence=cbm_confidence,
        bkt_result=bkt_result,
        node_result=node_result,
        error_result=error_result,
    )
