#!/usr/bin/env python3
"""CLI tracker for CogniTutor outer fringe, BKT mastery, FSRS cards, and due queue."""

from __future__ import annotations

import argparse
import copy
import json
import logging
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from tabulate import tabulate

from fire_engine import (
    apply_diagnostic_rollback,
    build_fire_preview,
    compute_confidence_calibration,
    make_confidence_check_event,
    run_card_review_transaction,
    run_undo_last_review_transaction,
)
from fsrs_exam import (
    build_daily_plan,
    recompute_node_readiness,
    resolve_ref_now_utc,
    study_today,
)
from obsidian_export import ExportObsidianResult, export_goal_to_obsidian
from tracking.bkt import BktUpdateResult, apply_bkt_attempt
from tracking.config import (
    VALID_CARD_TYPES,
    VALID_CBM_VALUES,
    VALID_ERROR_TYPES,
    VALID_GATE_FLAGS,
    VALID_LEVELS,
    VALID_STATUSES,
    configure_utf8_streams,
    format_unknown_node_error,
    parse_iso_date,
    resolve_paths,
    validate_goal_id,
)
from tracking.fsrs_adapter import CardReviewResult
from tracking.lifecycle import (
    BackupResult,
    DeleteGoalResult,
    RestoreResult,
    create_backup,
    delete_goal,
    restore_backup,
)
from tracking.mutations import (
    UNSET,
    CardAddResult,
    ErrorLogResult,
    NodeUpdateResult,
    StepRecordResult,
    append_card_record,
    append_error_record,
    apply_node_update,
    apply_step_record,
)
from tracking.queries import (
    build_goal_brief,
    build_node_context,
    collect_due_items,
    compute_outer_fringe,
    summarize_goal_status,
    validate_roadmap_data,
)
from tracking.storage import (
    UndoResult,
    append_review_log_events,
    file_lock,
    get_desired_retention,
    get_goal_deadline,
    get_goal_exam_config,
    get_goal_why,
    list_goal_ids,
    load_cards,
    load_errors,
    load_json_object,
    load_mastery,
    load_profile,
    load_roadmap,
    read_review_log_events,
    require_active_goal,
    resolve_target_goal,
    save_cards_with_merge,
    save_errors_with_merge,
    save_mastery_with_merge,
    snapshot_goal_mastery,
    switch_active_goal,
    undo_goal_mastery,
    update_goal_exam_config,
)

logger = logging.getLogger("tracker")


def _build_common_parser(*, suppress_defaults: bool) -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--root",
        type=Path,
        default=argparse.SUPPRESS if suppress_defaults else None,
        help="Optional CogniTutor workspace root (default: repository root).",
    )
    common.add_argument(
        "--goal",
        type=str,
        default=argparse.SUPPRESS if suppress_defaults else None,
        metavar="GOAL_ID",
        help="Target goal_id (defaults to active_goal).",
    )
    common.add_argument(
        "--today",
        type=str,
        default=argparse.SUPPRESS if suppress_defaults else None,
        metavar="YYYY-MM-DD",
        help="Override current date for due/review calculations.",
    )
    common.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS if suppress_defaults else False,
        help="Print structured JSON output.",
    )
    common.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=argparse.SUPPRESS if suppress_defaults else False,
        help="Enable debug logging.",
    )
    return common


def _add_reasoning_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--mental-model",
        "--claim",
        dest="mental_model",
        action="append",
        default=[],
        metavar="TEXT",
        help="Append a short mental-model takeaway (<=140 chars, max 3 FIFO; repeatable).",
    )
    parser.add_argument(
        "--misconception",
        dest="misconceptions",
        action="append",
        default=[],
        metavar="TEXT",
        help="Append an active misconception (<=140 chars, max 3 FIFO; repeatable).",
    )
    parser.add_argument(
        "--resolve-misconception",
        dest="resolve_misconceptions",
        action="append",
        default=[],
        metavar="SUBSTR|all",
        help="Remove misconceptions matching substring (case-insensitive) or 'all' (repeatable).",
    )


