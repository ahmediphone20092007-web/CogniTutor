"""Read-only queries for outer fringe and due items across CogniTutor state."""

from __future__ import annotations

import difflib
import heapq
from datetime import date, datetime, timedelta
from typing import Any

from fire_engine import normalize_node_encompassings
from fsrs_exam import LEECH_LAPSE_THRESHOLD, build_daily_plan, recompute_node_readiness
from tracking.config import (
    EXAM_WEIGHT_ORDER,
    MENTAL_MODEL_MAX_ITEMS,
    MISCONCEPTIONS_MAX_ITEMS,
    REASONING_NOTE_MAX_LEN,
    VALID_GATE_FLAGS,
    VALID_STATUSES,
    format_unknown_node_error,
    is_older_than_24h,
    normalize_reasoning_list,
    parse_iso_date,
)

RED_FLAG_MIN_ERRORS = 2
RED_FLAG_CARD_MIN_LAPSES = 2
RED_FLAG_LAPSE_RATE = 0.35
RED_FLAG_LAPSE_MIN_REPS = 3
STALE_ACTIVITY_DAYS = 14


def _validate_prerequisites_list(node: dict[str, Any], node_id: str) -> list[str]:
    prerequisites = node.get("prerequisites", [])
    if not isinstance(prerequisites, list) or not all(isinstance(p, str) for p in prerequisites):
        raise ValueError(f"Node {node_id!r} field 'prerequisites' must be a list of strings.")
    return list(prerequisites)


def normalize_node_why(node: dict[str, Any]) -> str | None:
    """Validate and normalize optional node 'why' rationale."""
    raw_why = node.get("why")
    if raw_why is None:
        return None
    if not isinstance(raw_why, str):
        raise ValueError(f"Node {node.get('id')!r} field 'why' must be a string or null, got {raw_why!r}.")
    cleaned = raw_why.strip()
    return cleaned or None


def resolve_node_notes(node_meta: dict[str, Any], node_state: dict[str, Any]) -> str:
    """Resolve user notes preferring mastery.json (including empty string) over roadmap.json."""
    if "notes" in node_state and node_state["notes"] is not None:
        raw_state_notes = node_state["notes"]
        if not isinstance(raw_state_notes, str):
            raise ValueError(
                f"Mastery node {node_meta.get('id')!r} field 'notes' must be a string or null, "
                f"got {raw_state_notes!r}."
            )
        return raw_state_notes

    raw_roadmap_notes = node_meta.get("notes")
    if raw_roadmap_notes is None:
        return ""
    if not isinstance(raw_roadmap_notes, str):
        raise ValueError(
            f"Node {node_meta.get('id')!r} field 'notes' must be a string or null, "
            f"got {raw_roadmap_notes!r}."
        )
    return raw_roadmap_notes


