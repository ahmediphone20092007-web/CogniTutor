"""Build validated dashboard payloads by reusing CogniTutor tracking modules."""

from __future__ import annotations

import base64
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fire_engine import compute_confidence_calibration, normalize_node_encompassings
from fsrs_exam import build_daily_plan, node_weight, recompute_node_readiness
from tracking.config import SCHEMA_VERSION, TrackerPaths, parse_iso_date, validate_goal_id
from tracking.fsrs_adapter import preview_card_intervals
from tracking.queries import (
    collect_due_items,
    compute_activity_stats,
    compute_anti_stupor_step,
    compute_compass_path,
    compute_fsrs_forecast,
    compute_node_health_metrics,
    compute_outer_fringe,
    is_node_high_weight,
    normalize_node_mental_model,
    normalize_node_misconceptions,
    normalize_node_tags,
    normalize_node_why,
    normalize_source_refs,
    resolve_effective_exam_weight,
    resolve_node_notes,
    summarize_goal_status,
)
from tracking.storage import (
    get_goal_deadline,
    get_goal_exam_config,
    get_goal_why,
    list_goal_ids,
    load_cards,
    load_errors,
    load_mastery,
    load_profile,
    load_roadmap,
    read_review_log_events,
)

ERROR_TYPES = ("slip", "lapse", "rule", "knowledge")
DEMO_GOAL_ID = "demo-python-backend"
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
_MAX_HTML_ASSET_BYTES = 512 * 1024
_MAX_HTML_ASSETS_TOTAL = 2 * 1024 * 1024


def _collect_inline_assets_for_goal(
    paths: TrackerPaths | None,
    goal_id: str,
    roadmap: dict[str, Any],
    mastery: dict[str, Any],
    cards_data: dict[str, Any],
) -> dict[str, str]:
    """Inline small referenced local images as data URIs for self-contained offline HTML."""
    if paths is None:
        return {}
    from viz.desktop import read_safe_image_data_uri

    texts: list[str] = []
    for card in cards_data.get("cards", []):
        texts.append(str(card.get("front", "")))
        texts.append(str(card.get("back", "")))
    for node in roadmap.get("nodes", []):
        texts.append(str(node.get("why", "") or ""))
        texts.append(str(node.get("notes", "") or ""))
    for node_state in mastery.get("nodes", {}).values():
        if isinstance(node_state, dict):
            texts.append(str(node_state.get("notes", "") or ""))

    inlined: dict[str, str] = {}
    total_bytes = 0
    for text in texts:
        for match in _MD_IMAGE_RE.finditer(text):
            rel = match.group(1).strip().replace("\\", "/")
            if not rel or rel in inlined or ":" in rel:
                continue
            try:
                uri = read_safe_image_data_uri(paths, goal_id, rel, max_bytes=_MAX_HTML_ASSET_BYTES)
            except (ValueError, FileNotFoundError, OSError):
                continue
            est_bytes = len(uri)
            if total_bytes + est_bytes > _MAX_HTML_ASSETS_TOTAL:
                break
            inlined[rel] = uri
            total_bytes += est_bytes
    return inlined


def _build_demo_btree_svg_data_uri() -> str:
    svg_ns = "http" + "://www.w3.org/2000/svg"
    svg = (
        f'<svg xmlns="{svg_ns}" viewBox="0 0 360 118" width="360" height="118">'
        '<rect x="2" y="2" width="356" height="114" rx="8" fill="#18181b" stroke="#3f3f46"/>'
        '<line x1="180" y1="36" x2="72" y2="74" stroke="#5b9cf6" stroke-width="1.5"/>'
        '<line x1="180" y1="36" x2="180" y2="74" stroke="#52525b" stroke-width="1.2"/>'
        '<line x1="180" y1="36" x2="288" y2="74" stroke="#52525b" stroke-width="1.2"/>'
        '<rect x="115" y="12" width="130" height="24" rx="5" fill="#232325" stroke="#5b9cf6"/>'
        '<text x="180" y="28" fill="#ededed" font-size="11" font-family="monospace" text-anchor="middle">[ 20 | 50 ]</text>'
        '<rect x="24" y="74" width="96" height="26" rx="5" fill="#232325" stroke="#4cc38a"/>'
        '<text x="72" y="91" fill="#ededed" font-size="11" font-family="monospace" text-anchor="middle">5  12  18</text>'
        '<rect x="132" y="74" width="96" height="26" rx="5" fill="#232325" stroke="#52525b"/>'
        '<text x="180" y="91" fill="#a1a1a6" font-size="11" font-family="monospace" text-anchor="middle">24  37  45</text>'
        '<rect x="240" y="74" width="96" height="26" rx="5" fill="#232325" stroke="#52525b"/>'
        '<text x="288" y="91" fill="#a1a1a6" font-size="11" font-family="monospace" text-anchor="middle">58  71  90</text>'
        '</svg>'
    )
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def _compute_days_left(deadline_iso: str | None, today: date) -> int | None:
    if deadline_iso is None:
        return None
    return (parse_iso_date(deadline_iso, "deadline") - today).days


def _summarize_errors(errors_list: list[dict[str, Any]]) -> dict[str, Any]:
    by_type = {err_type: 0 for err_type in ERROR_TYPES}
    open_count = 0
    resolved_count = 0
    hypercorrection_open = 0

    for err in errors_list:
        err_type = err.get("type")
        if isinstance(err_type, str) and err_type in by_type:
            by_type[err_type] += 1
        is_resolved = bool(err.get("resolved", False))
        if is_resolved:
            resolved_count += 1
        else:
            open_count += 1
            if err.get("hypercorrection_due") is not None:
                hypercorrection_open += 1

    return {
        "total": len(errors_list),
        "open": open_count,
        "resolved": resolved_count,
        "hypercorrection_open": hypercorrection_open,
        "by_type": by_type,
    }