def _parse_bool_arg(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise argparse.ArgumentTypeError(f"Expected 'true' or 'false', got {value!r}.")


def _parse_confidence_arg(value: str) -> int:
    normalized = value.strip().lower()
    mapping = {"1": 1, "2": 2, "3": 3, "low": 1, "med": 2, "medium": 2, "high": 3}
    if normalized in mapping:
        return mapping[normalized]
    raise argparse.ArgumentTypeError(f"Expected confidence 1/2/3 or low/med/high, got {value!r}.")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    # Keep separate parser instances so subparser defaults never clobber top-level flags.
    root_common = _build_common_parser(suppress_defaults=False)
    sub_common = _build_common_parser(suppress_defaults=True)
    parser = argparse.ArgumentParser(
        description="Track CogniTutor outer fringe, BKT mastery, FSRS cards, and due reviews.",
        parents=[root_common],
    )

    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser(
        "goals",
        parents=[sub_common],
        help="List all configured goals with status counts.",
    )

    switch_parser = subparsers.add_parser(
        "switch-goal",
        parents=[sub_common],
        help="Switch active_goal in state/profile.json after validating target goal files.",
    )
    switch_parser.add_argument("goal_id", help="Target goal_id to activate.")

    subparsers.add_parser(
        "outer-fringe",
        parents=[sub_common],
        help="List nodes whose prerequisites are all mastered.",
    )

    subparsers.add_parser(
        "validate-roadmap",
        parents=[sub_common],
        help="Validate roadmap DAG for duplicate IDs, missing prerequisites, and cycles.",
    )

    bkt_parser = subparsers.add_parser(
        "update-bkt",
        parents=[sub_common],
        help="Update BKT mastery and wheel-spinning counters for a node.",
    )
    bkt_parser.add_argument("node_id", help="Node identifier in state/goals/<goal_id>/mastery.json.")
    outcome = bkt_parser.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--correct", action="store_true", help="Record a correct attempt.")
    outcome.add_argument("--wrong", action="store_true", help="Record an incorrect attempt.")

    review_parser = subparsers.add_parser(
        "review-card",
        parents=[sub_common],
        help="Review a flashcard in state/goals/<goal_id>/cards.json using the fsrs library.",
    )
    review_parser.add_argument("card_id", help="Card identifier in state/goals/<goal_id>/cards.json.")
    review_parser.add_argument(
        "--rating",
        type=int,
        choices=(1, 2, 3, 4),
        required=True,
        help="FSRS rating: 1=Again, 2=Hard, 3=Good, 4=Easy.",
    )
    review_parser.add_argument(
        "--confidence",
        "--cbm",
        dest="confidence",
        type=_parse_confidence_arg,
        default=None,
        help="Optional explicit confidence level (1/2/3 or low/med/high).",
    )
    review_parser.add_argument(
        "--failed-prereq",
        dest="failed_prereq",
        default=None,
        metavar="NODE_ID",
        help="Explicitly attributed prerequisite node_id for Flow 3 diagnostic rollback (rating 1 only).",
    )

    due_parser = subparsers.add_parser(
        "due",
        parents=[sub_common],
        help="List due hypercorrection errors, nodes, and FSRS cards.",
    )
    due_parser.add_argument(
        "--all-goals",
        action="store_true",
        help="Aggregate due items across all goals with initialized state.",
    )

    brief_parser = subparsers.add_parser(
        "brief",
        parents=[sub_common],
        help="Print ultra-compact session startup summary for the active goal.",
    )
    brief_parser.add_argument(
        "--top",
        type=int,
        default=3,
        metavar="N",
        help="Maximum number of outer-fringe nodes to show (default: 3).",
    )

    context_parser = subparsers.add_parser(
        "context",
        parents=[sub_common],
        help="Print compact single-node slice without dumping full JSON files.",
    )
    context_parser.add_argument("node_id", help="Node identifier to inspect.")

    log_error_parser = subparsers.add_parser(
        "log-error",
        parents=[sub_common],
        help="Append a validated error record to state/goals/<goal_id>/errors.json.",
    )
    log_error_parser.add_argument("node_id", help="Node identifier for the error.")
    log_error_parser.add_argument(
        "--type",
        dest="error_type",
        choices=VALID_ERROR_TYPES,
        required=True,
        help="Error taxonomy type.",
    )
    log_error_parser.add_argument("--what", required=True, help="What happened (task, answer, expected).")
    log_error_parser.add_argument("--cause", required=True, help="Root cause of the error.")
    log_error_parser.add_argument("--fix", required=True, help="Fix action or next step.")
    log_error_parser.add_argument(
        "--cbm",
        type=int,
        choices=VALID_CBM_VALUES,
        default=None,
        help="CBM confidence (1/2/3). C=3 sets hypercorrection_due = today + 7 days.",
    )

    update_node_parser = subparsers.add_parser(
        "update-node",
        parents=[sub_common],
        help="Update selected fields of a node in state/goals/<goal_id>/mastery.json.",
    )
    update_node_parser.add_argument("node_id", help="Node identifier to update.")
    update_node_parser.add_argument("--status", choices=VALID_STATUSES, default=None, help="New node status.")
    update_node_parser.add_argument("--level", choices=VALID_LEVELS, default=None, help="New node level.")
    update_node_parser.add_argument(
        "--gate-true",
        action="append",
        choices=VALID_GATE_FLAGS,
        default=[],
        help="Set a Mastery Gate flag to true (repeatable).",
    )
    update_node_parser.add_argument(
        "--gate-false",
        action="append",
        choices=VALID_GATE_FLAGS,
        default=[],
        help="Set a Mastery Gate flag to false (repeatable).",
    )
    update_node_parser.add_argument(
        "--next-review",
        default=None,
        metavar="YYYY-MM-DD|none",
        help="Set next_review date or 'none'/'null' to clear.",
    )
    update_node_parser.add_argument(
        "--last-studied",
        default=None,
        metavar="YYYY-MM-DD",
        help="Set last_studied date.",
    )
    _add_reasoning_args(update_node_parser)

    step_parser = subparsers.add_parser(
        "record-step",
        parents=[sub_common],
        help="Atomically apply BKT, node updates, and/or error logging in one command.",
    )
    step_parser.add_argument("node_id", help="Node identifier to update.")
    step_parser.add_argument(
        "--correct",
        type=_parse_bool_arg,
        default=None,
        metavar="true|false",
        help="Record a graded attempt outcome (true/false) and update BKT.",
    )
    step_parser.add_argument(
        "--cbm",
        "--confidence",
        dest="cbm",
        type=_parse_confidence_arg,
        default=None,
        help="Confidence (1/2/3 or low/med/high). C=3 with error sets hypercorrection_due = +7 days.",
    )
    step_parser.add_argument(
        "--failed-prereq",
        dest="failed_prereq",
        default=None,
        metavar="NODE_ID",
        help="Explicitly attributed prerequisite node_id for soft FIRe diagnostic rollback.",
    )
    step_parser.add_argument("--status", choices=VALID_STATUSES, default=None, help="New node status.")
    step_parser.add_argument("--level", choices=VALID_LEVELS, default=None, help="New node level.")
    step_parser.add_argument(
        "--gate-true",
        action="append",
        choices=VALID_GATE_FLAGS,
        default=[],
        help="Set a Mastery Gate flag to true (repeatable).",
    )
    step_parser.add_argument(
        "--gate-false",
        action="append",
        choices=VALID_GATE_FLAGS,
        default=[],
        help="Set a Mastery Gate flag to false (repeatable).",
    )
    step_parser.add_argument(
        "--next-review",
        default=None,
        metavar="YYYY-MM-DD|none",
        help="Set next_review date or 'none'/'null' to clear.",
    )
    step_parser.add_argument(
        "--last-studied",
        default=None,
        metavar="YYYY-MM-DD",
        help="Set last_studied date.",
    )
    _add_reasoning_args(step_parser)
    step_parser.add_argument(
        "--error-type",
        choices=VALID_ERROR_TYPES,
        default=None,
        help="Error taxonomy type (requires --what, --cause, --fix).",
    )
    step_parser.add_argument("--what", default=None, help="What happened (task, answer, expected).")
    step_parser.add_argument("--cause", default=None, help="Root cause of the error.")
    step_parser.add_argument("--fix", default=None, help="Fix action or next step.")

    add_card_parser = subparsers.add_parser(
        "add-card",
        parents=[sub_common],
        help="Append a new FSRS flashcard to state/goals/<goal_id>/cards.json.",
    )
    add_card_parser.add_argument("node_id", help="Node identifier for the card.")
    add_card_parser.add_argument("--front", required=True, help="Card question/front text.")
    add_card_parser.add_argument("--back", required=True, help="Card answer/back text.")
    add_card_parser.add_argument(
        "--type",
        dest="card_type",
        choices=VALID_CARD_TYPES,
        default="concept",
        help="Card type (default: concept).",
    )

    backup_parser = subparsers.add_parser(
        "backup",
        parents=[sub_common],
        help="Create a zip backup of state/ and goals/ (excluding .bak/.tmp/.html).",
    )
    backup_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        metavar="PATH",
        help="Optional output zip path (default: <root>/cognitutor-backup-YYYYMMDD-HHMMSS.zip).",
    )

    restore_parser = subparsers.add_parser(
        "restore",
        parents=[sub_common],
        help="Restore state/ and goals/ from a zip backup with zip-slip protection.",
    )
    restore_parser.add_argument("archive", type=Path, help="Path to the backup zip archive.")
    restore_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing data after creating an automatic pre-restore backup.",
    )

    delete_goal_parser = subparsers.add_parser(
        "delete-goal",
        parents=[sub_common],
        help="Preview or permanently delete a goal from profile.json, goals/, and state/goals/.",
    )
    delete_goal_parser.add_argument("goal_id", help="Goal identifier to delete.")
    delete_goal_parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirm deletion (without --yes, only prints what would be deleted).",
    )

    obsidian_parser = subparsers.add_parser(
        "export-obsidian",
        parents=[sub_common],
        help="Export a goal as linked Markdown notes for Obsidian with safe re-sync.",
    )
    obsidian_parser.add_argument(
        "goal_id",
        nargs="?",
        default=None,
        help="Optional goal_id to export (defaults to --goal or active_goal).",
    )
    obsidian_parser.add_argument(
        "--out",
        type=Path,
        default=None,
        metavar="PATH",
        help="Target Obsidian Vault folder (default: exports/obsidian/<goal_id>/).",
    )
    obsidian_parser.add_argument(
        "--with-graph-config",
        action="store_true",
        help="Create or overwrite .obsidian/graph.json even if it already exists.",
    )

    undo_parser = subparsers.add_parser(
        "undo",
        parents=[sub_common],
        help="Restore mastery.json from a rotating snapshot in state/goals/<goal_id>/.backups/.",
    )
    undo_parser.add_argument(
        "goal_id",
        nargs="?",
        default=None,
        help="Optional goal_id to restore (defaults to --goal or active_goal).",
    )
    undo_parser.add_argument(
        "--steps",
        type=int,
        default=1,
        metavar="N",
        help="Number of backup steps to roll back (default: 1).",
    )

    today_parser = subparsers.add_parser(
        "today",
        parents=[sub_common],
        help="Show daily FSRS-6 exam plan, Burden limits, recommended node, and session handoff.",
    )
    today_parser.add_argument(
        "goal_id",
        nargs="?",
        default=None,
        help="Optional goal_id (defaults to --goal or active_goal).",
    )
    today_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="Override queue review limit for this output.",
    )

    exam_cfg_parser = subparsers.add_parser(
        "set-exam-config",
        parents=[sub_common],
        help="Update exam_date, daily_review_limit, or desired_retention for a goal.",
    )
    exam_cfg_parser.add_argument(
        "goal_id",
        nargs="?",
        default=None,
        help="Optional goal_id (defaults to --goal or active_goal).",
    )
    exam_cfg_parser.add_argument(
        "--exam-date",
        default=None,
        metavar="YYYY-MM-DD|none",
        help="Set exam date (syncs deadline) or 'none' to clear.",
    )
    exam_cfg_parser.add_argument(
        "--daily-limit",
        type=int,
        default=None,
        metavar="N",
        help="Set daily review card limit (1..500).",
    )
    exam_cfg_parser.add_argument(
        "--retention",
        type=float,
        default=None,
        metavar="R",
        help="Set base desired_retention (0 < R <= 0.95).",
    )

    undo_review_parser = subparsers.add_parser(
        "undo-review",
        parents=[sub_common],
        help="Honestly revert the last un-reverted card review and all its FIRe effects (append-only log).",
    )
    undo_review_parser.add_argument(
        "goal_id",
        nargs="?",
        default=None,
        help="Optional goal_id (defaults to --goal or active_goal).",
    )

    fire_preview_parser = subparsers.add_parser(
        "fire-preview",
        parents=[sub_common],
        help="Preview Max-Path FIRe credit (down) and penalty (up) weights for a node.",
    )
    fire_preview_parser.add_argument("first", help="goal_id (when 2 args given) or node_id.")
    fire_preview_parser.add_argument("second", nargs="?", default=None, help="node_id when goal_id is first.")

    cal_parser = subparsers.add_parser(
        "calibration",
        parents=[sub_common],
        help="Show confidence calibration summary strictly from explicit review_log.jsonl events.",
    )
    cal_parser.add_argument(
        "goal_id",
        nargs="?",
        default=None,
        help="Optional goal_id (defaults to --goal or active_goal).",
    )
    return parser.parse_args(argv)


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def _print_outer_fringe(goal_id: str, fringe: list[dict[str, Any]], as_json: bool) -> None:
    if as_json:
        _print_json({"goal_id": goal_id, "count": len(fringe), "nodes": fringe})
        return

    print(f"Outer fringe — goal: {goal_id} ({len(fringe)} node(s))")
    if not fringe:
        print("Нет доступных узлов с полностью закрытыми (mastered) пререквизитами.")
        return

    rows = [
        [
            item["id"],
            item["tier"],
            item["exam_weight"],
            item["status"],
            item["level"],
            f"{item['bkt_p_mastery']:.4f}",
            item["title"],
        ]
        for item in fringe
    ]
    print(
        tabulate(
            rows,
            headers=["node_id", "tier", "weight", "status", "level", "bkt_p", "title"],
            tablefmt="github",
        )
    )


