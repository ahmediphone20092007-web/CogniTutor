"""Build validated dashboard payloads by reusing CogniTutor tracking modules."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from tracking.config import SCHEMA_VERSION, TrackerPaths, parse_iso_date, validate_goal_id
from tracking.queries import collect_due_items, compute_outer_fringe, summarize_goal_status
from tracking.storage import (
    get_desired_retention,
    get_goal_deadline,
    get_goal_why,
    list_goal_ids,
    load_cards,
    load_errors,
    load_mastery,
    load_profile,
    load_roadmap,
)

ERROR_TYPES = ("slip", "lapse", "rule", "knowledge")
DEMO_GOAL_ID = "demo-python-backend"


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
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    mastery_nodes = mastery["nodes"]
    dependents_map: dict[str, list[str]] = {node["id"]: [] for node in roadmap["nodes"]}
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
        nodes.append(
            {
                "id": node_id,
                "title": str(node.get("title", "")),
                "tier": int(node.get("tier", 0)),
                "exam_weight": str(node.get("exam_weight", "low")),
                "target_bloom": str(node.get("target_bloom", "")),
                "prerequisites": list(node.get("prerequisites", [])),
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


def _serialize_cards_for_dashboard(
    cards_data: dict[str, Any],
    due_cards: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Enrich due cards with 'back' and build full ordered card list for the dashboard UI."""
    records_by_id: dict[str, dict[str, Any]] = {}
    for card in cards_data["cards"]:
        raw_id = card.get("id")
        if isinstance(raw_id, str):
            records_by_id[raw_id] = card

    enriched_due: list[dict[str, Any]] = []
    due_ids: set[str] = set()
    for item in due_cards:
        card_id = str(item.get("id", ""))
        due_ids.add(card_id)
        record = records_by_id.get(card_id, {})
        enriched_due.append(
            {
                **item,
                "back": str(record.get("back", "")),
                "flagged_for_review": bool(record.get("flagged_for_review", False)),
            }
        )

    remaining_cards: list[dict[str, Any]] = []
    for card in cards_data["cards"]:
        card_id = str(card.get("id", ""))
        if card_id in due_ids:
            continue
        fsrs_data = card.get("fsrs") if isinstance(card.get("fsrs"), dict) else {}
        due_raw = fsrs_data.get("due")
        remaining_cards.append(
            {
                "id": card_id,
                "node_id": str(card.get("node_id", "")),
                "type": str(card.get("type", "")),
                "front": str(card.get("front", "")),
                "back": str(card.get("back", "")),
                "state": str(fsrs_data.get("state", "new")),
                "due": str(due_raw) if due_raw is not None else None,
                "reps": int(fsrs_data.get("reps", 0)),
                "lapses": int(fsrs_data.get("lapses", 0)),
                "is_due": False,
                "flagged_for_review": bool(card.get("flagged_for_review", False)),
            }
        )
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
            "is_due": True,
            "flagged_for_review": bool(item.get("flagged_for_review", False)),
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
    enriched_due_cards, all_cards = _serialize_cards_for_dashboard(cards_data, due_report["cards"])
    due_report = {**due_report, "cards": enriched_due_cards}
    nodes, edges = _collect_graph_nodes_and_edges(roadmap, mastery, outer_fringe_ids)

    deadline = get_goal_deadline(profile, goal_id)
    format_constraints_raw = roadmap.get("format_constraints", [])
    format_constraints = (
        [str(item) for item in format_constraints_raw]
        if isinstance(format_constraints_raw, list)
        else []
    )

    return {
        "goal_id": goal_id,
        "title": str(roadmap.get("title", goal_id)),
        "domain": str(roadmap.get("domain", "universal")),
        "deadline": deadline,
        "days_left": _compute_days_left(deadline, today),
        "desired_retention": get_desired_retention(profile, goal_id),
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
    deadline = (today + timedelta(days=45)).isoformat()
    two_days_ago = (today - timedelta(days=2)).isoformat()
    yesterday = (today - timedelta(days=1)).isoformat()
    three_days_ago = (today - timedelta(days=3)).isoformat()
    six_days_ago = (today - timedelta(days=6)).isoformat()

    profile: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "active_goal": DEMO_GOAL_ID,
        "default_desired_retention": 0.88,
        "goals": {
            DEMO_GOAL_ID: {
                "deadline": deadline,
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
                "target_bloom": "analyze",
                "prerequisites": ["py_types_data"],
                "sources_user": ["notes/sql_indexing.md"],
                "sources_auto": [],
                "benchmark_refs": ["bench-sql-02"],
            },
            {
                "id": "fastapi_routing",
                "title": "FastAPI Routing & Dependencies",
                "tier": 1,
                "exam_weight": "high",
                "target_bloom": "apply",
                "prerequisites": ["http_rest_basics", "py_types_data"],
                "sources_user": [],
                "sources_auto": ["docs/fastapi_deps.md"],
                "benchmark_refs": ["bench-api-03"],
            },
            {
                "id": "pydantic_validation",
                "title": "Pydantic Schemas & Validation",
                "tier": 1,
                "exam_weight": "medium",
                "target_bloom": "apply",
                "prerequisites": ["py_types_data"],
                "sources_user": [],
                "sources_auto": ["docs/pydantic_v2.md"],
                "benchmark_refs": [],
            },
            {
                "id": "pytest_fixtures",
                "title": "Pytest Fixtures & Mocking",
                "tier": 1,
                "exam_weight": "high",
                "target_bloom": "apply",
                "prerequisites": ["py_types_data", "git_workflows"],
                "sources_user": ["notes/testing_patterns.md"],
                "sources_auto": [],
                "benchmark_refs": ["bench-test-01"],
            },
            {
                "id": "async_concurrency",
                "title": "Asyncio Event Loop & Timeouts",
                "tier": 2,
                "exam_weight": "medium",
                "target_bloom": "analyze",
                "prerequisites": ["py_types_data", "http_rest_basics"],
                "sources_user": [],
                "sources_auto": ["docs/asyncio_guide.md"],
                "benchmark_refs": [],
            },
            {
                "id": "sqlalchemy_transactions",
                "title": "SQLAlchemy Sessions & Locks",
                "tier": 2,
                "exam_weight": "high",
                "target_bloom": "analyze",
                "prerequisites": ["sql_joins_indexes", "py_types_data"],
                "sources_user": [],
                "sources_auto": [],
                "benchmark_refs": ["bench-sql-05"],
            },
            {
                "id": "auth_jwt_sessions",
                "title": "Auth, OAuth2 & Session Security",
                "tier": 2,
                "exam_weight": "high",
                "target_bloom": "evaluate",
                "prerequisites": ["fastapi_routing", "http_rest_basics"],
                "sources_user": [],
                "sources_auto": [],
                "benchmark_refs": ["bench-sec-02"],
            },
            {
                "id": "prod_observability_deploy",
                "title": "Logging, Metrics & Deployment",
                "tier": 3,
                "exam_weight": "high",
                "target_bloom": "evaluate",
                "prerequisites": ["auth_jwt_sessions", "sqlalchemy_transactions", "pytest_fixtures"],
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
                "gate": _demo_gate(all_true=True),
            },
            "git_workflows": {
                "status": "mastered",
                "level": "intermediate",
                "bkt_p_mastery": 0.95,
                "attempts_in_window": 3,
                "consecutive_correct": 3,
                "wheel_spinning": False,
                "last_studied": six_days_ago,
                "next_review": (today + timedelta(days=14)).isoformat(),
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
                "front": "Why must /users/me be declared before /users/{user_id} in FastAPI?",
                "back": "FastAPI evaluates path operations in declaration order, so /{user_id} would capture 'me' first and fail integer validation.",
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
                "front": "LEFT JOIN: what changes when you put right.active = true in WHERE vs in ON?",
                "back": "In WHERE, NULL-extended rows are dropped (effectively an INNER JOIN). In ON, unmatched left rows remain with NULL columns from the right table.",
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
                "front": "In a pytest fixture, replace return with ___ when you need teardown logic to run after the test finishes.",
                "back": "yield — code before yield sets up the resource, and code after yield executes during teardown even if the test fails.",
                "flagged_for_review": False,
                "fsrs": {
                    "stability": 6.5,
                    "difficulty": 4.8,
                    "due": today.isoformat(),
                    "state": "review",
                    "reps": 4,
                    "lapses": 1,
                    "last_review": six_days_ago,
                },
            },
        ],
    }

    return {
        "profile": profile,
        "goal_id": DEMO_GOAL_ID,
        "roadmap": roadmap,
        "mastery": mastery,
        "cards_data": cards_data,
        "errors_data": errors_data,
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
