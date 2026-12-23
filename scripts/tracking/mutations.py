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
    ARCHIVED_REASONING_MAX_ITEMS,
    HYPERCORRECTION_DAYS,
    MENTAL_MODEL_MAX_ITEMS,
    MISCONCEPTIONS_MAX_ITEMS,
    REASONING_NOTE_MAX_LEN,
    VALID_CARD_TYPES,
    VALID_CBM_VALUES,
    VALID_ERROR_TYPES,
    VALID_GATE_FLAGS,
    VALID_LEVELS,
    VALID_STATUSES,
    append_archived_reasoning,
    format_unknown_node_error,
    merge_reasoning_entries_with_evicted,
    normalize_reasoning_list,
    parse_iso_date,
    resolve_misconceptions_with_removed,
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
class CardEditResult:
    """Summary of an edited FSRS flashcard record."""

    card_id: str
    node_id: str
    old_front: str
    new_front: str
    old_back: str
    new_back: str


@dataclass(frozen=True)
class CardDeleteResult:
    """Summary of a deleted FSRS flashcard record."""

    card_id: str
    node_id: str
    remaining_cards: int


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
    notes: Any = UNSET,
    mental_model_add: Sequence[str] | None = None,
    misconceptions_add: Sequence[str] | None = None,
    resolve_misconceptions: Sequence[str] | None = None,
    allow_manual_mastered: bool = False,
    today: date | None = None,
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

    has_mm_add = bool(mental_model_add)
    has_mc_add = bool(misconceptions_add)
    has_mc_resolve = bool(resolve_misconceptions)

    if (
        status is None
        and level is None
        and not to_true
        and not to_false
        and next_review is UNSET
        and last_studied is None
        and notes is UNSET
        and not has_mm_add
        and not has_mc_add
        and not has_mc_resolve
    ):
        raise ValueError("No updates specified; provide at least one field flag.")

    if status is not None and status not in VALID_STATUSES:
        raise ValueError(f"Invalid status {status!r}; expected one of {VALID_STATUSES}.")
    if level is not None and level not in VALID_LEVELS:
        raise ValueError(f"Invalid level {level!r}; expected one of {VALID_LEVELS}.")

    normalized_notes: Any = UNSET
    if notes is not UNSET:
        if notes is not None and not isinstance(notes, str):
            raise ValueError(f"Field 'notes' must be a string or null, got {notes!r}.")
        normalized_notes = notes

    effective_date = today if today is not None else date.today()
    prev_mm: list[str] | None = None
    next_mm: list[str] | None = None
    evicted_mm: list[str] = []
    if has_mm_add:
        assert mental_model_add is not None
        prev_mm = normalize_reasoning_list(
            node_state.get("mental_model"),
            f"mastery.nodes[{node_id}].mental_model",
            max_items=MENTAL_MODEL_MAX_ITEMS,
            max_len=REASONING_NOTE_MAX_LEN,
        )
        next_mm, evicted_mm = merge_reasoning_entries_with_evicted(
            prev_mm,
            mental_model_add,
            field_name="mental_model",
            max_items=MENTAL_MODEL_MAX_ITEMS,
            max_len=REASONING_NOTE_MAX_LEN,
        )

    prev_mc: list[str] | None = None
    next_mc: list[str] | None = None
    resolved_mc: list[str] = []
    evicted_mc: list[str] = []
    if has_mc_resolve or has_mc_add:
        prev_mc = normalize_reasoning_list(
            node_state.get("misconceptions"),
            f"mastery.nodes[{node_id}].misconceptions",
            max_items=MISCONCEPTIONS_MAX_ITEMS,
            max_len=REASONING_NOTE_MAX_LEN,
        )
        candidate_mc = prev_mc
        # Resolve before adding so a single command can replace an outdated misconception.
        if has_mc_resolve:
            assert resolve_misconceptions is not None
            candidate_mc, resolved_mc = resolve_misconceptions_with_removed(
                candidate_mc,
                resolve_misconceptions,
                field_name="misconceptions",
                max_items=MISCONCEPTIONS_MAX_ITEMS,
                max_len=REASONING_NOTE_MAX_LEN,
            )
        if has_mc_add:
            assert misconceptions_add is not None
            candidate_mc, evicted_mc = merge_reasoning_entries_with_evicted(
                candidate_mc,
                misconceptions_add,
                field_name="misconceptions",
                max_items=MISCONCEPTIONS_MAX_ITEMS,
                max_len=REASONING_NOTE_MAX_LEN,
            )
        next_mc = candidate_mc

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

    if status == "mastered" and not allow_manual_mastered:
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
    if normalized_notes is not UNSET:
        changes["notes"] = (node_state.get("notes"), normalized_notes)
        node_state["notes"] = normalized_notes
    if next_mm is not None and prev_mm is not None and next_mm != prev_mm:
        changes["mental_model"] = (prev_mm, next_mm)
        node_state["mental_model"] = next_mm
        if evicted_mm:
            node_state["archived_mental_model"] = append_archived_reasoning(
                node_state.get("archived_mental_model"),
                evicted_mm,
                reason="evicted",
                archive_date=effective_date,
                max_items=ARCHIVED_REASONING_MAX_ITEMS,
            )
    if next_mc is not None and prev_mc is not None and next_mc != prev_mc:
        changes["misconceptions"] = (prev_mc, next_mc)
        node_state["misconceptions"] = next_mc
        if resolved_mc or evicted_mc:
            archived = node_state.get("archived_misconceptions")
            if resolved_mc:
                archived = append_archived_reasoning(
                    archived,
                    resolved_mc,
                    reason="resolved",
                    archive_date=effective_date,
                    max_items=ARCHIVED_REASONING_MAX_ITEMS,
                )
            if evicted_mc:
                archived = append_archived_reasoning(
                    archived,
                    evicted_mc,
                    reason="evicted",
                    archive_date=effective_date,
                    max_items=ARCHIVED_REASONING_MAX_ITEMS,
                )
            node_state["archived_misconceptions"] = archived

    return NodeUpdateResult(node_id=node_id, changes=changes)