def _print_bkt_result(goal_id: str, result: BktUpdateResult, as_json: bool) -> None:
    if as_json:
        _print_json(
            {
                "goal_id": goal_id,
                "node_id": result.node_id,
                "result": "correct" if result.is_correct else "wrong",
                "previous_bkt_p_mastery": result.previous_p,
                "bkt_p_mastery": result.new_p,
                "attempts_in_window": result.attempts_in_window,
                "consecutive_correct": result.consecutive_correct,
                "wheel_spinning": result.wheel_spinning,
                "window_closed": result.window_closed,
                "last_studied": result.last_studied,
            }
        )
        return

    outcome_label = "correct" if result.is_correct else "wrong"
    print(f"BKT updated — {goal_id} / {result.node_id} ({outcome_label})")
    print(f"  bkt_p_mastery:       {result.previous_p:.4f} -> {result.new_p:.4f}")
    print(f"  attempts_in_window:  {result.attempts_in_window}")
    print(f"  consecutive_correct: {result.consecutive_correct}")
    print(f"  wheel_spinning:      {result.wheel_spinning}")
    print(f"  last_studied:        {result.last_studied}")
    if result.window_closed:
        print("  note: достигнута серия из 3 верных подряд — окно закрыто.")
    elif result.wheel_spinning:
        print("  warning: сработало стоп-правило wheel_spinning (>= 10 попыток без серии из 3).")


def _print_card_review(
    goal_id: str,
    result: CardReviewResult,
    as_json: bool,
    *,
    fire_summary: dict[str, Any] | None = None,
) -> None:
    if as_json:
        payload: dict[str, Any] = {
            "goal_id": goal_id,
            "card_id": result.card_id,
            "node_id": result.node_id,
            "rating": result.rating,
            "rating_name": result.rating_name,
            "previous_state": result.previous_state,
            "state": result.new_state,
            "stability": result.stability,
            "difficulty": result.difficulty,
            "previous_due": result.previous_due,
            "due": result.new_due,
            "interval_days": result.interval_days,
            "reps": result.reps,
            "lapses": result.lapses,
            "desired_retention": result.desired_retention,
        }
        if fire_summary is not None:
            payload["event_id"] = fire_summary.get("event_id")
            payload["fire_summary"] = fire_summary
        _print_json(payload)
        return

    print(
        f"Card reviewed — {goal_id} / {result.card_id} ({result.node_id}) "
        f"— rating {result.rating} ({result.rating_name})"
    )
    print(f"  state:             {result.previous_state} -> {result.new_state}")
    print(f"  stability:         {result.stability:.4f}")
    print(f"  difficulty:        {result.difficulty:.4f}")
    print(f"  due:               {result.previous_due} -> {result.new_due} (+{result.interval_days} d)")
    print(f"  reps / lapses:     {result.reps} / {result.lapses}")
    print(f"  desired_retention: {result.desired_retention:.2f}")
    if fire_summary and int(fire_summary.get("total_affected_cards", 0)) > 0:
        print(
            f"  FIRe:              down_credit={fire_summary['down_credit_nodes']}n/{fire_summary['down_credit_cards']}c "
            f"up_penalty={fire_summary['up_penalty_nodes']}n/{fire_summary['up_penalty_cards']}c "
            f"down_diag={fire_summary['down_diagnostic_nodes']}n/{fire_summary['down_diagnostic_cards']}c"
        )


def _print_due_items(report: dict[str, Any], as_json: bool) -> None:
    if as_json:
        _print_json(report)
        return

    errors = report["errors"]
    nodes = report["nodes"]
    cards = report["cards"]
    total = len(errors) + len(nodes) + len(cards)
    print(
        f"Due queue — date: {report['date']}, goal: {report['goal_id']} "
        f"(total: {total} — errors: {len(errors)}, nodes: {len(nodes)}, cards: {len(cards)})"
    )

    print("\n[Hypercorrection errors]")
    if not errors:
        print("  Нет ошибок гиперкоррекции на сегодня.")
    else:
        error_rows = [
            [item["id"], item["node_id"], item["type"], item["cbm_confidence"], item["hypercorrection_due"]]
            for item in errors
        ]
        print(tabulate(error_rows, headers=["id", "node_id", "type", "C", "due"], tablefmt="github"))

    print("\n[Nodes]")
    if not nodes:
        print("  Нет узлов к повторению на сегодня.")
    else:
        node_rows = [
            [
                item["id"],
                item["status"],
                item["last_studied"] or "-",
                item["next_review"] or "-",
                "; ".join(item["reasons"]),
            ]
            for item in nodes
        ]
        print(
            tabulate(
                node_rows,
                headers=["node_id", "status", "last_studied", "next_review", "reason"],
                tablefmt="github",
            )
        )

    print("\n[FSRS cards]")
    if not cards:
        print("  Нет карточек к повторению на сегодня.")
    else:
        card_rows = [
            [item["id"], item["node_id"], item["type"], item["state"], item["due"] or "-", item["front"]]
            for item in cards
        ]
        print(
            tabulate(
                card_rows,
                headers=["card_id", "node_id", "type", "state", "due", "front"],
                tablefmt="github",
            )
        )


def _print_goals(active_goal: str | None, items: list[dict[str, Any]], as_json: bool) -> None:
    if as_json:
        _print_json({"active_goal": active_goal, "count": len(items), "goals": items})
        return

    print(f"Goals — active: {active_goal or '-'} ({len(items)} total)")
    if not items:
        print("Целей пока нет. Используйте skill goal-init.")
        return

    rows = []
    for item in items:
        counts = item.get("counts")
        counts_str = (
            f"{counts['mastered']}/{counts['available']}/{counts['locked']}/{counts['total']}"
            if isinstance(counts, dict)
            else "missing"
        )
        rows.append(
            [
                "*" if item["active"] else "",
                item["goal_id"],
                item["domain"] or "-",
                item["deadline"] or "-",
                f"{item['desired_retention']:.2f}",
                item["state"],
                counts_str,
            ]
        )
    print(
        tabulate(
            rows,
            headers=["active", "goal_id", "domain", "deadline", "retention", "state", "M/A/L/total"],
            tablefmt="github",
        )
    )


def _print_due_all_goals(payload: dict[str, Any], as_json: bool) -> None:
    if as_json:
        _print_json(payload)
        return

    totals = payload["totals"]
    print(
        f"Due queue (all goals) — date: {payload['date']} "
        f"(total: {totals['total']} — errors: {totals['errors']}, "
        f"nodes: {totals['nodes']}, cards: {totals['cards']})"
    )
    if not payload["goals"]:
        print("Нет целей с инициализированным состоянием.")
        return

    for idx, report in enumerate(payload["goals"]):
        if idx > 0:
            print()
        print("=" * 60)
        _print_due_items(report, as_json=False)


def _print_brief(brief: dict[str, Any], as_json: bool) -> None:
    if as_json:
        _print_json(brief)
        return

    counts = brief["counts"]
    due = brief["due"]
    print(f"Goal: {brief['goal_id']} | domain: {brief['domain']} | date: {brief['date']}")
    if brief["title"]:
        print(f"Title: {brief['title']}")
    print(
        f"Deadline: {brief['deadline'] or '-'} | retention: {brief['desired_retention']:.2f} "
        f"| why: {brief['why'] or '-'}"
    )
    print(
        f"Nodes ({counts['total']}): mastered={counts['mastered']} provisional={counts['provisional']} "
        f"in_progress={counts['in_progress']} needs_review={counts['needs_review']} "
        f"available={counts['available']} locked={counts['locked']}"
    )
    print(
        f"Due: {due['total']} (errors={due['errors']}, nodes={due['nodes']}, cards={due['cards']})"
    )
    top_nodes = brief["outer_fringe_top"]
    total_fringe = brief["outer_fringe_total"]
    if not top_nodes:
        print(f"Outer fringe ({total_fringe}): none")
        return
    print(f"Outer fringe top {len(top_nodes)}/{total_fringe}:")
    for idx, node in enumerate(top_nodes, start=1):
        print(
            f"  {idx}. {node['id']} [t{node['tier']}/{node['exam_weight']}/{node['status']}/"
            f"{node['level']}/p={node['bkt_p_mastery']:.2f}] {node['title']}"
        )