def _collect_graph_nodes_and_edges(
    roadmap: dict[str, Any],
    mastery: dict[str, Any],
    outer_fringe_ids: set[str],
    cards_data: dict[str, Any],
    errors_data: dict[str, Any],
    today: date,
    readiness_map: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    mastery_nodes = mastery["nodes"]
    health_by_node = compute_node_health_metrics(
        roadmap=roadmap,
        mastery=mastery,
        cards_data=cards_data,
        errors_data=errors_data,
        today=today,
    )
    resolved_readiness = (
        readiness_map
        if readiness_map is not None
        else recompute_node_readiness(roadmap, mastery, cards_data, today=today)
    )
    dependents_map: dict[str, list[str]] = {node["id"]: [] for node in roadmap["nodes"]}
    valid_node_ids = {str(node["id"]) for node in roadmap["nodes"] if isinstance(node.get("id"), str)}
    edges: list[dict[str, str]] = []

    for node in roadmap["nodes"]:
        node_id = node["id"]
        for prereq_id in node.get("prerequisites", []):
            edges.append({"from": prereq_id, "to": node_id})
            dependents_map.setdefault(prereq_id, []).append(node_id)

    nodes: list[dict[str, Any]] = []
    for node in roadmap["nodes"]:
        node_id = node["id"]
        state = mastery_nodes.get(node_id)
        if not isinstance(state, dict):
            raise ValueError(f"Roadmap node {node_id!r} is missing from mastery.json.")
        gate_raw = state.get("gate")
        gate = gate_raw if isinstance(gate_raw, dict) else {}
        compass = compute_compass_path(roadmap, mastery, node_id)
        health = health_by_node[node_id]
        rd = resolved_readiness.get(node_id, {})
        red_flag_reasons = list(health["red_flag_reasons"])
        is_remedial = bool(rd.get("remedial", state.get("remedial", False)))
        if is_remedial and "remedial" not in red_flag_reasons:
            red_flag_reasons.append("remedial")
        nodes.append(
            {
                "id": node_id,
                "title": str(node.get("title", "")),
                "tier": int(node.get("tier", 0)),
                "exam_weight": resolve_effective_exam_weight(node),
                "high_weight": is_node_high_weight(node),
                "weight": node_weight(node),
                "why": normalize_node_why(node),
                "notes": resolve_node_notes(node, state),
                "mental_model": normalize_node_mental_model(state, node_id),
                "misconceptions": normalize_node_misconceptions(state, node_id),
                "source_ref": normalize_source_refs(node),
                "tags": normalize_node_tags(node),
                "target_bloom": str(node.get("target_bloom", "")),
                "prerequisites": list(node.get("prerequisites", [])),
                "encompassings": normalize_node_encompassings(node, valid_node_ids),
                "unmastered_prerequisites": compass["unmastered_prereqs"],
                "compass_steps": compass["ordered_steps"],
                "dependents": sorted(dependents_map.get(node_id, [])),
                "sources_user": list(node.get("sources_user", [])),
                "sources_auto": list(node.get("sources_auto", [])),
                "benchmark_refs": list(node.get("benchmark_refs", [])),
                "status": str(state.get("status", "locked")),
                "level": str(state.get("level", "novice")),
                "bkt_p_mastery": float(state.get("bkt_p_mastery", 0.0)),
                "attempts_in_window": int(state.get("attempts_in_window", 0)),
                "consecutive_correct": int(state.get("consecutive_correct", 0)),
                "wheel_spinning": bool(state.get("wheel_spinning", False)),
                "red_flag": bool(red_flag_reasons),
                "red_flag_reasons": red_flag_reasons,
                "remedial": is_remedial,
                "readiness": rd,
                "has_flagged_cards": health["has_flagged_cards"],
                "flagged_cards_count": health["flagged_cards_count"],
                "due_cards_count": health["due_cards_count"],
                "open_errors_count": health["open_errors_count"],
                "avg_card_stability": health["avg_card_stability"],
                "days_since_activity": health["days_since_activity"],
                "stale_14d": health["stale_14d"],
                "last_studied": state.get("last_studied"),
                "next_review": state.get("next_review"),
                "in_outer_fringe": node_id in outer_fringe_ids,
                "gate": {
                    "delayed_24h": bool(gate.get("delayed_24h", False)),
                    "serial_3_or_bkt": bool(gate.get("serial_3_or_bkt", False)),
                    "interleaved_transfer": bool(gate.get("interleaved_transfer", False)),
                    "solo_depth": bool(gate.get("solo_depth", False)),
                    "cbm_c3": bool(gate.get("cbm_c3", False)),
                    "format_ok": bool(gate.get("format_ok", False)),
                },
            }
        )

    nodes.sort(key=lambda item: (item["tier"], item["id"]))
    return nodes, edges


def _extract_card_fsrs_meta(record: dict[str, Any]) -> dict[str, Any]:
    fsrs_raw = record.get("fsrs")
    fsrs_data = fsrs_raw if isinstance(fsrs_raw, dict) else {}
    stability_raw = fsrs_data.get("stability")
    difficulty_raw = fsrs_data.get("difficulty")
    last_review_raw = fsrs_data.get("last_review")
    virtual_last_raw = fsrs_data.get("virtual_last_review")
    imp_streak_raw = fsrs_data.get("imp_streak", 0)
    return {
        "stability": (
            float(stability_raw)
            if not isinstance(stability_raw, bool) and isinstance(stability_raw, (int, float))
            else None
        ),
        "difficulty": (
            float(difficulty_raw)
            if not isinstance(difficulty_raw, bool) and isinstance(difficulty_raw, (int, float))
            else None
        ),
        "last_review": str(last_review_raw) if last_review_raw is not None else None,
        "virtual_last_review": str(virtual_last_raw) if virtual_last_raw is not None else None,
        "imp_streak": int(imp_streak_raw or 0) if not isinstance(imp_streak_raw, bool) else 0,
    }


def _serialize_cards_for_dashboard(
    cards_data: dict[str, Any],
    due_cards: list[dict[str, Any]],
    today: date,
    desired_retention: float,
    *,
    exam_date: date | None = None,
    weights_by_node: dict[str, float] | None = None,
    pull_forward_ids: set[str] | None = None,
    now_utc: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Enrich due and pull-forward cards with 'back' and FSRS-6 interval previews."""
    records_by_id: dict[str, dict[str, Any]] = {}
    for card in cards_data["cards"]:
        raw_id = card.get("id")
        if isinstance(raw_id, str):
            records_by_id[raw_id] = card
    w_map = weights_by_node or {}
    pf_ids = pull_forward_ids or set()

    enriched_due: list[dict[str, Any]] = []
    due_ids: set[str] = set()
    for item in due_cards:
        card_id = str(item.get("id", ""))
        due_ids.add(card_id)
        record = records_by_id.get(card_id, {})
        node_id = str(item.get("node_id", ""))
        enriched_due.append(
            {
                **item,
                **_extract_card_fsrs_meta(record),
                "back": str(record.get("back", "")),
                "flagged_for_review": bool(record.get("flagged_for_review", False)),
                "rating_intervals": preview_card_intervals(
                    record,
                    today,
                    desired_retention,
                    exam_date=exam_date,
                    node_weight=w_map.get(node_id, 1.0),
                    now_utc=now_utc,
                ),
            }
        )

    remaining_cards: list[dict[str, Any]] = []
    for card in cards_data["cards"]:
        card_id = str(card.get("id", ""))
        if card_id in due_ids:
            continue
        fsrs_data = card.get("fsrs") if isinstance(card.get("fsrs"), dict) else {}
        due_raw = fsrs_data.get("due")
        node_id = str(card.get("node_id", ""))
        entry: dict[str, Any] = {
            "id": card_id,
            "node_id": node_id,
            "type": str(card.get("type", "")),
            "front": str(card.get("front", "")),
            "back": str(card.get("back", "")),
            "state": str(fsrs_data.get("state", "new")),
            "due": str(due_raw) if due_raw is not None else None,
            "reps": int(fsrs_data.get("reps", 0)),
            "lapses": int(fsrs_data.get("lapses", 0)),
            **_extract_card_fsrs_meta(card),
            "is_due": False,
            "pull_forward": card_id in pf_ids,
            "flagged_for_review": bool(card.get("flagged_for_review", False)),
        }
        if card_id in pf_ids:
            entry["rating_intervals"] = preview_card_intervals(
                card,
                today,
                desired_retention,
                exam_date=exam_date,
                node_weight=w_map.get(node_id, 1.0),
                now_utc=now_utc,
            )
        remaining_cards.append(entry)
    remaining_cards.sort(key=lambda item: (item["due"] or "", item["node_id"], item["id"]))

    all_cards = [
        {
            "id": str(item.get("id", "")),
            "node_id": str(item.get("node_id", "")),
            "type": str(item.get("type", "")),
            "front": str(item.get("front", "")),
            "back": item["back"],
            "state": str(item.get("state", "new")),
            "due": item.get("due"),
            "reps": int(item.get("reps", 0)),
            "lapses": int(item.get("lapses", 0)),
            "stability": item.get("stability"),
            "difficulty": item.get("difficulty"),
            "last_review": item.get("last_review"),
            "virtual_last_review": item.get("virtual_last_review"),
            "imp_streak": int(item.get("imp_streak", 0) or 0),
            "is_due": True,
            "pull_forward": False,
            "flagged_for_review": bool(item.get("flagged_for_review", False)),
            "rating_intervals": item.get("rating_intervals", {}),
        }
        for item in enriched_due
    ] + remaining_cards

    return enriched_due, all_cards


def _build_goal_snapshot_from_data(
    *,
    goal_id: str,
    roadmap: dict[str, Any],
    mastery: dict[str, Any],
    cards_data: dict[str, Any],
    errors_data: dict[str, Any],
    profile: dict[str, Any],
    today: date,
    now_utc: datetime | None,
    paths: TrackerPaths | None = None,
    inline_assets: dict[str, str] | None = None,
    review_log_events: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    status_counts = summarize_goal_status(mastery)
    fringe_items = compute_outer_fringe(roadmap, mastery)
    outer_fringe_ids = {item["id"] for item in fringe_items}
    due_report = collect_due_items(
        mastery=mastery,
        cards_data=cards_data,
        errors_data=errors_data,
        today=today,
        roadmap=roadmap,
        now_utc=now_utc,
    )
    exam_cfg = get_goal_exam_config(profile, goal_id)
    desired_retention = exam_cfg["desired_retention"]
    exam_date_iso = exam_cfg["exam_date"]
    exam_date_obj = parse_iso_date(exam_date_iso, "exam_date") if exam_date_iso else None
    weights_by_node = {
        node["id"]: node_weight(node)
        for node in roadmap.get("nodes", [])
        if isinstance(node, dict) and isinstance(node.get("id"), str)
    }
    readiness_map = recompute_node_readiness(roadmap, mastery, cards_data, today=today, now_utc=now_utc)
    daily_plan = build_daily_plan(
        roadmap,
        mastery,
        cards_data,
        exam_cfg,
        today=today,
        now_utc=now_utc,
        errors_data=errors_data,
        readiness=readiness_map,
    )
    pull_forward_ids = {
        str(item["id"])
        for item in daily_plan.get("queue", [])
        if item.get("pull_forward") and item.get("id")
    }
    enriched_due_cards, all_cards = _serialize_cards_for_dashboard(
        cards_data,
        due_report["cards"],
        today,
        desired_retention,
        exam_date=exam_date_obj,
        weights_by_node=weights_by_node,
        pull_forward_ids=pull_forward_ids,
        now_utc=now_utc,
    )
    due_report = {**due_report, "cards": enriched_due_cards}
    nodes, edges = _collect_graph_nodes_and_edges(
        roadmap,
        mastery,
        outer_fringe_ids,
        cards_data,
        errors_data,
        today,
        readiness_map=readiness_map,
    )
    anti_stupor = compute_anti_stupor_step(
        roadmap=roadmap,
        mastery=mastery,
        cards_data=cards_data,
        errors_data=errors_data,
        today=today,
        now_utc=now_utc,
    )
    fsrs_forecast = compute_fsrs_forecast(cards_data, today, days=7)
    activity_stats = compute_activity_stats(mastery, cards_data, today)
    resolved_assets = (
        dict(inline_assets)
        if inline_assets is not None
        else _collect_inline_assets_for_goal(paths, goal_id, roadmap, mastery, cards_data)
    )

    deadline = get_goal_deadline(profile, goal_id)
    format_constraints_raw = roadmap.get("format_constraints", [])
    format_constraints = (
        [str(item) for item in format_constraints_raw]
        if isinstance(format_constraints_raw, list)
        else []
    )

    resolved_events = (
        list(review_log_events)
        if review_log_events is not None
        else (read_review_log_events(paths.review_log_path(goal_id)) if paths is not None else [])
    )
    calibration = compute_confidence_calibration(resolved_events, goal_id=goal_id)

    return {
        "goal_id": goal_id,
        "title": str(roadmap.get("title", goal_id)),
        "domain": str(roadmap.get("domain", "universal")),
        "deadline": deadline,
        "exam_date": exam_date_iso,
        "daily_review_limit": exam_cfg["daily_review_limit"],
        "days_left": _compute_days_left(exam_date_iso or deadline, today),
        "desired_retention": desired_retention,
        "daily_plan": daily_plan,
        "calibration": calibration,
        "why": get_goal_why(profile, goal_id),
        "format_constraints": format_constraints,
        "status_counts": status_counts,
        "error_summary": _summarize_errors(errors_data["errors"]),
        "due": due_report,
        "nodes": nodes,
        "edges": edges,
        "errors": list(errors_data["errors"]),
        "cards": all_cards,
        "cards_total": len(cards_data["cards"]),
        "flagged_cards_total": sum(1 for card in all_cards if card["flagged_for_review"]),
        "red_flag_nodes_total": sum(1 for node in nodes if node["red_flag"]),
        "anti_stupor": anti_stupor,
        "fsrs_forecast": fsrs_forecast,
        "activity_stats": activity_stats,
        "inline_assets": resolved_assets,
    }


def _build_goal_snapshot(
    paths: TrackerPaths,
    profile: dict[str, Any],
    goal_id: str,
    today: date,
    now_utc: datetime | None,
) -> dict[str, Any]:
    return _build_goal_snapshot_from_data(
        goal_id=goal_id,
        roadmap=load_roadmap(paths, goal_id),
        mastery=load_mastery(paths, goal_id),
        cards_data=load_cards(paths, goal_id),
        errors_data=load_errors(paths, goal_id),
        profile=profile,
        today=today,
        now_utc=now_utc,
        paths=paths,
    )


def _demo_gate(*, all_true: bool = False, **overrides: bool) -> dict[str, bool]:
    gate = {
        "delayed_24h": all_true,
        "serial_3_or_bkt": all_true,
        "interleaved_transfer": all_true,
        "solo_depth": all_true,
        "cbm_c3": all_true,
        "format_ok": all_true,
    }
    gate.update(overrides)
    return gate


def build_demo_workspace_state(today: date) -> dict[str, Any]:
    """Create an in-memory demonstration workspace without reading or writing disk."""
    deadline = (today + timedelta(days=42)).isoformat()
    two_days_ago = (today - timedelta(days=2)).isoformat()
    yesterday = (today - timedelta(days=1)).isoformat()
    three_days_ago = (today - timedelta(days=3)).isoformat()
    six_days_ago = (today - timedelta(days=6)).isoformat()
    eighteen_days_ago = (today - timedelta(days=18)).isoformat()
    in_1_day = (today + timedelta(days=1)).isoformat()
    in_2_days = (today + timedelta(days=2)).isoformat()
    in_4_days = (today + timedelta(days=4)).isoformat()
    in_6_days = (today + timedelta(days=6)).isoformat()

    profile: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "active_goal": DEMO_GOAL_ID,
        "default_desired_retention": 0.88,
        "goals": {
            DEMO_GOAL_ID: {
                "deadline": deadline,
                "exam_date": deadline,
                "daily_review_limit": 60,
                "desired_retention": 0.88,
                "why": "Build production-ready async Python APIs with solid testing and SQL fundamentals",
            }
        },
    }

    roadmap: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "goal_id": DEMO_GOAL_ID,
        "title": "Python Backend APIs (Demo)",
        "domain": "programming",
        "format_constraints": [
            "Include explicit type annotations on all public endpoint and service signatures.",
            "Validate request payloads with Pydantic models and handle expected HTTP errors explicitly.",
            "Cover happy path and edge cases with isolated pytest tests before marking a topic mastered.",
        ],
        "nodes": [
            {
                "id": "py_types_data",
                "title": "Typing & Data Structures",
                "tier": 0,
                "exam_weight": "high",
                "high_weight": True,
                "tags": ["python", "core"],
                "why": "Explicit types catch payload bugs early and drive Pydantic/FastAPI schemas.",
                "source_ref": [{"file": "sources/user/python_typing.md", "page": "generics", "label": "Typing Cheatsheet"}],
                "target_bloom": "apply",
                "prerequisites": [],
                "sources_user": ["notes/python_typing.md"],
                "sources_auto": [],
                "benchmark_refs": ["bench-py-01"],
            },
            {
                "id": "git_workflows",
                "title": "Git Branching & PR Hygiene",
                "tier": 0,
                "exam_weight": "low",
                "tags": ["git", "workflow"],
                "why": "Clean atomic PRs keep team reviews fast and rollbacks safe.",
                "target_bloom": "apply",
                "prerequisites": [],
                "sources_user": [],
                "sources_auto": ["docs/git_basics.md"],
                "benchmark_refs": [],
            },
            {
                "id": "http_rest_basics",
                "title": "HTTP Methods & Status Codes",
                "tier": 0,
                "exam_weight": "high",
                "high_weight": True,
                "tags": ["http", "api"],
                "why": "Clients and proxies rely on idempotency and exact 4xx/5xx semantics.",
                "source_ref": [{"file": "sources/user/http_cheatsheet.pdf", "page": 3, "label": "HTTP Status Guide"}],
                "target_bloom": "understand",
                "prerequisites": [],
                "sources_user": ["notes/http_cheatsheet.md"],
                "sources_auto": [],
                "benchmark_refs": ["bench-http-01"],
            },
            {
                "id": "sql_joins_indexes",
                "title": "SQL Joins & B-Tree Indexes",
                "tier": 1,
                "exam_weight": "high",
                "high_weight": True,
                "tags": ["sql", "db"],
                "why": "Turns full-table scans $O(N)$ into logarithmic index lookups $O(\\log_B N)$.",
                "source_ref": [{"file": "sources/user/sql_indexing.pdf", "page": 14, "label": "B-Tree Indexing"}],
                "target_bloom": "analyze",
                "prerequisites": ["py_types_data"],
                "encompassings": {"py_types_data": 0.4},
                "sources_user": ["notes/sql_indexing.md"],
                "sources_auto": [],
                "benchmark_refs": ["bench-sql-02"],
            },
            {
                "id": "fastapi_routing",
                "title": "FastAPI Routing & Dependencies",
                "tier": 1,
                "exam_weight": "high",
                "high_weight": True,
                "tags": ["fastapi", "routing"],
                "why": "Core request dispatch and dependency injection layer of the service.",
                "source_ref": [{"file": "sources/auto/fastapi_deps.md", "page": "route-order", "label": "FastAPI Routing"}],
                "target_bloom": "apply",
                "prerequisites": ["http_rest_basics", "py_types_data"],
                "encompassings": {"http_rest_basics": 0.8, "py_types_data": 0.7},
                "sources_user": [],
                "sources_auto": ["docs/fastapi_deps.md"],
                "benchmark_refs": ["bench-api-03"],
            },
            {
                "id": "pydantic_validation",
                "title": "Pydantic Schemas & Validation",
                "tier": 1,
                "exam_weight": "medium",
                "tags": ["validation", "fastapi"],
                "why": "Enforces strict input boundaries before business logic runs.",
                "target_bloom": "apply",
                "prerequisites": ["py_types_data"],
                "encompassings": {"py_types_data": 0.9},
                "sources_user": [],
                "sources_auto": ["docs/pydantic_v2.md"],
                "benchmark_refs": [],
            },
            {
                "id": "pytest_fixtures",
                "title": "Pytest Fixtures & Mocking",
                "tier": 1,
                "exam_weight": "high",
                "high_weight": True,
                "tags": ["testing", "pytest"],
                "why": "Isolated tests verify edge cases safely without hitting live databases.",
                "target_bloom": "apply",
                "prerequisites": ["py_types_data", "git_workflows"],
                "encompassings": {"py_types_data": 0.5},
                "sources_user": ["notes/testing_patterns.md"],
                "sources_auto": [],
                "benchmark_refs": ["bench-test-01"],
            },
            {
                "id": "async_concurrency",
                "title": "Asyncio Event Loop & Timeouts",
                "tier": 2,
                "exam_weight": "medium",
                "tags": ["asyncio", "performance"],
                "why": "Prevents thread starvation and runaway latency under concurrent I/O.",
                "target_bloom": "analyze",
                "prerequisites": ["py_types_data", "http_rest_basics"],
                "encompassings": {"http_rest_basics": 0.5},
                "sources_user": [],
                "sources_auto": ["docs/asyncio_guide.md"],
                "benchmark_refs": [],
            },
            {
                "id": "sqlalchemy_transactions",
                "title": "SQLAlchemy Sessions & Locks",
                "tier": 2,
                "exam_weight": "high",
                "high_weight": True,
                "tags": ["sql", "transactions"],
                "why": "Guarantees atomicity and prevents lost updates under concurrent writes.",
                "target_bloom": "analyze",
                "prerequisites": ["sql_joins_indexes", "py_types_data"],
                "encompassings": {"sql_joins_indexes": 0.75},
                "sources_user": [],
                "sources_auto": [],
                "benchmark_refs": ["bench-sql-05"],
            },
            {
                "id": "auth_jwt_sessions",
                "title": "Auth, OAuth2 & Session Security",
                "tier": 2,
                "exam_weight": "high",
                "high_weight": True,
                "tags": ["security", "oauth2"],
                "why": "Protects user data against token forgery, CSRF, and privilege escalation.",
                "target_bloom": "evaluate",
                "prerequisites": ["fastapi_routing", "http_rest_basics"],
                "encompassings": {"fastapi_routing": 0.7, "http_rest_basics": 0.6},
                "sources_user": [],
                "sources_auto": [],
                "benchmark_refs": ["bench-sec-02"],
            },
            {
                "id": "prod_observability_deploy",
                "title": "Logging, Metrics & Deployment",
                "tier": 3,
                "exam_weight": "high",
                "high_weight": True,
                "tags": ["ops", "deploy"],
                "why": "Makes latency spikes, error rates, and rollbacks visible in production.",
                "target_bloom": "evaluate",
                "prerequisites": ["auth_jwt_sessions", "sqlalchemy_transactions", "pytest_fixtures"],
                "encompassings": {"auth_jwt_sessions": 0.5, "pytest_fixtures": 0.6, "fastapi_routing": 0.4},
                "sources_user": [],
                "sources_auto": [],
                "benchmark_refs": ["bench-ops-01"],
            },
        ],
    }

    mastery: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "goal_id": DEMO_GOAL_ID,
        "nodes": {
            "py_types_data": {
                "status": "mastered",
                "level": "intermediate",
                "bkt_p_mastery": 0.96,
                "attempts_in_window": 4,
                "consecutive_correct": 4,
                "wheel_spinning": False,
                "last_studied": six_days_ago,
                "next_review": (today + timedelta(days=12)).isoformat(),
                "mental_model": [
                    "Type annotations document API contracts and drive Pydantic validation automatically.",
                ],
                "gate": _demo_gate(all_true=True),
            },
            "git_workflows": {
                "status": "mastered",
                "level": "intermediate",
                "bkt_p_mastery": 0.95,
                "attempts_in_window": 3,
                "consecutive_correct": 3,
                "wheel_spinning": False,
                "last_studied": eighteen_days_ago,
                "next_review": (today + timedelta(days=14)).isoformat(),
                "notes": "Revisit interactive rebase flags before next release.",
                "gate": _demo_gate(all_true=True),
            },
            "http_rest_basics": {
                "status": "mastered",
                "level": "intermediate",
                "bkt_p_mastery": 0.98,
                "attempts_in_window": 5,
                "consecutive_correct": 5,
                "wheel_spinning": False,
                "last_studied": three_days_ago,
                "next_review": (today + timedelta(days=10)).isoformat(),
                "mental_model": [
                    "GET/PUT/DELETE are idempotent; POST creates resources and may not be safe to retry blindly.",
                ],
                "gate": _demo_gate(all_true=True),
            },
            "sql_joins_indexes": {
                "status": "provisional",
                "level": "intermediate",
                "bkt_p_mastery": 0.84,
                "attempts_in_window": 3,
                "consecutive_correct": 3,
                "wheel_spinning": False,
                "last_studied": two_days_ago,
                "next_review": today.isoformat(),
                "mental_model": [
                    "Put optional right-table conditions inside ON; WHERE discards NULL-extended rows.",
                    "Composite B-Tree indexes match prefixes from left to right.",
                ],
                "gate": _demo_gate(
                    serial_3_or_bkt=True,
                    solo_depth=True,
                    cbm_c3=True,
                    format_ok=True,
                ),
            },
            "fastapi_routing": {
                "status": "in_progress",
                "level": "novice",
                "bkt_p_mastery": 0.68,
                "attempts_in_window": 5,
                "consecutive_correct": 1,
                "wheel_spinning": False,
                "last_studied": yesterday,
                "next_review": None,
                "notes": "Pitfall: declare `/users/me` BEFORE `/users/{user_id}` so path matching works.",
                "mental_model": [
                    "Routes match top-to-bottom in declaration order, not by specificity.",
                ],
                "misconceptions": [
                    "Assumed FastAPI picks static path routes over parameterized ones automatically.",
                ],
                "gate": _demo_gate(format_ok=True, solo_depth=True),
            },
            "pydantic_validation": {
                "status": "in_progress",
                "level": "intermediate",
                "bkt_p_mastery": 0.74,
                "attempts_in_window": 3,
                "consecutive_correct": 2,
                "wheel_spinning": False,
                "last_studied": yesterday,
                "next_review": None,
                "gate": _demo_gate(format_ok=True, interleaved_transfer=True),
            },
            "pytest_fixtures": {
                "status": "available",
                "level": "novice",
                "bkt_p_mastery": 0.20,
                "attempts_in_window": 0,
                "consecutive_correct": 0,
                "wheel_spinning": False,
                "last_studied": None,
                "next_review": None,
                "gate": _demo_gate(),
            },
            "async_concurrency": {
                "status": "available",
                "level": "novice",
                "bkt_p_mastery": 0.20,
                "attempts_in_window": 0,
                "consecutive_correct": 0,
                "wheel_spinning": False,
                "last_studied": None,
                "next_review": None,
                "gate": _demo_gate(),
            },
            "sqlalchemy_transactions": {
                "status": "locked",
                "level": "novice",
                "bkt_p_mastery": 0.0,
                "attempts_in_window": 0,
                "consecutive_correct": 0,
                "wheel_spinning": False,
                "last_studied": None,
                "next_review": None,
                "misconceptions": [
                    "Read-modify-write in Python memory does not prevent lost updates across concurrent sessions.",
                ],
                "gate": _demo_gate(),
            },
            "auth_jwt_sessions": {
                "status": "locked",
                "level": "novice",
                "bkt_p_mastery": 0.0,
                "attempts_in_window": 0,
                "consecutive_correct": 0,
                "wheel_spinning": False,
                "last_studied": None,
                "next_review": None,
                "gate": _demo_gate(),
            },
            "prod_observability_deploy": {
                "status": "locked",
                "level": "novice",
                "bkt_p_mastery": 0.0,
                "attempts_in_window": 0,
                "consecutive_correct": 0,
                "wheel_spinning": False,
                "last_studied": None,
                "next_review": None,
                "gate": _demo_gate(),
            },
        },
    }

    errors_data: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "errors": [
            {
                "id": "err-demo-001",
                "date": yesterday,
                "node_id": "fastapi_routing",
                "type": "rule",
                "cbm_confidence": 3,
                "hypercorrection_due": today.isoformat(),
                "what_happened": "Placed static route /users/me after /users/{user_id}, so FastAPI tried to parse 'me' as int.",
                "root_cause": "Assumed FastAPI orders path routes by specificity rather than declaration order.",
                "fix_action": "Declare fixed routes before parameterized routes and add a regression test for /users/me.",
                "resolved": False,
            },
            {
                "id": "err-demo-002",
                "date": three_days_ago,
                "node_id": "sql_joins_indexes",
                "type": "knowledge",
                "cbm_confidence": 2,
                "hypercorrection_due": None,
                "what_happened": "Filtered a LEFT JOIN right-table column in WHERE, silently turning it into an INNER JOIN.",
                "root_cause": "Confused join-matching predicates (ON) with post-join filtering (WHERE).",
                "fix_action": "Move optional right-table predicates into the ON clause to keep unmatched left rows.",
                "resolved": True,
            },
        ],
    }

    cards_data: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "cards": [
            {
                "id": "card-demo-001",
                "node_id": "fastapi_routing",
                "type": "concept",
                "front": "Why must `/users/me` be declared before `/users/{user_id}` in FastAPI?\n```python\n@app.get(\"/users/me\")\nasync def read_me(): ...\n```",
                "back": "FastAPI evaluates path operations in declaration order, so `/{user_id}` captures `'me'` first and fails `int` validation.\n```python\n# Always put fixed routes before parameterized ones\n@app.get(\"/users/me\")\nasync def me() -> dict[str, str]:\n    return {\"role\": \"admin\"}\n```",
                "flagged_for_review": False,
                "fsrs": {
                    "stability": None,
                    "difficulty": None,
                    "due": today.isoformat(),
                    "state": "new",
                    "reps": 0,
                    "lapses": 0,
                },
            },
            {
                "id": "card-demo-002",
                "node_id": "sql_joins_indexes",
                "type": "contrast",
                "front": "LEFT JOIN: what changes when you move `right.active = true` from `ON` to `WHERE`? Index lookup cost: $O(\\log_B N)$.",
                "back": "In `WHERE`, NULL-extended rows are dropped (effectively an INNER JOIN).\n```sql\nSELECT u.id, o.total\nFROM users u\nLEFT JOIN orders o ON o.user_id = u.id AND o.active = true;\n```\n![B-Tree lookup](assets/btree_lookup.svg)",
                "flagged_for_review": False,
                "fsrs": {
                    "stability": 2.1,
                    "difficulty": 5.4,
                    "due": yesterday,
                    "state": "learning",
                    "reps": 2,
                    "lapses": 0,
                    "last_review": three_days_ago,
                },
            },
            {
                "id": "card-demo-003",
                "node_id": "pytest_fixtures",
                "type": "cloze",
                "front": "In a pytest fixture, replace `return` with ___ when you need teardown logic. Amortized cost: $O(1)$ per test.",
                "back": "`yield` — setup runs before `yield`, and teardown runs after `yield` even when the test fails.",
                "flagged_for_review": False,
                "fsrs": {
                    "stability": 6.5,
                    "difficulty": 4.8,
                    "due": two_days_ago,
                    "state": "review",
                    "reps": 4,
                    "lapses": 1,
                    "last_review": six_days_ago,
                },
            },
            {
                "id": "card-demo-004",
                "node_id": "async_concurrency",
                "type": "concept",
                "front": "Which law connects queue concurrency $L$, arrival rate $\\lambda$, and latency $W$?",
                "back": "Little's Law:\n$$L = \\lambda \\cdot W$$\nWhen latency spikes under load, active in-flight requests grow proportionally.",
                "flagged_for_review": True,
                "fsrs": {
                    "stability": 4.2,
                    "difficulty": 5.9,
                    "due": in_1_day,
                    "state": "review",
                    "reps": 3,
                    "lapses": 0,
                    "last_review": yesterday,
                },
            },
            {
                "id": "card-demo-005",
                "node_id": "sqlalchemy_transactions",
                "type": "contrast",
                "front": "What prevents lost updates when two sessions decrement the same balance row?",
                "back": "Row-level locking via `SELECT ... FOR UPDATE` inside one atomic transaction (or optimistic version check).",
                "flagged_for_review": False,
                "fsrs": {
                    "stability": 1.8,
                    "difficulty": 6.8,
                    "due": in_2_days,
                    "state": "relearning",
                    "reps": 5,
                    "lapses": 2,
                    "last_review": two_days_ago,
                },
            },
            {
                "id": "card-demo-006",
                "node_id": "async_concurrency",
                "type": "cloze",
                "front": "In Python 3.11+, wrap slow external calls with `async with asyncio.___(2.0):`",
                "back": "`timeout` — cancels the inner coroutine cleanly when the deadline expires.",
                "flagged_for_review": False,
                "fsrs": {
                    "stability": 5.6,
                    "difficulty": 4.5,
                    "due": in_2_days,
                    "state": "review",
                    "reps": 3,
                    "lapses": 0,
                    "last_review": three_days_ago,
                },
            },
            {
                "id": "card-demo-007",
                "node_id": "pydantic_validation",
                "type": "concept",
                "front": "Why prefer Pydantic v2 `model_validate` over raw dict indexing at API boundaries?",
                "back": "It validates field types, constraints, and unknown keys explicitly, returning structured HTTP 422 errors.",
                "flagged_for_review": False,
                "fsrs": {
                    "stability": 7.1,
                    "difficulty": 4.2,
                    "due": in_4_days,
                    "state": "review",
                    "reps": 4,
                    "lapses": 0,
                    "last_review": yesterday,
                },
            },
            {
                "id": "card-demo-008",
                "node_id": "auth_jwt_sessions",
                "type": "concept",
                "front": "Which JWT claims must always be verified before trusting a bearer token?",
                "back": "Signature (pinned algorithm), `exp` (expiration), `iss` (issuer), and `aud` (audience).",
                "flagged_for_review": False,
                "fsrs": {
                    "stability": 9.0,
                    "difficulty": 4.9,
                    "due": in_6_days,
                    "state": "review",
                    "reps": 5,
                    "lapses": 0,
                    "last_review": two_days_ago,
                },
            },
            {
                "id": "card-demo-009",
                "node_id": "py_types_data",
                "type": "concept",
                "front": "When should you prefer `TypedDict` over `dict[str, Any]` for JSON payloads?",
                "back": "When the mapping has a fixed set of string keys with known per-key value types.",
                "flagged_for_review": False,
                "fsrs": {
                    "stability": 18.0,
                    "difficulty": 4.6,
                    "due": (today + timedelta(days=10)).isoformat(),
                    "state": "review",
                    "reps": 4,
                    "lapses": 0,
                    "last_review": (today - timedelta(days=8)).isoformat(),
                },
            },
            {
                "id": "card-demo-010",
                "node_id": "http_rest_basics",
                "type": "contrast",
                "front": "Why is `PUT /orders/42` idempotent while `POST /orders` is not?",
                "back": "`PUT` replaces the target resource state identically on retries; `POST` may create duplicates.",
                "flagged_for_review": False,
                "fsrs": {
                    "stability": 18.0,
                    "difficulty": 4.6,
                    "due": (today + timedelta(days=10)).isoformat(),
                    "state": "review",
                    "reps": 4,
                    "lapses": 0,
                    "last_review": (today - timedelta(days=8)).isoformat(),
                },
            },
        ],
    }

    demo_review_log: list[dict[str, Any]] = [
        {"event_id": "demo-cal-01", "type": "confidence_check", "source_type": "explicit", "ts_utc": f"{three_days_ago}T10:00:00Z", "study_day": three_days_ago, "node_id": "py_types_data", "confidence": 3, "correct": True},
        {"event_id": "demo-cal-02", "type": "confidence_check", "source_type": "explicit", "ts_utc": f"{three_days_ago}T10:05:00Z", "study_day": three_days_ago, "node_id": "http_rest_basics", "confidence": 3, "correct": True},
        {"event_id": "demo-cal-03", "type": "confidence_check", "source_type": "explicit", "ts_utc": f"{two_days_ago}T10:10:00Z", "study_day": two_days_ago, "node_id": "sql_joins_indexes", "confidence": 3, "correct": True},
        {"event_id": "demo-cal-04", "type": "confidence_check", "source_type": "explicit", "ts_utc": f"{two_days_ago}T10:15:00Z", "study_day": two_days_ago, "node_id": "fastapi_routing", "confidence": 3, "correct": True},
        {"event_id": "demo-cal-05", "type": "confidence_check", "source_type": "explicit", "ts_utc": f"{yesterday}T10:20:00Z", "study_day": yesterday, "node_id": "fastapi_routing", "confidence": 3, "correct": False},
        {"event_id": "demo-cal-06", "type": "confidence_check", "source_type": "explicit", "ts_utc": f"{two_days_ago}T11:00:00Z", "study_day": two_days_ago, "node_id": "pydantic_validation", "confidence": 2, "correct": True},
        {"event_id": "demo-cal-07", "type": "confidence_check", "source_type": "explicit", "ts_utc": f"{yesterday}T11:05:00Z", "study_day": yesterday, "node_id": "sql_joins_indexes", "confidence": 2, "correct": True},
        {"event_id": "demo-cal-08", "type": "confidence_check", "source_type": "explicit", "ts_utc": f"{yesterday}T11:10:00Z", "study_day": yesterday, "node_id": "pydantic_validation", "confidence": 2, "correct": False},
        {"event_id": "demo-cal-09", "type": "confidence_check", "source_type": "explicit", "ts_utc": f"{yesterday}T12:00:00Z", "study_day": yesterday, "node_id": "async_concurrency", "confidence": 1, "correct": True},
        {"event_id": "demo-cal-10", "type": "confidence_check", "source_type": "explicit", "ts_utc": f"{yesterday}T12:05:00Z", "study_day": yesterday, "node_id": "sqlalchemy_transactions", "confidence": 1, "correct": False},
    ]

    return {
        "profile": profile,
        "goal_id": DEMO_GOAL_ID,
        "roadmap": roadmap,
        "mastery": mastery,
        "cards_data": cards_data,
        "errors_data": errors_data,
        "review_log": demo_review_log,
        "inline_assets": {"assets/btree_lookup.svg": _build_demo_btree_svg_data_uri()},
    }


def build_demo_payload_from_state(demo_state: dict[str, Any], today: date) -> dict[str, Any]:
    """Serialize an existing in-memory demo state dict into a dashboard payload."""
    goal_id = str(demo_state["goal_id"])
    now_utc = datetime.now(timezone.utc) if today == date.today() else None
    snapshot = _build_goal_snapshot_from_data(
        goal_id=goal_id,
        roadmap=demo_state["roadmap"],
        mastery=demo_state["mastery"],
        cards_data=demo_state["cards_data"],
        errors_data=demo_state["errors_data"],
        profile=demo_state["profile"],
        today=today,
        now_utc=now_utc,
        inline_assets=demo_state.get("inline_assets", {}),
        review_log_events=demo_state.get("review_log", []),
    )
    return {
        "generated_at": today.isoformat(),
        "active_goal": goal_id,
        "selected_goal": goal_id,
        "goals": [snapshot],
        "profile_missing": False,
        "demo_mode": True,
    }


def build_demo_dashboard_payload(today: date) -> dict[str, Any]:
    """Build a fresh in-memory demonstration dashboard payload with zero disk I/O."""
    return build_demo_payload_from_state(build_demo_workspace_state(today), today)


def build_dashboard_payload(
    paths: TrackerPaths,
    today: date,
    explicit_goal: str | None = None,
) -> dict[str, Any]:
    """Build the complete JSON-serializable dashboard payload for one or all goals."""
    if not paths.profile_path.is_file():
        if explicit_goal is not None:
            raise FileNotFoundError(f"Required profile file not found: {paths.profile_path}")
        return {
            "generated_at": today.isoformat(),
            "active_goal": None,
            "selected_goal": None,
            "goals": [],
            "profile_missing": True,
        }

    profile = load_profile(paths)
    active_raw = profile.get("active_goal")
    active_goal = (
        validate_goal_id(active_raw)
        if isinstance(active_raw, str) and active_raw.strip()
        else None
    )

    if explicit_goal is not None:
        target_ids = [validate_goal_id(explicit_goal)]
    else:
        target_ids = [
            gid
            for gid in list_goal_ids(paths, profile)
            if paths.roadmap_path(gid).is_file() and paths.mastery_path(gid).is_file()
        ]

    now_utc = datetime.now(timezone.utc) if today == date.today() else None
    snapshots = [
        _build_goal_snapshot(paths, profile, gid, today, now_utc)
        for gid in target_ids
    ]

    snapshot_ids = [item["goal_id"] for item in snapshots]
    if active_goal in snapshot_ids:
        selected_goal: str | None = active_goal
    elif snapshot_ids:
        selected_goal = snapshot_ids[0]
    else:
        selected_goal = None

    return {
        "generated_at": today.isoformat(),
        "active_goal": active_goal,
        "selected_goal": selected_goal,
        "goals": snapshots,
        "profile_missing": False,
    }