def _locate_card_index(cards_data: dict[str, Any], card_id: str) -> tuple[int, dict[str, Any]]:
    if not isinstance(card_id, str) or not card_id.strip():
        raise ValueError(f"Invalid card_id: {card_id!r}")
    clean_card_id = card_id.strip()
    matches = [
        (idx, card)
        for idx, card in enumerate(cards_data["cards"])
        if card.get("id") == clean_card_id
    ]
    if not matches:
        raise ValueError(f"Card {clean_card_id!r} not found.")
    if len(matches) > 1:
        raise ValueError(f"Duplicate card id {clean_card_id!r}.")
    return matches[0]


def update_card_record(
    cards_data: dict[str, Any],
    *,
    card_id: str,
    front: str,
    back: str,
) -> CardEditResult:
    """Update a card's front/back text without altering its FSRS schedule or flag."""
    if not isinstance(front, str):
        raise ValueError(f"Field 'front' must be a string, got {front!r}.")
    if not isinstance(back, str):
        raise ValueError(f"Field 'back' must be a string, got {back!r}.")
    clean_front = _require_non_empty_text(front, "front")
    clean_back = _require_non_empty_text(back, "back")

    _idx, card = _locate_card_index(cards_data, card_id)
    old_front = str(card.get("front", ""))
    old_back = str(card.get("back", ""))
    card["front"] = clean_front
    card["back"] = clean_back
    return CardEditResult(
        card_id=str(card["id"]),
        node_id=str(card.get("node_id", "")),
        old_front=old_front,
        new_front=clean_front,
        old_back=old_back,
        new_back=clean_back,
    )


def delete_card_record(
    cards_data: dict[str, Any],
    *,
    card_id: str,
) -> CardDeleteResult:
    """Remove a card by id from cards_data['cards'] after checking uniqueness."""
    idx, card = _locate_card_index(cards_data, card_id)
    removed_id = str(card["id"])
    removed_node_id = str(card.get("node_id", ""))
    del cards_data["cards"][idx]
    return CardDeleteResult(
        card_id=removed_id,
        node_id=removed_node_id,
        remaining_cards=len(cards_data["cards"]),
    )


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
    mental_model_add: Sequence[str] | None = None,
    misconceptions_add: Sequence[str] | None = None,
    resolve_misconceptions: Sequence[str] | None = None,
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
            bool(mental_model_add),
            bool(misconceptions_add),
            bool(resolve_misconceptions),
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
            mental_model_add=mental_model_add,
            misconceptions_add=misconceptions_add,
            resolve_misconceptions=resolve_misconceptions,
            today=today,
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

    if bkt_result is not None or (node_result is not None and bool(node_result.changes)):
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