def _print_node_context(ctx: dict[str, Any], as_json: bool) -> None:
    if as_json:
        _print_json(ctx)
        return

    print(f"Node: {ctx['id']} ({ctx['goal_id']}) | domain: {ctx['domain']}")
    print(f"Title: {ctx['title']}")
    print(f"Meta: tier={ctx['tier']} weight={ctx['exam_weight']} bloom={ctx['target_bloom']}")
    if ctx.get("why"):
        print(f"Why: {ctx['why']}")
    if ctx.get("notes"):
        print(f"Notes: {ctx['notes']}")
    if ctx.get("mental_model"):
        print("Mental model:")
        for item in ctx["mental_model"]:
            print(f"  - {item}")
    if ctx.get("misconceptions"):
        print("Misconceptions:")
        for item in ctx["misconceptions"]:
            print(f"  - {item}")
    if ctx.get("source_ref"):
        ref_parts = []
        for ref in ctx["source_ref"]:
            loc = f"{ref['file']}#{ref['page']}" if ref.get("page") is not None else ref["file"]
            ref_parts.append(f"{ref['label']} ({loc})" if ref.get("label") else loc)
        print(f"Source refs: {', '.join(ref_parts)}")
    if ctx.get("red_flag"):
        print(f"Red flag: {', '.join(ctx.get('red_flag_reasons', []))}")
    exam_sum = ctx.get("exam_summary")
    if isinstance(exam_sum, dict) and exam_sum.get("exam_date"):
        print(
            f"Exam: {exam_sum['exam_date']} ({exam_sum['days_left']}d) "
            f"· mode={exam_sum['mode']} · F-flagged={exam_sum['flagged_cards_total']}"
        )
    rd = ctx.get("readiness")
    if isinstance(rd, dict) and rd.get("has_cards"):
        rem_tag = " [REMEDIAL]" if rd.get("remedial") else ""
        print(
            f"Readiness: R_own={round(rd['r_own'] * 100)}% "
            f"Q20={round(rd['q20'] * 100)}% R_eff={round(rd['r_eff'] * 100)}%{rem_tag}"
        )
    print(
        f"State: status={ctx['status']} level={ctx['level']} p={ctx['bkt_p_mastery']:.4f} "
        f"win={ctx['attempts_in_window']} streak={ctx['consecutive_correct']} "
        f"spin={str(ctx['wheel_spinning']).lower()}"
    )
    print(f"Dates: last_studied={ctx['last_studied'] or '-'} next_review={ctx['next_review'] or '-'}")
    gate_flags = " ".join(f"{flag}={'1' if val else '0'}" for flag, val in ctx["gate"].items())
    print(f"Gate: {gate_flags}")
    prereqs = (
        ", ".join(f"{item['id']}({item['status']})" for item in ctx["prerequisites"])
        if ctx["prerequisites"]
        else "-"
    )
    print(f"Prereqs: {prereqs}")
    prereq_notes = [
        item for item in ctx["prerequisites"] if item.get("mental_model") or item.get("misconceptions")
    ]
    if prereq_notes:
        print("Prereq context:")
        for item in prereq_notes:
            if item.get("mental_model"):
                print(f"  - {item['id']} mental_model: {'; '.join(item['mental_model'])}")
            if item.get("misconceptions"):
                print(f"  - {item['id']} misconceptions: {'; '.join(item['misconceptions'])}")
    print(f"Sources user: {', '.join(ctx['sources_user']) if ctx['sources_user'] else '-'}")
    print(f"Sources auto: {', '.join(ctx['sources_auto']) if ctx['sources_auto'] else '-'}")
    print(f"Benchmarks: {', '.join(ctx['benchmark_refs']) if ctx['benchmark_refs'] else '-'}")
    constraints = ctx["format_constraints"]
    if constraints:
        print(f"Format constraints ({len(constraints)}):")
        for item in constraints:
            print(f"  - {item}")
    else:
        print("Format constraints: -")
    errors = ctx["unresolved_errors"]
    print(f"Open errors ({len(errors)}/{ctx['unresolved_errors_total']}):")
    if not errors:
        print("  - none")
    else:
        for err in errors:
            cbm_str = f"C={err['cbm_confidence']}" if err["cbm_confidence"] is not None else "C=-"
            hc_str = f" hc={err['hypercorrection_due']}" if err["hypercorrection_due"] else ""
            print(
                f"  - {err['id']} [{err['date']} {err['type']} {cbm_str}{hc_str}] "
                f"what: {err['what_happened']} | cause: {err['root_cause']} | fix: {err['fix_action']}"
            )


def _print_error_logged(goal_id: str, result: ErrorLogResult, as_json: bool) -> None:
    record = result.record
    if as_json:
        _print_json({"goal_id": goal_id, "error": record, "total_errors": result.total_errors})
        return
    hc = record["hypercorrection_due"] or "-"
    cbm = record["cbm_confidence"] if record["cbm_confidence"] is not None else "-"
    print(
        f"Error logged: {record['id']} | goal={goal_id} node={record['node_id']} "
        f"type={record['type']} C={cbm} hypercorrection_due={hc}"
    )


def _print_node_updated(goal_id: str, result: NodeUpdateResult, as_json: bool) -> None:
    if as_json:
        _print_json(
            {
                "goal_id": goal_id,
                "node_id": result.node_id,
                "changes": {field: {"old": old, "new": new} for field, (old, new) in result.changes.items()},
            }
        )
        return
    parts = [f"{field}: {old} -> {new}" for field, (old, new) in result.changes.items()]
    print(f"Node updated: {goal_id} / {result.node_id}")
    if not parts:
        print("  (no changes)")
        return
    for part in parts:
        print(f"  {part}")


def _print_step_recorded(
    goal_id: str,
    result: StepRecordResult,
    as_json: bool,
    *,
    confidence_event_id: str | None = None,
    fire_summary: dict[str, Any] | None = None,
) -> None:
    if as_json:
        payload: dict[str, Any] = {
            "goal_id": goal_id,
            "node_id": result.node_id,
            "cbm_confidence": result.cbm_confidence,
        }
        if result.bkt_result is not None:
            bkt = result.bkt_result
            payload["bkt"] = {
                "result": "correct" if bkt.is_correct else "wrong",
                "previous_bkt_p_mastery": bkt.previous_p,
                "bkt_p_mastery": bkt.new_p,
                "attempts_in_window": bkt.attempts_in_window,
                "consecutive_correct": bkt.consecutive_correct,
                "wheel_spinning": bkt.wheel_spinning,
                "window_closed": bkt.window_closed,
                "last_studied": bkt.last_studied,
            }
        if result.node_result is not None:
            payload["node_changes"] = {
                field: {"old": old, "new": new} for field, (old, new) in result.node_result.changes.items()
            }
        if result.error_result is not None:
            payload["error"] = result.error_result.record
        if confidence_event_id is not None:
            payload["confidence_event_id"] = confidence_event_id
        if fire_summary is not None:
            payload["fire_summary"] = fire_summary
        _print_json(payload)
        return

    cbm_suffix = f" | C={result.cbm_confidence}" if result.cbm_confidence is not None else ""
    print(f"Step recorded: {goal_id} / {result.node_id}{cbm_suffix}")
    if result.bkt_result is not None:
        bkt = result.bkt_result
        outcome = "correct" if bkt.is_correct else "wrong"
        print(
            f"  BKT: {bkt.previous_p:.4f} -> {bkt.new_p:.4f} "
            f"({outcome}, win={bkt.attempts_in_window}, streak={bkt.consecutive_correct}, "
            f"spin={str(bkt.wheel_spinning).lower()})"
        )
    if result.node_result is not None and result.node_result.changes:
        summary = ", ".join(
            f"{field}={old}->{new}" for field, (old, new) in result.node_result.changes.items()
        )
        print(f"  Node: {summary}")
    if result.error_result is not None:
        err = result.error_result.record
        cbm = err["cbm_confidence"] if err["cbm_confidence"] is not None else "-"
        hc = err["hypercorrection_due"] or "-"
        print(f"  Error: {err['id']} [{err['type']}, C={cbm}, hc={hc}]")
    if fire_summary and int(fire_summary.get("down_diagnostic_cards", 0)) > 0:
        print(
            f"  FIRe diagnostic rollback: {fire_summary['down_diagnostic_nodes']} node(s), "
            f"{fire_summary['down_diagnostic_cards']} card(s)"
        )


def _print_card_added(goal_id: str, result: CardAddResult, as_json: bool) -> None:
    record = result.record
    if as_json:
        _print_json({"goal_id": goal_id, "card": record, "total_cards": result.total_cards})
        return
    print(
        f"Card added: {record['id']} | goal={goal_id} node={record['node_id']} "
        f"type={record['type']} due={record['fsrs']['due']}"
    )


def _print_backup_result(result: BackupResult, as_json: bool) -> None:
    if as_json:
        _print_json(
            {
                "archive": str(result.archive_path),
                "files_count": result.files_count,
                "total_bytes": result.total_bytes,
                "files": result.included_files,
            }
        )
        return
    print(f"Backup created: {result.archive_path}")
    print(f"  Files: {result.files_count} ({result.total_bytes} bytes)")