def normalize_source_refs(node: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize optional node 'source_ref' (dict or list of dicts) into a canonical list."""
    raw_ref = node.get("source_ref")
    if raw_ref is None:
        return []
    if isinstance(raw_ref, dict):
        items: list[Any] = [raw_ref]
    elif isinstance(raw_ref, list):
        items = raw_ref
    else:
        raise ValueError(
            f"Node {node.get('id')!r} field 'source_ref' must be an object, array, or null, got {raw_ref!r}."
        )

    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(
                f"Node {node.get('id')!r} field 'source_ref[{index}]' must be an object, got {item!r}."
            )
        raw_file = item.get("file")
        if not isinstance(raw_file, str) or not raw_file.strip():
            raise ValueError(
                f"Node {node.get('id')!r} field 'source_ref[{index}].file' must be a non-empty string."
            )
        clean_file = raw_file.strip().replace("\\", "/")

        raw_page = item.get("page")
        page: int | str | None
        if raw_page is None:
            page = None
        elif isinstance(raw_page, bool):
            raise ValueError(
                f"Node {node.get('id')!r} field 'source_ref[{index}].page' must be a positive integer or string."
            )
        elif isinstance(raw_page, int):
            if raw_page < 1:
                raise ValueError(
                    f"Node {node.get('id')!r} field 'source_ref[{index}].page' must be >= 1, got {raw_page}."
                )
            page = raw_page
        elif isinstance(raw_page, str):
            clean_page = raw_page.strip()
            if not clean_page:
                raise ValueError(
                    f"Node {node.get('id')!r} field 'source_ref[{index}].page' must not be empty."
                )
            page = clean_page
        else:
            raise ValueError(
                f"Node {node.get('id')!r} field 'source_ref[{index}].page' must be int, string, or null."
            )

        raw_label = item.get("label")
        if raw_label is None:
            label = ""
        elif isinstance(raw_label, str):
            label = raw_label.strip()
        else:
            raise ValueError(
                f"Node {node.get('id')!r} field 'source_ref[{index}].label' must be a string or null."
            )

        normalized.append({"file": clean_file, "page": page, "label": label})
    return normalized


def normalize_node_tags(node: dict[str, Any]) -> list[str]:
    """Normalize optional node 'tags' into a list of non-empty trimmed strings."""
    raw_tags = node.get("tags")
    if raw_tags is None:
        return []
    if not isinstance(raw_tags, list):
        raise ValueError(
            f"Node {node.get('id')!r} field 'tags' must be a list of strings or null, got {raw_tags!r}."
        )
    result: list[str] = []
    for index, item in enumerate(raw_tags):
        if not isinstance(item, str):
            raise ValueError(
                f"Node {node.get('id')!r} field 'tags[{index}]' must be a string, got {item!r}."
            )
        cleaned = item.strip()
        if cleaned:
            result.append(cleaned)
    return result


def is_node_high_weight(node: dict[str, Any]) -> bool:
    """Resolve node priority using explicit 'high_weight' with fallback to exam_weight == 'high'."""
    if "high_weight" in node and node["high_weight"] is not None:
        raw_flag = node["high_weight"]
        if not isinstance(raw_flag, bool):
            raise ValueError(
                f"Node {node.get('id')!r} field 'high_weight' must be a boolean or null, got {raw_flag!r}."
            )
        return raw_flag
    return node.get("exam_weight") == "high"


def resolve_effective_exam_weight(node: dict[str, Any]) -> str:
    """Return explicit exam_weight string or derive 'high'/'low' from high_weight."""
    high_weight = is_node_high_weight(node)
    raw_weight = node.get("exam_weight")
    if isinstance(raw_weight, str) and raw_weight.strip():
        return raw_weight.strip()
    return "high" if high_weight else "low"


def normalize_node_mental_model(node_state: dict[str, Any], node_id: str | None = None) -> list[str]:
    """Validate and normalize optional node 'mental_model' entries from mastery.json."""
    field_name = f"mastery.nodes[{node_id}].mental_model" if node_id else "mental_model"
    return normalize_reasoning_list(
        node_state.get("mental_model"),
        field_name,
        max_items=MENTAL_MODEL_MAX_ITEMS,
        max_len=REASONING_NOTE_MAX_LEN,
    )


def normalize_node_misconceptions(node_state: dict[str, Any], node_id: str | None = None) -> list[str]:
    """Validate and normalize optional node 'misconceptions' entries from mastery.json."""
    field_name = f"mastery.nodes[{node_id}].misconceptions" if node_id else "misconceptions"
    return normalize_reasoning_list(
        node_state.get("misconceptions"),
        field_name,
        max_items=MISCONCEPTIONS_MAX_ITEMS,
        max_len=REASONING_NOTE_MAX_LEN,
    )


def _node_status(mastery_nodes: dict[str, Any], node_id: str) -> str:
    record = mastery_nodes.get(node_id)
    if not isinstance(record, dict):
        raise ValueError(f"Node {node_id!r} is missing from mastery.json.")
    status = record.get("status")
    if status not in VALID_STATUSES:
        raise ValueError(f"Node {node_id!r} has invalid status {status!r}.")
    return status


def _weight_sort_key(weight: object) -> int:
    if isinstance(weight, str) and weight in EXAM_WEIGHT_ORDER:
        return EXAM_WEIGHT_ORDER[weight]
    return len(EXAM_WEIGHT_ORDER)


def compute_outer_fringe(roadmap: dict[str, Any], mastery: dict[str, Any]) -> list[dict[str, Any]]:
    """Return non-mastered, non-provisional nodes whose prerequisites are all mastered."""
    mastery_nodes = mastery["nodes"]
    roadmap_nodes = roadmap["nodes"]
    fringe: list[dict[str, Any]] = []

    for node in roadmap_nodes:
        node_id = node["id"]
        node_state = mastery_nodes.get(node_id)
        if not isinstance(node_state, dict):
            raise ValueError(f"Roadmap node {node_id!r} is missing from mastery.json.")
        status = _node_status(mastery_nodes, node_id)

        prerequisites = node.get("prerequisites", [])
        if not isinstance(prerequisites, list) or not all(isinstance(p, str) for p in prerequisites):
            raise ValueError(f"Node {node_id!r} field 'prerequisites' must be a list of strings.")

        prereq_statuses = [_node_status(mastery_nodes, prereq_id) for prereq_id in prerequisites]
        if status in ("mastered", "provisional"):
            continue
        if not all(prereq_status == "mastered" for prereq_status in prereq_statuses):
            continue

        fringe.append(
            {
                "id": node_id,
                "title": node.get("title", ""),
                "tier": int(node.get("tier", 0)),
                "exam_weight": node.get("exam_weight", "low"),
                "status": status,
                "level": node_state.get("level", "novice"),
                "bkt_p_mastery": float(node_state.get("bkt_p_mastery", 0.0)),
                "prerequisites": list(prerequisites),
            }
        )

    fringe.sort(key=lambda item: (item["tier"], _weight_sort_key(item["exam_weight"]), item["id"]))
    return fringe


def _collect_due_errors(errors_data: dict[str, Any], today: date) -> list[dict[str, Any]]:
    due_errors: list[dict[str, Any]] = []
    for err in errors_data["errors"]:
        if bool(err.get("resolved", False)):
            continue
        hyper_raw = err.get("hypercorrection_due")
        if hyper_raw is None:
            continue
        hyper_date = parse_iso_date(hyper_raw, f"errors[{err.get('id')}].hypercorrection_due")
        if hyper_date <= today:
            due_errors.append(
                {
                    "id": err.get("id", ""),
                    "node_id": err.get("node_id", ""),
                    "type": err.get("type", ""),
                    "cbm_confidence": err.get("cbm_confidence"),
                    "hypercorrection_due": hyper_date.isoformat(),
                    "what_happened": err.get("what_happened", ""),
                    "root_cause": err.get("root_cause", ""),
                }
            )
    due_errors.sort(key=lambda item: (item["hypercorrection_due"], item["node_id"], item["id"]))
    return due_errors


def _collect_due_nodes(
    mastery_nodes: dict[str, Any],
    roadmap_meta: dict[str, dict[str, Any]],
    today: date,
    now_utc: datetime | None,
) -> list[dict[str, Any]]:
    due_nodes: list[dict[str, Any]] = []
    for node_id, node_state in mastery_nodes.items():
        if not isinstance(node_state, dict):
            raise ValueError(f"Mastery entry for node {node_id!r} must be an object.")
        status = node_state.get("status")
        if status not in VALID_STATUSES:
            raise ValueError(f"Node {node_id!r} has invalid status {status!r}.")

        reasons: list[str] = []
        next_review_raw = node_state.get("next_review")
        next_review_iso: str | None = None
        if next_review_raw is not None:
            next_review_date = parse_iso_date(next_review_raw, f"mastery.nodes[{node_id}].next_review")
            next_review_iso = next_review_date.isoformat()
            if next_review_date <= today:
                reasons.append(f"next_review <= {today.isoformat()}")

        last_studied_raw = node_state.get("last_studied")
        if status == "provisional" and is_older_than_24h(last_studied_raw, today, now_utc=now_utc):
            reasons.append("provisional > 24h")

        if not reasons:
            continue

        meta = roadmap_meta.get(node_id, {})
        due_nodes.append(
            {
                "id": node_id,
                "title": meta.get("title", ""),
                "tier": int(meta.get("tier", 0)),
                "status": status,
                "level": node_state.get("level", "novice"),
                "bkt_p_mastery": float(node_state.get("bkt_p_mastery", 0.0)),
                "last_studied": last_studied_raw,
                "next_review": next_review_iso,
                "reasons": reasons,
            }
        )

    due_nodes.sort(
        key=lambda item: (
            0 if item["status"] == "provisional" else 1,
            item["next_review"] or "9999-12-31",
            item["tier"],
            item["id"],
        )
    )
    return due_nodes


def collect_due_cards(cards_data: dict[str, Any], today: date) -> list[dict[str, Any]]:
    """Return due or new FSRS cards sorted by due date, node_id, and card id."""
    due_cards: list[dict[str, Any]] = []
    for card in cards_data["cards"]:
        fsrs_data = card.get("fsrs")
        if not isinstance(fsrs_data, dict):
            raise ValueError(f"Card {card.get('id')!r} is missing a valid 'fsrs' object.")
        due_raw = fsrs_data.get("due")
        state = fsrs_data.get("state", "new")
        is_due = False
        due_iso: str | None = None
        if due_raw is None:
            is_due = state == "new"
        else:
            due_date = parse_iso_date(due_raw, f"cards[{card.get('id')}].fsrs.due")
            due_iso = due_date.isoformat()
            is_due = due_date <= today

        if not is_due:
            continue

        due_cards.append(
            {
                "id": card.get("id", ""),
                "node_id": card.get("node_id", ""),
                "type": card.get("type", ""),
                "state": state,
                "due": due_iso,
                "reps": int(fsrs_data.get("reps", 0)),
                "lapses": int(fsrs_data.get("lapses", 0)),
                "front": card.get("front", ""),
            }
        )

    due_cards.sort(key=lambda item: (item["due"] or "", item["node_id"], item["id"]))
    return due_cards


def collect_due_items(
    mastery: dict[str, Any],
    cards_data: dict[str, Any],
    errors_data: dict[str, Any],
    today: date,
    roadmap: dict[str, Any] | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Collect due hypercorrection errors, nodes, and FSRS cards for the target date."""
    roadmap_meta: dict[str, dict[str, Any]] = {}
    if roadmap is not None:
        roadmap_meta = {node["id"]: node for node in roadmap["nodes"]}

    return {
        "date": today.isoformat(),
        "goal_id": mastery.get("goal_id"),
        "errors": _collect_due_errors(errors_data, today),
        "nodes": _collect_due_nodes(mastery["nodes"], roadmap_meta, today, now_utc),
        "cards": collect_due_cards(cards_data, today),
    }


def summarize_goal_status(mastery: dict[str, Any]) -> dict[str, int]:
    """Count mastery nodes by status plus total."""
    counts = {status: 0 for status in VALID_STATUSES}
    mastery_nodes = mastery["nodes"]
    for node_id, node_state in mastery_nodes.items():
        if not isinstance(node_state, dict):
            raise ValueError(f"Mastery entry for node {node_id!r} must be an object.")
        status = node_state.get("status")
        if status not in VALID_STATUSES:
            raise ValueError(f"Node {node_id!r} has invalid status {status!r}.")
        counts[status] += 1
    counts["total"] = len(mastery_nodes)
    return counts


def build_goal_brief(
    *,
    roadmap: dict[str, Any],
    mastery: dict[str, Any],
    cards_data: dict[str, Any],
    errors_data: dict[str, Any],
    deadline: str | None,
    desired_retention: float,
    why: str | None,
    today: date,
    now_utc: datetime | None = None,
    top_n: int = 3,
) -> dict[str, Any]:
    """Build a compact startup snapshot for the active goal without dumping full JSON files."""
    if top_n < 0:
        raise ValueError(f"top_n must be non-negative, got {top_n}.")

    due_report = collect_due_items(
        mastery=mastery,
        cards_data=cards_data,
        errors_data=errors_data,
        today=today,
        roadmap=roadmap,
        now_utc=now_utc,
    )
    fringe = compute_outer_fringe(roadmap, mastery)
    due_errors = len(due_report["errors"])
    due_nodes = len(due_report["nodes"])
    due_cards = len(due_report["cards"])
    raw_domain = roadmap.get("domain")
    domain = raw_domain.strip() if isinstance(raw_domain, str) and raw_domain.strip() else "universal"

    return {
        "goal_id": mastery.get("goal_id"),
        "title": roadmap.get("title", ""),
        "domain": domain,
        "deadline": deadline,
        "desired_retention": desired_retention,
        "why": why,
        "date": today.isoformat(),
        "counts": summarize_goal_status(mastery),
        "due": {
            "total": due_errors + due_nodes + due_cards,
            "errors": due_errors,
            "nodes": due_nodes,
            "cards": due_cards,
        },
        "outer_fringe_total": len(fringe),
        "outer_fringe_top": fringe[:top_n],
    }


def compute_node_health_metrics(
    roadmap: dict[str, Any],
    mastery: dict[str, Any],
    cards_data: dict[str, Any] | None,
    errors_data: dict[str, Any],
    today: date,
) -> dict[str, dict[str, Any]]:
    """Compute per-node error, card stability, red-flag, and inactivity metrics."""
    mastery_nodes = mastery["nodes"]
    open_errors_by_node: dict[str, list[dict[str, Any]]] = {}
    for err in errors_data["errors"]:
        if bool(err.get("resolved", False)):
            continue
        err_node = err.get("node_id")
        if isinstance(err_node, str):
            open_errors_by_node.setdefault(err_node, []).append(err)

    cards_by_node: dict[str, list[dict[str, Any]]] = {}
    due_cards_by_node: dict[str, int] = {}
    if cards_data is not None:
        for due_card in collect_due_cards(cards_data, today):
            due_node = str(due_card.get("node_id", ""))
            due_cards_by_node[due_node] = due_cards_by_node.get(due_node, 0) + 1
        for card in cards_data["cards"]:
            card_node = card.get("node_id")
            if isinstance(card_node, str):
                cards_by_node.setdefault(card_node, []).append(card)

    metrics: dict[str, dict[str, Any]] = {}
    for node in roadmap["nodes"]:
        node_id = node["id"]
        node_state = mastery_nodes.get(node_id)
        if not isinstance(node_state, dict):
            raise ValueError(f"Roadmap node {node_id!r} is missing from mastery.json.")
        status = _node_status(mastery_nodes, node_id)

        open_errs = open_errors_by_node.get(node_id, [])
        open_errors_count = len(open_errs)
        open_high_conf_errors_count = sum(1 for err in open_errs if err.get("cbm_confidence") == 3)

        node_cards = cards_by_node.get(node_id, [])
        cards_total = len(node_cards)
        due_cards_count = due_cards_by_node.get(node_id, 0)
        flagged_cards_count = sum(1 for card in node_cards if bool(card.get("flagged_for_review", False)))

        card_max_lapses = 0
        total_reps = 0
        total_lapses = 0
        has_single_card_high_lapse_rate = False
        has_leech_card = False
        stabilities: list[float] = []
        activity_dates: list[date] = []

        last_studied_raw = node_state.get("last_studied")
        if last_studied_raw is not None:
            activity_dates.append(parse_iso_date(last_studied_raw, f"mastery.nodes[{node_id}].last_studied"))

        for card in node_cards:
            fsrs_raw = card.get("fsrs")
            fsrs_data = fsrs_raw if isinstance(fsrs_raw, dict) else {}
            reps = int(fsrs_data.get("reps", 0) or 0)
            lapses = int(fsrs_data.get("lapses", 0) or 0)
            if lapses > card_max_lapses:
                card_max_lapses = lapses
            if lapses >= LEECH_LAPSE_THRESHOLD:
                has_leech_card = True
            total_reps += reps
            total_lapses += lapses
            if reps >= RED_FLAG_LAPSE_MIN_REPS and (lapses / reps) >= RED_FLAG_LAPSE_RATE:
                has_single_card_high_lapse_rate = True
            stability_raw = fsrs_data.get("stability")
            if not isinstance(stability_raw, bool) and isinstance(stability_raw, (int, float)):
                stabilities.append(float(stability_raw))
            last_review_raw = fsrs_data.get("last_review")
            if last_review_raw is not None:
                activity_dates.append(
                    parse_iso_date(last_review_raw, f"cards[{card.get('id')}].fsrs.last_review")
                )

        avg_card_stability = round(sum(stabilities) / len(stabilities), 2) if stabilities else None
        red_flag_reasons: list[str] = []
        if bool(node_state.get("wheel_spinning", False)):
            red_flag_reasons.append("wheel_spinning")
        if status == "needs_review":
            red_flag_reasons.append("needs_review")
        if bool(node_state.get("remedial", False)):
            red_flag_reasons.append("remedial")
        if open_errors_count >= RED_FLAG_MIN_ERRORS:
            red_flag_reasons.append("open_errors")
        if open_high_conf_errors_count >= 1:
            red_flag_reasons.append("high_confidence_error")
        if has_leech_card:
            red_flag_reasons.append("leech_card")
        # Require >= 2 lapses on a single card so isolated single misses across many cards do not false-alarm.
        if card_max_lapses >= RED_FLAG_CARD_MIN_LAPSES:
            red_flag_reasons.append("card_repeated_lapses")
        if has_single_card_high_lapse_rate or (
            total_reps >= RED_FLAG_LAPSE_MIN_REPS and (total_lapses / total_reps) >= RED_FLAG_LAPSE_RATE
        ):
            red_flag_reasons.append("card_high_lapse_rate")

        days_since_activity = max(0, (today - max(activity_dates)).days) if activity_dates else None
        stale_14d = days_since_activity is not None and days_since_activity > STALE_ACTIVITY_DAYS

        metrics[node_id] = {
            "open_errors_count": open_errors_count,
            "open_high_conf_errors_count": open_high_conf_errors_count,
            "cards_total": cards_total,
            "due_cards_count": due_cards_count,
            "flagged_cards_count": flagged_cards_count,
            "has_flagged_cards": flagged_cards_count > 0,
            "card_max_lapses": card_max_lapses,
            "avg_card_stability": avg_card_stability,
            "red_flag_reasons": red_flag_reasons,
            "red_flag": bool(red_flag_reasons),
            "days_since_activity": days_since_activity,
            "stale_14d": stale_14d,
        }
    return metrics


def compute_compass_path(
    roadmap: dict[str, Any],
    mastery: dict[str, Any],
    target_node_id: str,
) -> dict[str, Any]:
    """Compute minimal ordered chain of unmastered soft prerequisites leading to target_node_id."""
    node_map: dict[str, dict[str, Any]] = {node["id"]: node for node in roadmap["nodes"]}
    if target_node_id not in node_map:
        raise ValueError(format_unknown_node_error(target_node_id, node_map.keys(), "roadmap.json"))

    mastery_nodes = mastery["nodes"]
    target_status = _node_status(mastery_nodes, target_node_id)

    unmastered_set: set[str] = set()
    visited: set[str] = set()
    stack = _validate_prerequisites_list(node_map[target_node_id], target_node_id)
    while stack:
        prereq_id = stack.pop()
        if prereq_id == target_node_id or prereq_id in visited:
            continue
        visited.add(prereq_id)
        if prereq_id not in node_map:
            raise ValueError(format_unknown_node_error(prereq_id, node_map.keys(), "roadmap.json"))
        if _node_status(mastery_nodes, prereq_id) == "mastered":
            # Stop at already-mastered prerequisites so the route contains only missing foundation.
            continue
        unmastered_set.add(prereq_id)
        for grand_id in _validate_prerequisites_list(node_map[prereq_id], prereq_id):
            if grand_id != target_node_id and grand_id not in visited:
                stack.append(grand_id)

    in_degree: dict[str, int] = {nid: 0 for nid in unmastered_set}
    dependents_in_sub: dict[str, set[str]] = {nid: set() for nid in unmastered_set}
    for nid in unmastered_set:
        for prereq_id in _validate_prerequisites_list(node_map[nid], nid):
            if prereq_id in unmastered_set and prereq_id != nid and nid not in dependents_in_sub[prereq_id]:
                dependents_in_sub[prereq_id].add(nid)
                in_degree[nid] += 1

    def _topo_key(nid: str) -> tuple[int, int, str]:
        meta = node_map[nid]
        return (int(meta.get("tier", 0)), 0 if is_node_high_weight(meta) else 1, nid)

    ready_heap = [_topo_key(nid) for nid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)
    unmastered_prereqs: list[str] = []
    while ready_heap:
        _tier, _prio, current_id = heapq.heappop(ready_heap)
        unmastered_prereqs.append(current_id)
        for next_id in dependents_in_sub[current_id]:
            in_degree[next_id] -= 1
            if in_degree[next_id] == 0:
                heapq.heappush(ready_heap, _topo_key(next_id))

    if len(unmastered_prereqs) < len(unmastered_set):
        # Preserve deterministic completion even on cyclic roadmaps.
        placed = set(unmastered_prereqs)
        remaining = sorted(
            (nid for nid in unmastered_set if nid not in placed),
            key=lambda nid: (int(node_map[nid].get("tier", 0)), nid),
        )
        unmastered_prereqs.extend(remaining)

    path_node_ids = [*unmastered_prereqs, target_node_id]
    path_set = set(path_node_ids)
    ordered_steps = list(path_node_ids) if target_status != "mastered" else []

    path_edges: list[dict[str, str]] = []
    seen_edges: set[tuple[str, str]] = set()
    for nid in path_node_ids:
        for prereq_id in _validate_prerequisites_list(node_map[nid], nid):
            edge_key = (prereq_id, nid)
            if prereq_id in path_set and edge_key not in seen_edges:
                seen_edges.add(edge_key)
                path_edges.append({"from": prereq_id, "to": nid})

    return {
        "target_id": target_node_id,
        "target_status": target_status,
        "unmastered_prereqs": unmastered_prereqs,
        "ordered_steps": ordered_steps,
        "path_node_ids": path_node_ids,
        "path_edges": path_edges,
        "total_steps": len(ordered_steps),
    }


def compute_anti_stupor_step(
    roadmap: dict[str, Any],
    mastery: dict[str, Any],
    cards_data: dict[str, Any],
    errors_data: dict[str, Any],
    today: date,
    now_utc: datetime | None = None,
) -> dict[str, Any] | None:
    """Pick the single highest-priority, actionable next topic to avoid learner overwhelm."""
    roadmap_nodes = roadmap["nodes"]
    if not roadmap_nodes:
        return None

    due_report = collect_due_items(
        mastery=mastery,
        cards_data=cards_data,
        errors_data=errors_data,
        today=today,
        roadmap=roadmap,
        now_utc=now_utc,
    )
    due_error_counts: dict[str, int] = {}
    for err in due_report["errors"]:
        err_node = str(err.get("node_id", ""))
        due_error_counts[err_node] = due_error_counts.get(err_node, 0) + 1

    due_node_map: dict[str, dict[str, Any]] = {str(item["id"]): item for item in due_report["nodes"]}
    due_card_counts: dict[str, int] = {}
    for card in due_report["cards"]:
        card_node = str(card.get("node_id", ""))
        due_card_counts[card_node] = due_card_counts.get(card_node, 0) + 1

    mastery_nodes = mastery["nodes"]
    best_sort_key: tuple[Any, ...] | None = None
    best_result: dict[str, Any] | None = None

    for node in roadmap_nodes:
        node_id = node["id"]
        status = _node_status(mastery_nodes, node_id)
        node_state = mastery_nodes[node_id]
        tier = int(node.get("tier", 0))
        high_weight = is_node_high_weight(node)
        exam_weight = resolve_effective_exam_weight(node)
        bkt_p = float(node_state.get("bkt_p_mastery", 0.0))
        unmastered_count = len(compute_compass_path(roadmap, mastery, node_id)["unmastered_prereqs"])
        due_errors = due_error_counts.get(node_id, 0)
        due_cards = due_card_counts.get(node_id, 0)
        due_node = due_node_map.get(node_id)
        is_provisional_24h = due_node is not None and "provisional > 24h" in due_node.get("reasons", [])

        sort_key: tuple[Any, ...]
        reason_code: str
        if is_provisional_24h or due_errors > 0 or (status == "needs_review" and due_node is not None):
            sub_rank = 0 if due_errors > 0 else (1 if is_provisional_24h else 2)
            sort_key = (0, sub_rank, 0 if high_weight else 1, unmastered_count, tier, node_id)
            reason_code = "due_review"
        elif due_node is not None or due_cards > 0:
            sort_key = (
                1,
                0 if status != "mastered" else 1,
                0 if high_weight else 1,
                -due_cards,
                unmastered_count,
                tier,
                node_id,
            )
            reason_code = "due_review" if due_node is not None else "due_cards"
        elif status == "in_progress":
            sort_key = (2, unmastered_count, 0 if high_weight else 1, -bkt_p, tier, node_id)
            reason_code = "in_progress"
        elif status != "mastered" and unmastered_count == 0:
            sort_key = (3, 0 if high_weight else 1, tier, _weight_sort_key(exam_weight), node_id)
            reason_code = "ready_high_weight" if high_weight else "ready_next"
        elif status != "mastered":
            sort_key = (4, unmastered_count, 0 if high_weight else 1, tier, node_id)
            reason_code = "least_blocked"
        else:
            continue

        if best_sort_key is None or sort_key < best_sort_key:
            best_sort_key = sort_key
            best_result = {
                "node_id": node_id,
                "title": str(node.get("title", "")),
                "status": status,
                "high_weight": high_weight,
                "unmastered_prereqs_count": unmastered_count,
                "due_cards_count": due_cards,
                "due_errors_count": due_errors,
                "reason_code": reason_code,
            }

    return best_result


def compute_fsrs_forecast(cards_data: dict[str, Any], today: date, days: int = 7) -> dict[str, Any]:
    """Compute a daily FSRS review load forecast starting from today (including overdue and new cards)."""
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise ValueError(f"days must be a positive integer, got {days!r}.")

    due_today = len(collect_due_cards(cards_data, today))
    counts_by_offset = [0] * days
    counts_by_offset[0] = due_today
    overdue = 0

    for card in cards_data["cards"]:
        fsrs_data = card["fsrs"]
        due_raw = fsrs_data.get("due")
        if due_raw is None:
            continue
        due_date = parse_iso_date(due_raw, f"cards[{card.get('id')}].fsrs.due")
        delta_days = (due_date - today).days
        if delta_days < 0:
            overdue += 1
        elif 1 <= delta_days < days:
            counts_by_offset[delta_days] += 1

    day_entries = [
        {
            "date": (today + timedelta(days=offset)).isoformat(),
            "offset": offset,
            "count": counts_by_offset[offset],
            "is_today": offset == 0,
        }
        for offset in range(days)
    ]
    total_window = sum(counts_by_offset)
    return {
        "today": today.isoformat(),
        "due_today": due_today,
        "overdue": overdue,
        "days": day_entries,
        "max_day_count": max(counts_by_offset, default=0),
        "total_window": total_window,
        "total_7d": total_window,
    }


def compute_activity_stats(
    mastery: dict[str, Any],
    cards_data: dict[str, Any],
    today: date,
) -> dict[str, Any]:
    """Summarize real recorded card reviews and studied/mastered nodes over 7- and 14-day windows."""
    card_review_dates: list[date] = []
    for card in cards_data["cards"]:
        fsrs_raw = card.get("fsrs")
        fsrs_data = fsrs_raw if isinstance(fsrs_raw, dict) else {}
        last_review_raw = fsrs_data.get("last_review")
        if last_review_raw is not None:
            card_review_dates.append(
                parse_iso_date(last_review_raw, f"cards[{card.get('id')}].fsrs.last_review")
            )

    node_activity: list[tuple[date, str]] = []
    for node_id, node_state in mastery["nodes"].items():
        if not isinstance(node_state, dict):
            continue
        last_studied_raw = node_state.get("last_studied")
        if last_studied_raw is None:
            continue
        studied_date = parse_iso_date(last_studied_raw, f"mastery.nodes[{node_id}].last_studied")
        node_activity.append((studied_date, str(node_state.get("status", ""))))

    def _window(window_days: int) -> dict[str, int]:
        start_date = today - timedelta(days=window_days - 1)
        cards_reviewed = sum(1 for rev_date in card_review_dates if start_date <= rev_date <= today)
        nodes_studied = sum(1 for studied_date, _status in node_activity if start_date <= studied_date <= today)
        nodes_mastered = sum(
            1
            for studied_date, status in node_activity
            if start_date <= studied_date <= today and status == "mastered"
        )
        return {
            "cards_reviewed": cards_reviewed,
            "nodes_studied": nodes_studied,
            "nodes_mastered": nodes_mastered,
        }

    return {
        "last_7d": _window(7),
        "last_14d": _window(14),
    }


def build_node_context(
    *,
    roadmap: dict[str, Any],
    mastery: dict[str, Any],
    errors_data: dict[str, Any],
    node_id: str,
    max_errors: int = 3,
    cards_data: dict[str, Any] | None = None,
    today: date | None = None,
    goal_exam_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a compact single-node slice combining roadmap metadata, mastery state, and open errors."""
    if max_errors < 0:
        raise ValueError(f"max_errors must be non-negative, got {max_errors}.")

    node_meta = next((node for node in roadmap["nodes"] if node.get("id") == node_id), None)
    if node_meta is None:
        roadmap_ids = [
            node["id"]
            for node in roadmap["nodes"]
            if isinstance(node, dict) and isinstance(node.get("id"), str)
        ]
        raise ValueError(format_unknown_node_error(node_id, roadmap_ids, "roadmap.json"))

    mastery_nodes = mastery["nodes"]
    node_state = mastery_nodes.get(node_id)
    if not isinstance(node_state, dict):
        raise ValueError(format_unknown_node_error(node_id, mastery_nodes.keys(), "mastery.json"))

    status = _node_status(mastery_nodes, node_id)
    raw_prereqs = _validate_prerequisites_list(node_meta, node_id)
    prerequisites = [
        {
            "id": pid,
            "status": _node_status(mastery_nodes, pid),
            "mental_model": normalize_node_mental_model(mastery_nodes[pid], pid),
            "misconceptions": normalize_node_misconceptions(mastery_nodes[pid], pid),
        }
        for pid in raw_prereqs
    ]
    compass = compute_compass_path(roadmap, mastery, node_id)
    ref_today = today if today is not None else date.today()
    node_health = compute_node_health_metrics(
        roadmap=roadmap,
        mastery=mastery,
        cards_data=cards_data,
        errors_data=errors_data,
        today=ref_today,
    )[node_id]
    readiness_map = recompute_node_readiness(roadmap, mastery, cards_data, today=ref_today)
    node_readiness = readiness_map.get(node_id, {})
    exam_summary: dict[str, Any] | None = None
    if goal_exam_config is not None and (
        goal_exam_config.get("exam_date") or goal_exam_config.get("deadline")
    ):
        plan = build_daily_plan(
            roadmap,
            mastery,
            cards_data if cards_data is not None else {"cards": []},
            goal_exam_config,
            today=ref_today,
            errors_data=errors_data,
            readiness=readiness_map,
        )
        exam_summary = {
            "exam_date": plan["exam_date"],
            "days_left": plan["tau_days"],
            "mode": plan["mode"],
            "flagged_cards_total": plan["flagged_cards_total"],
        }

    node_domain = node_meta.get("domain")
    goal_domain = roadmap.get("domain")
    if isinstance(node_domain, str) and node_domain.strip():
        effective_domain = node_domain.strip()
    elif isinstance(goal_domain, str) and goal_domain.strip():
        effective_domain = goal_domain.strip()
    else:
        effective_domain = "universal"

    raw_gate = node_state.get("gate")
    gate_source = raw_gate if isinstance(raw_gate, dict) else {}
    gate = {flag: bool(gate_source.get(flag, False)) for flag in VALID_GATE_FLAGS}

    open_errors = [
        err
        for err in errors_data["errors"]
        if err.get("node_id") == node_id and not bool(err.get("resolved", False))
    ]
    open_errors.sort(key=lambda err: (str(err.get("date", "")), str(err.get("id", ""))), reverse=True)
    recent_errors = [
        {
            "id": err.get("id", ""),
            "date": err.get("date", ""),
            "type": err.get("type", ""),
            "cbm_confidence": err.get("cbm_confidence"),
            "hypercorrection_due": err.get("hypercorrection_due"),
            "what_happened": err.get("what_happened", ""),
            "root_cause": err.get("root_cause", ""),
            "fix_action": err.get("fix_action", ""),
        }
        for err in open_errors[:max_errors]
    ]

    format_constraints = roadmap.get("format_constraints", [])
    if not isinstance(format_constraints, list):
        format_constraints = []

    valid_node_ids = {
        str(node["id"])
        for node in roadmap["nodes"]
        if isinstance(node, dict) and isinstance(node.get("id"), str)
    }
    return {
        "goal_id": mastery.get("goal_id"),
        "id": node_id,
        "title": node_meta.get("title", ""),
        "domain": effective_domain,
        "tier": int(node_meta.get("tier", 0)),
        "exam_weight": resolve_effective_exam_weight(node_meta),
        "high_weight": is_node_high_weight(node_meta),
        "why": normalize_node_why(node_meta),
        "notes": resolve_node_notes(node_meta, node_state),
        "mental_model": normalize_node_mental_model(node_state, node_id),
        "misconceptions": normalize_node_misconceptions(node_state, node_id),
        "source_ref": normalize_source_refs(node_meta),
        "tags": normalize_node_tags(node_meta),
        "target_bloom": node_meta.get("target_bloom", "apply"),
        "format_constraints": list(format_constraints),
        "prerequisites": prerequisites,
        "encompassings": normalize_node_encompassings(node_meta, valid_node_ids),
        "unmastered_prerequisites": compass["unmastered_prereqs"],
        "sources_user": list(node_meta.get("sources_user", [])),
        "sources_auto": list(node_meta.get("sources_auto", [])),
        "benchmark_refs": list(node_meta.get("benchmark_refs", [])),
        "status": status,
        "level": node_state.get("level", "novice"),
        "bkt_p_mastery": float(node_state.get("bkt_p_mastery", 0.0)),
        "attempts_in_window": int(node_state.get("attempts_in_window", 0)),
        "consecutive_correct": int(node_state.get("consecutive_correct", 0)),
        "wheel_spinning": bool(node_state.get("wheel_spinning", False)),
        "red_flag": node_health["red_flag"],
        "red_flag_reasons": node_health["red_flag_reasons"],
        "remedial": bool(node_readiness.get("remedial", node_state.get("remedial", False))),
        "readiness": node_readiness,
        "exam_summary": exam_summary,
        "last_studied": node_state.get("last_studied"),
        "next_review": node_state.get("next_review"),
        "gate": gate,
        "unresolved_errors_total": len(open_errors),
        "unresolved_errors": recent_errors,
    }


def _find_directed_cycles(adjacency: dict[str, list[str]], sorted_ids: list[str]) -> list[list[str]]:
    """Find directed cycles using iterative 3-color DFS (no recursion-depth risk)."""
    color: dict[str, int] = {nid: 0 for nid in sorted_ids}
    path: list[str] = []
    path_index: dict[str, int] = {}
    seen_cycles: set[tuple[str, ...]] = set()
    cycles: list[list[str]] = []

    for start in sorted_ids:
        if color[start] != 0:
            continue
        stack: list[tuple[str, int]] = [(start, 0)]
        color[start] = 1
        path_index[start] = len(path)
        path.append(start)

        while stack:
            node, idx = stack[-1]
            neighbors = adjacency.get(node, [])
            if idx < len(neighbors):
                stack[-1] = (node, idx + 1)
                nxt = neighbors[idx]
                if color[nxt] == 0:
                    color[nxt] = 1
                    path_index[nxt] = len(path)
                    path.append(nxt)
                    stack.append((nxt, 0))
                elif color[nxt] == 1:
                    cycle_body = path[path_index[nxt] :]
                    # Canonicalize by smallest node id so the same cycle is reported once.
                    min_pos = min(range(len(cycle_body)), key=lambda i: cycle_body[i])
                    canonical = tuple(cycle_body[min_pos:] + cycle_body[:min_pos])
                    if canonical not in seen_cycles:
                        seen_cycles.add(canonical)
                        cycles.append([*canonical, canonical[0]])
            else:
                stack.pop()
                path.pop()
                del path_index[node]
                color[node] = 2

    return cycles


def validate_roadmap_data(
    roadmap: dict[str, Any],
    *,
    expected_goal_id: str | None = None,
) -> dict[str, Any]:
    """Validate roadmap structure for duplicate IDs, missing prerequisites, and DAG cycles."""
    errors: list[str] = []
    raw_goal_id = roadmap.get("goal_id")
    if expected_goal_id is not None and raw_goal_id != expected_goal_id:
        errors.append(f"goal_id mismatch: expected {expected_goal_id!r}, got {raw_goal_id!r}.")

    nodes = roadmap.get("nodes")
    if not isinstance(nodes, list):
        errors.append("Field 'nodes' must be a list.")
        return {
            "goal_id": raw_goal_id,
            "valid": False,
            "node_count": 0,
            "duplicate_ids": [],
            "missing_prerequisites": [],
            "cycles": [],
            "errors": errors,
        }

    seen_ids: set[str] = set()
    duplicates: set[str] = set()
    valid_nodes: list[tuple[str, list[str]]] = []

    for index, node in enumerate(nodes):
        if not isinstance(node, dict):
            errors.append(f"nodes[{index}] must be an object.")
            continue
        raw_id = node.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            errors.append(f"nodes[{index}] is missing a valid string 'id'.")
            continue
        node_id = raw_id
        if node_id in seen_ids:
            duplicates.add(node_id)
        else:
            seen_ids.add(node_id)

        for validator in (
            normalize_node_why,
            lambda n: resolve_node_notes(n, {}),
            normalize_source_refs,
            is_node_high_weight,
            normalize_node_tags,
        ):
            try:
                validator(node)
            except ValueError as exc:
                errors.append(str(exc))

        raw_enc = node.get("encompassings")
        if raw_enc is not None and not isinstance(raw_enc, dict):
            errors.append(f"Node {node_id!r} field 'encompassings' must be an object or null.")

        raw_prereqs = node.get("prerequisites", [])
        if not isinstance(raw_prereqs, list) or not all(isinstance(p, str) for p in raw_prereqs):
            errors.append(f"Node {node_id!r} field 'prerequisites' must be a list of strings.")
            continue
        valid_nodes.append((node_id, raw_prereqs))

    sorted_ids = sorted(seen_ids)
    missing_prerequisites: list[dict[str, Any]] = []
    adjacency_sets: dict[str, set[str]] = {nid: set() for nid in sorted_ids}

    for node_id, prereqs in valid_nodes:
        for prereq_id in prereqs:
            if prereq_id not in seen_ids:
                missing_prerequisites.append(
                    {
                        "node_id": node_id,
                        "prereq_id": prereq_id,
                        "suggestions": difflib.get_close_matches(prereq_id, sorted_ids, n=3, cutoff=0.45),
                    }
                )
                continue
            adjacency_sets[prereq_id].add(node_id)

    adjacency = {nid: sorted(targets) for nid, targets in adjacency_sets.items()}
    cycles = _find_directed_cycles(adjacency, sorted_ids)
    duplicate_ids = sorted(duplicates)

    return {
        "goal_id": raw_goal_id,
        "valid": not errors and not duplicate_ids and not missing_prerequisites and not cycles,
        "node_count": len(nodes),
        "duplicate_ids": duplicate_ids,
        "missing_prerequisites": missing_prerequisites,
        "cycles": cycles,
        "errors": errors,
    }
