"""Read-only queries for outer fringe and due items across CogniTutor state."""

from __future__ import annotations

import difflib
from datetime import date, datetime
from typing import Any

from tracking.config import (
    EXAM_WEIGHT_ORDER,
    VALID_GATE_FLAGS,
    VALID_STATUSES,
    format_unknown_node_error,
    is_older_than_24h,
    parse_iso_date,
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


def build_node_context(
    *,
    roadmap: dict[str, Any],
    mastery: dict[str, Any],
    errors_data: dict[str, Any],
    node_id: str,
    max_errors: int = 3,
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
    raw_prereqs = node_meta.get("prerequisites", [])
    if not isinstance(raw_prereqs, list) or not all(isinstance(p, str) for p in raw_prereqs):
        raise ValueError(f"Node {node_id!r} field 'prerequisites' must be a list of strings.")
    prerequisites = [{"id": pid, "status": _node_status(mastery_nodes, pid)} for pid in raw_prereqs]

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

    return {
        "goal_id": mastery.get("goal_id"),
        "id": node_id,
        "title": node_meta.get("title", ""),
        "domain": effective_domain,
        "tier": int(node_meta.get("tier", 0)),
        "exam_weight": node_meta.get("exam_weight", "low"),
        "target_bloom": node_meta.get("target_bloom", "apply"),
        "format_constraints": list(format_constraints),
        "prerequisites": prerequisites,
        "sources_user": list(node_meta.get("sources_user", [])),
        "sources_auto": list(node_meta.get("sources_auto", [])),
        "benchmark_refs": list(node_meta.get("benchmark_refs", [])),
        "status": status,
        "level": node_state.get("level", "novice"),
        "bkt_p_mastery": float(node_state.get("bkt_p_mastery", 0.0)),
        "attempts_in_window": int(node_state.get("attempts_in_window", 0)),
        "consecutive_correct": int(node_state.get("consecutive_correct", 0)),
        "wheel_spinning": bool(node_state.get("wheel_spinning", False)),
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