def _print_restore_result(result: RestoreResult, as_json: bool) -> None:
    if as_json:
        _print_json(
            {
                "archive": str(result.archive_path),
                "files_count": result.files_count,
                "pre_restore_backup": (
                    str(result.pre_restore_backup) if result.pre_restore_backup is not None else None
                ),
                "files": result.restored_files,
            }
        )
        return
    print(f"Backup restored: {result.archive_path}")
    print(f"  Files restored: {result.files_count}")
    if result.pre_restore_backup is not None:
        print(f"  Pre-restore backup: {result.pre_restore_backup}")


def _print_delete_goal_result(result: DeleteGoalResult, as_json: bool) -> None:
    if as_json:
        _print_json(
            {
                "goal_id": result.goal_id,
                "dry_run": result.dry_run,
                "deleted": result.deleted,
                "removed_from_profile": result.removed_from_profile,
                "was_active": result.was_active,
                "previous_active_goal": result.previous_active_goal,
                "next_active_goal": result.next_active_goal,
                "paths": result.removed_paths,
            }
        )
        return
    if result.dry_run:
        print(f"Dry run — goal '{result.goal_id}' would be deleted (re-run with --yes to confirm):")
    else:
        print(f"Goal deleted: {result.goal_id}")
    if result.removed_paths:
        print(f"  Paths: {', '.join(result.removed_paths)}")
    if result.removed_from_profile:
        print("  Profile entry: state/profile.json")
    if result.was_active:
        print(
            f"  active_goal: {result.previous_active_goal or '-'} -> "
            f"{result.next_active_goal or 'null'}"
        )


def _handle_goals(paths: Any, as_json: bool) -> None:
    profile = load_profile(paths)
    active_raw = profile.get("active_goal")
    active_goal = active_raw.strip() if isinstance(active_raw, str) and active_raw.strip() else None
    items: list[dict[str, Any]] = []

    for gid in list_goal_ids(paths, profile):
        domain: str | None = None
        counts: dict[str, int] | None = None
        issues: list[str] = []

        if paths.roadmap_path(gid).is_file():
            try:
                roadmap = load_roadmap(paths, gid)
                raw_domain = roadmap.get("domain")
                domain = str(raw_domain) if raw_domain is not None else None
            except ValueError:
                issues.append("invalid roadmap")
        else:
            issues.append("missing roadmap")

        if paths.mastery_path(gid).is_file():
            try:
                mastery = load_mastery(paths, gid)
                counts = summarize_goal_status(mastery)
            except ValueError:
                issues.append("invalid mastery")
        else:
            issues.append("missing mastery")

        items.append(
            {
                "goal_id": gid,
                "active": gid == active_goal,
                "domain": domain,
                "deadline": get_goal_deadline(profile, gid),
                "desired_retention": get_desired_retention(profile, gid),
                "why": get_goal_why(profile, gid),
                "state": "ok" if not issues else "missing: " + ", ".join(issues),
                "counts": counts,
            }
        )

    _print_goals(active_goal, items, as_json)


def _handle_switch_goal(paths: Any, goal_id: str, as_json: bool) -> None:
    profile = load_profile(paths)
    previous_goal = profile.get("active_goal")
    updated = switch_active_goal(paths, profile, goal_id)
    new_goal = updated["active_goal"]
    if as_json:
        _print_json({"previous_goal": previous_goal, "active_goal": new_goal})
        return
    print(f"Active goal switched: {previous_goal or '-'} -> {new_goal}")


def _print_roadmap_validation(goal_id: str, report: dict[str, Any], as_json: bool) -> None:
    if as_json:
        payload = {"target_goal": goal_id, **report}
        _print_json(payload)
        return

    if report["valid"]:
        print(f"Roadmap valid — goal: {goal_id} ({report['node_count']} node(s), no duplicates/missing prereqs/cycles)")
        return

    print(f"Roadmap invalid — goal: {goal_id} ({report['node_count']} node(s))")
    for message in report["errors"]:
        print(f"  error: {message}")
    if report["duplicate_ids"]:
        print(f"  duplicate_ids: {', '.join(report['duplicate_ids'])}")
    for item in report["missing_prerequisites"]:
        hint = f" (did you mean: {', '.join(item['suggestions'])}?)" if item["suggestions"] else ""
        print(f"  missing_prereq: {item['node_id']} -> {item['prereq_id']}{hint}")
    for cycle in report["cycles"]:
        print(f"  cycle: {' -> '.join(cycle)}")


def _handle_validate_roadmap(paths: Any, explicit_goal: str | None, as_json: bool) -> int:
    goal_id = (
        validate_goal_id(explicit_goal)
        if explicit_goal is not None
        else require_active_goal(load_profile(paths))
    )
    roadmap = load_json_object(paths.roadmap_path(goal_id), "roadmap")
    report = validate_roadmap_data(roadmap, expected_goal_id=goal_id)
    _print_roadmap_validation(goal_id, report, as_json)
    return 0 if report["valid"] else 1


def _handle_outer_fringe(paths: Any, explicit_goal: str | None, as_json: bool) -> None:
    profile = load_profile(paths)
    goal_id = resolve_target_goal(profile, explicit_goal)
    roadmap = load_roadmap(paths, goal_id)
    mastery = load_mastery(paths, goal_id)
    fringe = compute_outer_fringe(roadmap, mastery)
    _print_outer_fringe(goal_id, fringe, as_json)


def _handle_update_bkt(
    paths: Any,
    explicit_goal: str | None,
    node_id: str,
    is_correct: bool,
    today: date,
    as_json: bool,
) -> None:
    profile = load_profile(paths)
    goal_id = resolve_target_goal(profile, explicit_goal)
    mastery = load_mastery(paths, goal_id)
    base_mastery = copy.deepcopy(mastery)
    node_state = mastery["nodes"].get(node_id)
    if not isinstance(node_state, dict):
        raise ValueError(
            format_unknown_node_error(
                node_id,
                mastery["nodes"].keys(),
                f"state/goals/{goal_id}/mastery.json",
            )
        )

    result = apply_bkt_attempt(node_state, node_id=node_id, is_correct=is_correct, today=today)
    save_mastery_with_merge(
        paths.mastery_path(goal_id),
        base_mastery,
        mastery,
        before_write=lambda: snapshot_goal_mastery(paths, goal_id),
    )
    _print_bkt_result(goal_id, result, as_json)


def _handle_review_card(
    paths: Any,
    explicit_goal: str | None,
    card_id: str,
    rating: int,
    today: date,
    as_json: bool,
    *,
    confidence: int | None = None,
    failed_prereq_id: str | None = None,
) -> None:
    profile = load_profile(paths)
    goal_id = resolve_target_goal(profile, explicit_goal)
    tx = run_card_review_transaction(
        paths,
        goal_id,
        card_id,
        rating,
        today=today,
        confidence=confidence,
        failed_prereq_id=failed_prereq_id,
        snapshot_mastery=True,
    )
    _print_card_review(goal_id, tx.review_result, as_json, fire_summary=tx.fire_summary)


def _build_goal_due_report(paths: Any, goal_id: str, today: date, now_utc: datetime | None) -> dict[str, Any]:
    roadmap = load_roadmap(paths, goal_id) if paths.roadmap_path(goal_id).is_file() else None
    mastery = load_mastery(paths, goal_id)
    cards_data = load_cards(paths, goal_id)
    errors_data = load_errors(paths, goal_id)
    return collect_due_items(
        mastery=mastery,
        cards_data=cards_data,
        errors_data=errors_data,
        today=today,
        roadmap=roadmap,
        now_utc=now_utc,
    )


def _handle_due(
    paths: Any,
    explicit_goal: str | None,
    all_goals: bool,
    today: date,
    as_json: bool,
) -> None:
    if explicit_goal is not None and all_goals:
        raise ValueError("Cannot combine --goal with --all-goals.")

    profile = load_profile(paths)
    now_utc = datetime.now(timezone.utc) if today == date.today() else None

    if all_goals:
        reports = [
            _build_goal_due_report(paths, gid, today, now_utc)
            for gid in list_goal_ids(paths, profile)
            if paths.mastery_path(gid).is_file()
        ]
        totals = {
            "errors": sum(len(item["errors"]) for item in reports),
            "nodes": sum(len(item["nodes"]) for item in reports),
            "cards": sum(len(item["cards"]) for item in reports),
        }
        totals["total"] = totals["errors"] + totals["nodes"] + totals["cards"]
        _print_due_all_goals(
            {
                "date": today.isoformat(),
                "all_goals": True,
                "goals": reports,
                "totals": totals,
            },
            as_json,
        )
        return

    goal_id = resolve_target_goal(profile, explicit_goal)
    report = _build_goal_due_report(paths, goal_id, today, now_utc)
    _print_due_items(report, as_json)


def _handle_brief(
    paths: Any,
    explicit_goal: str | None,
    today: date,
    top_n: int,
    as_json: bool,
) -> None:
    if not paths.profile_path.is_file():
        message = "NO_PROFILE: run scripts/setup.py or goal-init"
        if as_json:
            _print_json({"status": "no_profile", "message": message})
            return
        print(message)
        return
    profile = load_profile(paths)
    active_raw = profile.get("active_goal")
    has_active = isinstance(active_raw, str) and bool(active_raw.strip())
    if explicit_goal is None and not has_active:
        if as_json:
            _print_json({"active_goal": None, "status": "no_active_goal"})
            return
        print("Active goal: none (run goal-init)")
        return

    goal_id = resolve_target_goal(profile, explicit_goal)
    roadmap = load_roadmap(paths, goal_id)
    mastery = load_mastery(paths, goal_id)
    cards_data = load_cards(paths, goal_id)
    errors_data = load_errors(paths, goal_id)
    now_utc = datetime.now(timezone.utc) if today == date.today() else None
    brief = build_goal_brief(
        roadmap=roadmap,
        mastery=mastery,
        cards_data=cards_data,
        errors_data=errors_data,
        deadline=get_goal_deadline(profile, goal_id),
        desired_retention=get_desired_retention(profile, goal_id),
        why=get_goal_why(profile, goal_id),
        today=today,
        now_utc=now_utc,
        top_n=top_n,
    )
    _print_brief(brief, as_json)


def _handle_context(
    paths: Any,
    explicit_goal: str | None,
    node_id: str,
    today: date,
    as_json: bool,
) -> None:
    profile = load_profile(paths)
    goal_id = resolve_target_goal(profile, explicit_goal)
    roadmap = load_roadmap(paths, goal_id)
    mastery = load_mastery(paths, goal_id)
    errors_data = load_errors(paths, goal_id)
    cards_data = load_cards(paths, goal_id) if paths.cards_path(goal_id).is_file() else None
    exam_cfg = get_goal_exam_config(profile, goal_id)
    ctx = build_node_context(
        roadmap=roadmap,
        mastery=mastery,
        errors_data=errors_data,
        node_id=node_id,
        cards_data=cards_data,
        today=today,
        goal_exam_config=exam_cfg,
    )
    _print_node_context(ctx, as_json)


def _handle_log_error(
    paths: Any,
    explicit_goal: str | None,
    *,
    node_id: str,
    error_type: str,
    what_happened: str,
    root_cause: str,
    fix_action: str,
    cbm_confidence: int | None,
    today: date,
    as_json: bool,
) -> None:
    profile = load_profile(paths)
    goal_id = resolve_target_goal(profile, explicit_goal)
    mastery = load_mastery(paths, goal_id)
    errors_data = load_errors(paths, goal_id)
    base_errors = copy.deepcopy(errors_data)
    result = append_error_record(
        errors_data,
        mastery,
        node_id=node_id,
        error_type=error_type,
        what_happened=what_happened,
        root_cause=root_cause,
        fix_action=fix_action,
        today=today,
        cbm_confidence=cbm_confidence,
    )
    snapshot_goal_mastery(paths, goal_id)
    save_errors_with_merge(paths.errors_path(goal_id), base_errors, errors_data)
    _print_error_logged(goal_id, result, as_json)


def _handle_update_node(
    paths: Any,
    explicit_goal: str | None,
    *,
    node_id: str,
    status: str | None,
    level: str | None,
    gate_true: list[str],
    gate_false: list[str],
    next_review_raw: str | None,
    last_studied: str | None,
    mental_model_add: list[str],
    misconceptions_add: list[str],
    resolve_misconceptions: list[str],
    today: date,
    as_json: bool,
) -> None:
    profile = load_profile(paths)
    goal_id = resolve_target_goal(profile, explicit_goal)
    mastery = load_mastery(paths, goal_id)
    base_mastery = copy.deepcopy(mastery)
    if next_review_raw is None:
        next_review: Any = UNSET
    elif next_review_raw.strip().lower() in ("none", "null"):
        next_review = None
    else:
        next_review = next_review_raw

    result = apply_node_update(
        mastery,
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
    if result.changes:
        save_mastery_with_merge(
            paths.mastery_path(goal_id),
            base_mastery,
            mastery,
            before_write=lambda: snapshot_goal_mastery(paths, goal_id),
        )
    _print_node_updated(goal_id, result, as_json)


def _parse_optional_next_review(next_review_raw: str | None) -> Any:
    if next_review_raw is None:
        return UNSET
    if next_review_raw.strip().lower() in ("none", "null"):
        return None
    return next_review_raw


def _handle_record_step(
    paths: Any,
    explicit_goal: str | None,
    *,
    node_id: str,
    is_correct: bool | None,
    cbm_confidence: int | None,
    status: str | None,
    level: str | None,
    gate_true: list[str],
    gate_false: list[str],
    next_review_raw: str | None,
    last_studied: str | None,
    mental_model_add: list[str],
    misconceptions_add: list[str],
    resolve_misconceptions: list[str],
    error_type: str | None,
    what_happened: str | None,
    root_cause: str | None,
    fix_action: str | None,
    failed_prereq_id: str | None = None,
    today: date,
    as_json: bool,
) -> None:
    profile = load_profile(paths)
    goal_id = resolve_target_goal(profile, explicit_goal)
    mastery_path = paths.mastery_path(goal_id)
    log_path = paths.review_log_path(goal_id)
    clean_failed_prereq = failed_prereq_id.strip() if isinstance(failed_prereq_id, str) and failed_prereq_id.strip() else None

    if clean_failed_prereq is not None and is_correct is True:
        raise ValueError("Cannot combine --correct true with --failed-prereq.")

    mastery = load_mastery(paths, goal_id)
    base_mastery = copy.deepcopy(mastery)
    needs_errors = any(field is not None for field in (error_type, what_happened, root_cause, fix_action))
    errors_data = load_errors(paths, goal_id) if needs_errors else None
    base_errors = copy.deepcopy(errors_data) if errors_data is not None else None

    if clean_failed_prereq is not None:
        if clean_failed_prereq == node_id:
            raise ValueError("--failed-prereq must differ from the target node_id.")
        if clean_failed_prereq not in mastery.get("nodes", {}):
            raise ValueError(
                format_unknown_node_error(
                    clean_failed_prereq,
                    mastery.get("nodes", {}).keys(),
                    f"state/goals/{goal_id}/mastery.json",
                )
            )

    result = apply_step_record(
        mastery,
        errors_data,
        node_id=node_id,
        today=today,
        is_correct=is_correct,
        cbm_confidence=cbm_confidence,
        status=status,
        level=level,
        gate_true=gate_true,
        gate_false=gate_false,
        next_review=_parse_optional_next_review(next_review_raw),
        last_studied=last_studied,
        mental_model_add=mental_model_add,
        misconceptions_add=misconceptions_add,
        resolve_misconceptions=resolve_misconceptions,
        error_type=error_type,
        what_happened=what_happened,
        root_cause=root_cause,
        fix_action=fix_action,
    )
    mastery_changed = result.bkt_result is not None or (
        result.node_result is not None and bool(result.node_result.changes)
    )
    error_changed = result.error_result is not None and errors_data is not None and base_errors is not None

    log_events: list[dict[str, Any]] = []
    confidence_event_id: str | None = None
    fire_summary: dict[str, Any] | None = None
    ref_now = resolve_ref_now_utc(today)

    if cbm_confidence is not None and is_correct is not None:
        conf_ev = make_confidence_check_event(
            node_id,
            cbm_confidence,
            is_correct,
            today=today,
            now_utc=ref_now,
            failed_prereq_id=clean_failed_prereq,
        )
        confidence_event_id = conf_ev["event_id"]
        log_events.append(conf_ev)

    with file_lock(mastery_path):
        diag_events: list[dict[str, Any]] = []
        if clean_failed_prereq is not None and paths.cards_path(goal_id).is_file() and paths.roadmap_path(goal_id).is_file():
            roadmap = load_roadmap(paths, goal_id)
            cards_data = load_cards(paths, goal_id)
            base_cards = copy.deepcopy(cards_data)
            parent_id = confidence_event_id or f"step-{today.isoformat()}-{node_id}"
            diag_events = apply_diagnostic_rollback(
                roadmap=roadmap,
                mastery=mastery,
                cards_data=cards_data,
                trigger_node_id=node_id,
                targets=[(clean_failed_prereq, 1.0)],
                parent_event_id=parent_id,
                today=today,
                ref_now_utc=ref_now,
            )
            if diag_events:
                save_cards_with_merge(paths.cards_path(goal_id), base_cards, cards_data)
                log_events.extend(diag_events)
                readiness = recompute_node_readiness(
                    roadmap,
                    mastery,
                    cards_data,
                    today=today,
                    now_utc=ref_now,
                    apply_to_mastery=True,
                )
                if any(item.get("changed") for item in readiness.values()):
                    mastery_changed = True
                fire_summary = {
                    "down_diagnostic_nodes": 1,
                    "down_diagnostic_cards": len(diag_events),
                }

        if mastery_changed:
            save_mastery_with_merge(
                mastery_path,
                base_mastery,
                mastery,
                before_write=lambda: snapshot_goal_mastery(paths, goal_id),
                use_lock=False,
            )
        elif error_changed:
            snapshot_goal_mastery(paths, goal_id)
        if error_changed and errors_data is not None and base_errors is not None:
            save_errors_with_merge(paths.errors_path(goal_id), base_errors, errors_data)
        if log_events:
            append_review_log_events(log_path, log_events, lock_target=None)

    _print_step_recorded(
        goal_id,
        result,
        as_json,
        confidence_event_id=confidence_event_id,
        fire_summary=fire_summary,
    )


def _handle_add_card(
    paths: Any,
    explicit_goal: str | None,
    *,
    node_id: str,
    front: str,
    back: str,
    card_type: str,
    today: date,
    as_json: bool,
) -> None:
    profile = load_profile(paths)
    goal_id = resolve_target_goal(profile, explicit_goal)
    mastery = load_mastery(paths, goal_id)
    cards_data = load_cards(paths, goal_id)
    base_cards = copy.deepcopy(cards_data)
    result = append_card_record(
        cards_data,
        mastery,
        node_id=node_id,
        front=front,
        back=back,
        today=today,
        card_type=card_type,
    )
    snapshot_goal_mastery(paths, goal_id)
    save_cards_with_merge(paths.cards_path(goal_id), base_cards, cards_data)
    _print_card_added(goal_id, result, as_json)


def _print_obsidian_export(result: ExportObsidianResult, as_json: bool) -> None:
    if as_json:
        _print_json(
            {
                "goal_id": result.goal_id,
                "output_dir": str(result.output_dir),
                "moc_path": str(result.moc_path),
                "exported_nodes": result.exported_nodes,
                "written_files": result.written_files,
                "removed_stale": result.removed_stale,
                "graph_config_path": str(result.graph_config_path),
                "graph_config_written": result.graph_config_written,
            }
        )
        return

    print(f"Obsidian export complete — goal: {result.goal_id}")
    print(f"  output_dir:           {result.output_dir}")
    print(f"  moc_path:             {result.moc_path}")
    print(f"  exported_nodes:       {result.exported_nodes}")
    print(f"  written_files:        {result.written_files}")
    print(f"  removed_stale:        {result.removed_stale}")
    print(
        f"  graph_config_written: {result.graph_config_written} ({result.graph_config_path})"
    )


def _print_undo_result(result: UndoResult, as_json: bool) -> None:
    if as_json:
        _print_json(
            {
                "goal_id": result.goal_id,
                "steps": result.steps,
                "restored_from": str(result.restored_from),
                "safety_snapshot": str(result.safety_snapshot) if result.safety_snapshot is not None else None,
                "previous_revision": result.previous_revision,
                "new_revision": result.new_revision,
            }
        )
        return
    print(f"Undo complete — goal: {result.goal_id} (steps: {result.steps})")
    print(f"  restored_from:   {result.restored_from}")
    if result.safety_snapshot is not None:
        print(f"  safety_snapshot: {result.safety_snapshot}")
    print(f"  revision:        {result.previous_revision} -> {result.new_revision}")


def _handle_undo(
    paths: Any,
    explicit_goal: str | None,
    positional_goal_id: str | None,
    steps: int,
    as_json: bool,
) -> None:
    if explicit_goal is not None and positional_goal_id is not None and explicit_goal != positional_goal_id:
        raise ValueError(
            f"Conflicting goal arguments: positional {positional_goal_id!r} vs --goal {explicit_goal!r}."
        )
    profile = load_profile(paths)
    target_goal = resolve_target_goal(profile, positional_goal_id or explicit_goal)
    result = undo_goal_mastery(paths, target_goal, steps=steps)
    _print_undo_result(result, as_json)


def _handle_export_obsidian(
    paths: Any,
    explicit_goal: str | None,
    positional_goal_id: str | None,
    out_dir: Path | None,
    with_graph_config: bool,
    today: date,
    as_json: bool,
) -> None:
    if explicit_goal is not None and positional_goal_id is not None and explicit_goal != positional_goal_id:
        raise ValueError(
            f"Conflicting goal arguments: positional {positional_goal_id!r} vs --goal {explicit_goal!r}."
        )
    profile = load_profile(paths)
    target_goal = resolve_target_goal(profile, positional_goal_id or explicit_goal)
    result = export_goal_to_obsidian(
        paths,
        target_goal,
        out_dir=out_dir,
        today=today,
        with_graph_config=with_graph_config,
    )
    _print_obsidian_export(result, as_json)


def _print_daily_plan(plan: dict[str, Any], as_json: bool) -> None:
    if as_json:
        _print_json(plan)
        return

    exam_str = (
        f"{plan['exam_date']} ({plan['tau_days']}d)"
        if plan.get("exam_date") and plan.get("tau_days") is not None
        else "not set"
    )
    print(f"Today plan — goal: {plan['goal_id']} | date: {plan['date']} | mode: {plan['mode']}")
    print(
        f"  Exam: {exam_str} | Burden: {plan['burden']:.1f}/{plan['daily_review_limit']} "
        f"| New limit: {plan['new_cards_limit']}"
    )
    pace = plan.get("pace_forecast", {})
    if pace.get("hw_total", 0) > 0:
        print(
            f"  High-weight: {pace['hw_mastered']}/{pace['hw_total']} "
            f"| Pace: {pace['status']}"
        )
        if pace.get("recommendation_ru"):
            print(f"  Note: {pace['recommendation_ru']}")
    print(
        f"  Queue: {plan['today_count']} card(s) (~{plan['est_minutes']} min) "
        f"[due={plan['due_total']}, pull_forward={plan['pull_forward_count']}]"
    )
    top_queue = plan.get("queue", [])[:5]
    if top_queue:
        print("  Top queue:")
        for idx, item in enumerate(top_queue, start=1):
            pf_tag = " [pull-forward]" if item.get("pull_forward") else ""
            print(
                f"    {idx}. {item['id']} ({item['node_id']}) "
                f"R={round(item['r_now'] * 100)}% w={item['weight']} ev={item['exam_ev_gain']:.3f}{pf_tag}"
            )
    rec = plan.get("next_recommended_node")
    if isinstance(rec, dict):
        rem_tag = " [REMEDIAL]" if rec.get("remedial") else ""
        print(
            f"  Next node: {rec['node_id']} — {rec['title']} "
            f"(reason={rec['reason']}, R_eff={round(rec['r_eff'] * 100)}%){rem_tag}"
        )
    flagged = plan.get("flagged_card_ids", [])
    if flagged:
        print(f"  Flagged (F): {', '.join(flagged)}")
    print("\nHandoff prompt:")
    print(plan.get("handoff_prompt_ru", ""))


def _handle_today(
    paths: Any,
    explicit_goal: str | None,
    positional_goal_id: str | None,
    today: date,
    limit_override: int | None,
    as_json: bool,
) -> None:
    if not paths.profile_path.is_file():
        message = "NO_PROFILE: run scripts/setup.py or goal-init"
        if as_json:
            _print_json({"status": "no_profile", "message": message})
            return
        print(message)
        return
    if explicit_goal is not None and positional_goal_id is not None and explicit_goal != positional_goal_id:
        raise ValueError(
            f"Conflicting goal arguments: positional {positional_goal_id!r} vs --goal {explicit_goal!r}."
        )
    profile = load_profile(paths)
    active_raw = profile.get("active_goal")
    has_active = isinstance(active_raw, str) and bool(active_raw.strip())
    if explicit_goal is None and positional_goal_id is None and not has_active:
        if as_json:
            _print_json({"active_goal": None, "status": "no_active_goal"})
            return
        print("Active goal: none (run goal-init)")
        return

    goal_id = resolve_target_goal(profile, positional_goal_id or explicit_goal)
    roadmap = load_roadmap(paths, goal_id)
    mastery = load_mastery(paths, goal_id)
    cards_data = load_cards(paths, goal_id)
    errors_data = load_errors(paths, goal_id) if paths.errors_path(goal_id).is_file() else {"errors": []}
    exam_cfg = get_goal_exam_config(profile, goal_id)
    plan = build_daily_plan(
        roadmap,
        mastery,
        cards_data,
        exam_cfg,
        today=today,
        errors_data=errors_data,
        limit_override=limit_override,
    )
    _print_daily_plan(plan, as_json)


def _handle_set_exam_config(
    paths: Any,
    explicit_goal: str | None,
    positional_goal_id: str | None,
    exam_date_raw: str | None,
    daily_limit: int | None,
    retention: float | None,
    as_json: bool,
) -> None:
    if explicit_goal is not None and positional_goal_id is not None and explicit_goal != positional_goal_id:
        raise ValueError(
            f"Conflicting goal arguments: positional {positional_goal_id!r} vs --goal {explicit_goal!r}."
        )
    profile = load_profile(paths)
    goal_id = resolve_target_goal(profile, positional_goal_id or explicit_goal)
    from tracking.storage import _CONFIG_UNSET

    updated = update_goal_exam_config(
        paths,
        goal_id,
        exam_date=_CONFIG_UNSET if exam_date_raw is None else exam_date_raw,
        daily_review_limit=_CONFIG_UNSET if daily_limit is None else daily_limit,
        desired_retention=_CONFIG_UNSET if retention is None else retention,
    )
    if as_json:
        _print_json({"goal_id": goal_id, **updated})
        return
    print(
        f"Exam config updated — {goal_id}: "
        f"exam_date={updated['exam_date'] or 'none'} "
        f"daily_limit={updated['daily_review_limit']} "
        f"retention={updated['desired_retention']:.2f}"
    )


def _handle_undo_review(
    paths: Any,
    explicit_goal: str | None,
    positional_goal_id: str | None,
    today: date,
    as_json: bool,
) -> None:
    if explicit_goal is not None and positional_goal_id is not None and explicit_goal != positional_goal_id:
        raise ValueError(
            f"Conflicting goal arguments: positional {positional_goal_id!r} vs --goal {explicit_goal!r}."
        )
    profile = load_profile(paths)
    target_goal = resolve_target_goal(profile, positional_goal_id or explicit_goal)
    res = run_undo_last_review_transaction(paths, target_goal, today=today)
    output_payload = {k: v for k, v in res.items() if k != "revert_event"}
    if as_json:
        _print_json(output_payload)
        return
    if not res["reverted"]:
        print(f"Nothing to undo — goal: {target_goal}")
        return
    print(f"Review undone — goal: {target_goal} | card: {res['card_id']} ({res['node_id']})")
    print(
        f"  reverted_event: {res['reverted_event_id']} "
        f"| restored FIRe: {res['restored_fire_events']} event(s), {res['restored_fire_cards']} card(s)"
    )


def _handle_fire_preview(
    paths: Any,
    explicit_goal: str | None,
    first: str,
    second: str | None,
    as_json: bool,
) -> None:
    profile = load_profile(paths)
    if second is not None:
        if explicit_goal is not None and explicit_goal != first:
            raise ValueError(
                f"Conflicting goal arguments: positional {first!r} vs --goal {explicit_goal!r}."
            )
        goal_id = validate_goal_id(first)
        node_id = second
    else:
        goal_id = resolve_target_goal(profile, explicit_goal)
        node_id = first
    roadmap = load_roadmap(paths, goal_id)
    preview = build_fire_preview(roadmap, node_id)
    if as_json:
        _print_json({"goal_id": goal_id, **preview})
        return
    print(f"FIRe preview — goal: {goal_id} | node: {node_id}")
    print("  Down credit (encompassings -> lower):")
    if not preview["down_credit"]:
        print("    - none")
    else:
        for item in preview["down_credit"]:
            print(f"    - {item['node_id']}: {item['weight']:.4f}")
    print("  Up penalty (dependents -> upper):")
    if not preview["up_penalty"]:
        print("    - none")
    else:
        for item in preview["up_penalty"]:
            print(f"    - {item['node_id']}: {item['weight']:.4f}")


def _handle_calibration(
    paths: Any,
    explicit_goal: str | None,
    positional_goal_id: str | None,
    as_json: bool,
) -> None:
    if explicit_goal is not None and positional_goal_id is not None and explicit_goal != positional_goal_id:
        raise ValueError(
            f"Conflicting goal arguments: positional {positional_goal_id!r} vs --goal {explicit_goal!r}."
        )
    profile = load_profile(paths)
    target_goal = resolve_target_goal(profile, positional_goal_id or explicit_goal)
    events = read_review_log_events(paths.review_log_path(target_goal))
    summary = compute_confidence_calibration(events, goal_id=target_goal)
    if as_json:
        _print_json(summary)
        return
    print(
        f"Confidence calibration — goal: {target_goal} "
        f"(explicit samples: {summary['total_samples']})"
    )
    if summary["total_samples"] == 0:
        print("  No explicit confidence records yet.")
        return
    labels = {"3": "Confident (3)", "2": "Unsure (2)", "1": "Guessed (1)"}
    for lvl in ("3", "2", "1"):
        row = summary["levels"][lvl]
        acc_str = f"{row['accuracy_pct']:.1f}%" if row["accuracy_pct"] is not None else "-"
        print(f"  {labels[lvl]}: {acc_str} ({row['correct']}/{row['total']})")
    print(f"  False confident (C=3 wrong): {summary['false_confident_count']}")
    gap = summary["overconfidence_gap"]
    print(f"  Overconfidence gap: {gap:+.4f}" if isinstance(gap, float) else "  Overconfidence gap: -")


def main(argv: list[str] | None = None) -> int:
    configure_utf8_streams()
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    try:
        paths = resolve_paths(args.root)
        today = parse_iso_date(args.today, "--today") if args.today is not None else study_today()

        if args.command == "goals":
            _handle_goals(paths, args.json)
        elif args.command == "switch-goal":
            _handle_switch_goal(paths, args.goal_id, args.json)
        elif args.command == "outer-fringe":
            _handle_outer_fringe(paths, args.goal, args.json)
        elif args.command == "validate-roadmap":
            return _handle_validate_roadmap(paths, args.goal, args.json)
        elif args.command == "update-bkt":
            _handle_update_bkt(paths, args.goal, args.node_id, bool(args.correct), today, args.json)
        elif args.command == "review-card":
            _handle_review_card(
                paths,
                args.goal,
                args.card_id,
                args.rating,
                today,
                args.json,
                confidence=args.confidence,
                failed_prereq_id=args.failed_prereq,
            )
        elif args.command == "due":
            _handle_due(paths, args.goal, bool(args.all_goals), today, args.json)
        elif args.command == "brief":
            _handle_brief(paths, args.goal, today, args.top, args.json)
        elif args.command == "context":
            _handle_context(paths, args.goal, args.node_id, today, args.json)
        elif args.command == "log-error":
            _handle_log_error(
                paths,
                args.goal,
                node_id=args.node_id,
                error_type=args.error_type,
                what_happened=args.what,
                root_cause=args.cause,
                fix_action=args.fix,
                cbm_confidence=args.cbm,
                today=today,
                as_json=args.json,
            )
        elif args.command == "update-node":
            _handle_update_node(
                paths,
                args.goal,
                node_id=args.node_id,
                status=args.status,
                level=args.level,
                gate_true=list(args.gate_true),
                gate_false=list(args.gate_false),
                next_review_raw=args.next_review,
                last_studied=args.last_studied,
                mental_model_add=list(args.mental_model),
                misconceptions_add=list(args.misconceptions),
                resolve_misconceptions=list(args.resolve_misconceptions),
                today=today,
                as_json=args.json,
            )
        elif args.command == "record-step":
            _handle_record_step(
                paths,
                args.goal,
                node_id=args.node_id,
                is_correct=args.correct,
                cbm_confidence=args.cbm,
                status=args.status,
                level=args.level,
                gate_true=list(args.gate_true),
                gate_false=list(args.gate_false),
                next_review_raw=args.next_review,
                last_studied=args.last_studied,
                mental_model_add=list(args.mental_model),
                misconceptions_add=list(args.misconceptions),
                resolve_misconceptions=list(args.resolve_misconceptions),
                error_type=args.error_type,
                what_happened=args.what,
                root_cause=args.cause,
                fix_action=args.fix,
                failed_prereq_id=args.failed_prereq,
                today=today,
                as_json=args.json,
            )
        elif args.command == "add-card":
            _handle_add_card(
                paths,
                args.goal,
                node_id=args.node_id,
                front=args.front,
                back=args.back,
                card_type=args.card_type,
                today=today,
                as_json=args.json,
            )
        elif args.command == "backup":
            _print_backup_result(create_backup(paths, args.output), args.json)
        elif args.command == "restore":
            _print_restore_result(
                restore_backup(paths, args.archive, force=bool(args.force)),
                args.json,
            )
        elif args.command == "delete-goal":
            _print_delete_goal_result(
                delete_goal(paths, args.goal_id, confirm=bool(args.yes)),
                args.json,
            )
        elif args.command == "undo":
            _handle_undo(paths, args.goal, args.goal_id, int(args.steps), args.json)
        elif args.command == "today":
            _handle_today(paths, args.goal, args.goal_id, today, args.limit, args.json)
        elif args.command == "set-exam-config":
            _handle_set_exam_config(
                paths,
                args.goal,
                args.goal_id,
                args.exam_date,
                args.daily_limit,
                args.retention,
                args.json,
            )
        elif args.command == "export-obsidian":
            _handle_export_obsidian(
                paths,
                args.goal,
                args.goal_id,
                args.out,
                bool(args.with_graph_config),
                today,
                args.json,
            )
        elif args.command == "undo-review":
            _handle_undo_review(paths, args.goal, args.goal_id, today, args.json)
        elif args.command == "fire-preview":
            _handle_fire_preview(paths, args.goal, args.first, args.second, args.json)
        elif args.command == "calibration":
            _handle_calibration(paths, args.goal, args.goal_id, args.json)
        else:
            raise ValueError(f"Unknown command: {args.command!r}")
    except (FileNotFoundError, ValueError, RuntimeError, OSError) as exc:
        logger.error("%s", exc)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
