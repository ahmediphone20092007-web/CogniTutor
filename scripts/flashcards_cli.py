#!/usr/bin/env python3
"""Offline terminal FSRS flashcard trainer (0 LLM tokens, built on scripts/tracking/)."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from fire_engine import run_card_review_transaction
from fsrs_exam import node_weight, study_today
from tracking.config import (
    VALID_RATINGS,
    TrackerPaths,
    configure_utf8_streams,
    parse_iso_date,
    resolve_paths,
)
from tracking.queries import collect_due_cards
from tracking.storage import (
    get_goal_exam_config,
    list_goal_ids,
    load_cards,
    load_profile,
    load_roadmap,
    resolve_target_goal,
)

DEFAULT_DAILY_LIMIT = 20
logger = logging.getLogger("flashcards_cli")


@dataclass(frozen=True)
class QueuedCard:
    """Single due card paired with the loaded goal payload needed to persist reviews."""

    goal_id: str
    card_id: str
    node_id: str
    card_type: str
    front: str
    back: str
    desired_retention: float
    cards_data: dict[str, Any]
    card_record: dict[str, Any]
    exam_date: date | None = None
    node_weight: float = 1.0


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Review due FSRS flashcards offline in the terminal without LLM token cost.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Optional CogniTutor workspace root (default: repository root).",
    )
    target_group = parser.add_mutually_exclusive_group()
    target_group.add_argument(
        "--goal",
        type=str,
        default=None,
        metavar="GOAL_ID",
        help="Target goal_id (defaults to active_goal).",
    )
    target_group.add_argument(
        "--all-goals",
        action="store_true",
        help="Review due cards across all goals with cards.json.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_DAILY_LIMIT,
        metavar="N",
        help=f"Maximum number of cards to review in this session (default: {DEFAULT_DAILY_LIMIT}; 0 = unlimited).",
    )
    parser.add_argument(
        "--today",
        type=str,
        default=None,
        metavar="YYYY-MM-DD",
        help="Override current date for due/review calculations.",
    )
    return parser.parse_args(argv)


def _collect_goal_queue(
    paths: TrackerPaths,
    profile: dict[str, Any],
    goal_id: str,
    today: date,
) -> list[QueuedCard]:
    cards_data = load_cards(paths, goal_id)
    exam_cfg = get_goal_exam_config(profile, goal_id)
    desired_retention = exam_cfg["desired_retention"]
    exam_date = parse_iso_date(exam_cfg["exam_date"], "exam_date") if exam_cfg.get("exam_date") else None
    weights_by_node: dict[str, float] = {}
    if paths.roadmap_path(goal_id).is_file():
        roadmap = load_roadmap(paths, goal_id)
        weights_by_node = {
            node["id"]: node_weight(node)
            for node in roadmap.get("nodes", [])
            if isinstance(node, dict) and isinstance(node.get("id"), str)
        }
    records_by_id: dict[str, dict[str, Any]] = {}
    for card in cards_data["cards"]:
        raw_id = card.get("id")
        if isinstance(raw_id, str):
            if raw_id in records_by_id:
                raise ValueError(f"Duplicate card id {raw_id!r} in state/goals/{goal_id}/cards.json.")
            records_by_id[raw_id] = card

    queue: list[QueuedCard] = []
    for item in collect_due_cards(cards_data, today):
        card_id = str(item["id"])
        record = records_by_id.get(card_id)
        if record is None:
            continue
        queue.append(
            QueuedCard(
                goal_id=goal_id,
                card_id=card_id,
                node_id=str(item["node_id"]),
                card_type=str(item["type"]),
                front=str(record.get("front", "")),
                back=str(record.get("back", "")),
                desired_retention=desired_retention,
                cards_data=cards_data,
                card_record=record,
                exam_date=exam_date,
                node_weight=weights_by_node.get(str(item["node_id"]), 1.0),
            )
        )
    return queue


def _print_summary(
    *,
    reviewed_total: int,
    queue_total: int,
    rating_counts: dict[int, int],
    flagged_count: int,
    ai_review_items: list[tuple[str, str, str, str]],
    output_fn: Callable[[str], None],
) -> None:
    output_fn("")
    output_fn(
        f"Итог: повторено {reviewed_total}/{queue_total} "
        f"(Again: {rating_counts[1]}, Hard: {rating_counts[2]}, "
        f"Good: {rating_counts[3]}, Easy: {rating_counts[4]}) | флаг f: {flagged_count}"
    )
    if not ai_review_items:
        output_fn("Карточек для разбора с ИИ нет.")
        return

    ids_csv = ", ".join(card_id for card_id, _gid, _nid, _reason in ai_review_items)
    output_fn(f"Для разбора с ИИ (1/f): {ids_csv}")
    for card_id, goal_id, node_id, reason in ai_review_items:
        output_fn(f"  - {card_id} [{goal_id}/{node_id}, {reason}]")


def run_flashcards_session(
    *,
    paths: TrackerPaths,
    explicit_goal: str | None,
    all_goals: bool,
    limit: int | None,
    today: date,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> int:
    """Run an interactive offline flashcard review session and return exit code."""
    if limit is not None and limit < 0:
        raise ValueError(f"--limit must be >= 0 (0 = unlimited), got {limit}.")

    profile = load_profile(paths)
    if all_goals:
        goal_ids = [gid for gid in list_goal_ids(paths, profile) if paths.cards_path(gid).is_file()]
    else:
        goal_ids = [resolve_target_goal(profile, explicit_goal)]

    queue: list[QueuedCard] = []
    for gid in goal_ids:
        queue.extend(_collect_goal_queue(paths, profile, gid, today))

    total_due = len(queue)
    if total_due == 0:
        output_fn("Нет карточек к повторению на сегодня.")
        return 0

    effective_limit = None if (limit is None or limit == 0) else limit
    if effective_limit is not None and total_due > effective_limit:
        queue = queue[:effective_limit]
        output_fn(f"Due: {len(queue)} / {total_due} (daily cap; use --limit 0 for all)")
    else:
        output_fn(f"Due: {len(queue)} / {total_due}")

    rating_counts = {1: 0, 2: 0, 3: 0, 4: 0}
    flagged_count = 0
    reviewed_total = 0
    ai_review_items: list[tuple[str, str, str, str]] = []
    aborted = False

    for idx, entry in enumerate(queue, start=1):
        output_fn("")
        output_fn(
            f"[{idx}/{len(queue)}] {entry.goal_id} | {entry.node_id} | "
            f"{entry.card_id} ({entry.card_type})"
        )
        output_fn(f"Вопрос: {entry.front}")

        try:
            reveal_cmd = input_fn("Enter — показать ответ (q — выход): ")
        except (EOFError, KeyboardInterrupt):
            output_fn("\nСессия прервана.")
            break
        if reveal_cmd.strip().lower() == "q":
            break

        output_fn(f"Ответ: {entry.back}")
        while True:
            try:
                raw_choice = input_fn(
                    "Оценка [1=Again, 2=Hard, 3=Good, 4=Easy, f=флаг для ИИ, q=выход]: "
                )
            except (EOFError, KeyboardInterrupt):
                output_fn("\nСессия прервана.")
                aborted = True
                break

            choice = raw_choice.strip().lower()
            if choice == "q":
                aborted = True
                break
            if choice == "f":
                flagged_count += 1
                ai_review_items.append((entry.card_id, entry.goal_id, entry.node_id, "f"))
                output_fn("-> Помечено для разбора с ИИ (FSRS не изменён).")
                break
            if choice in ("1", "2", "3", "4"):
                rating = int(choice)
                tx = run_card_review_transaction(
                    paths,
                    entry.goal_id,
                    entry.card_id,
                    rating,
                    today=today,
                    snapshot_mastery=False,
                )
                result = tx.review_result
                rating_counts[rating] += 1
                reviewed_total += 1
                output_fn(
                    f"-> {rating} ({VALID_RATINGS[rating]}): due={result.new_due} "
                    f"(+{result.interval_days} d, state={result.new_state})"
                )
                if tx.fire_summary.get("total_affected_cards", 0) > 0:
                    output_fn(
                        f"   FIRe: credited={tx.fire_summary['down_credit_nodes']}n/"
                        f"{tx.fire_summary['down_credit_cards']}c, "
                        f"penalty={tx.fire_summary['up_penalty_nodes']}n/"
                        f"{tx.fire_summary['up_penalty_cards']}c, "
                        f"diag={tx.fire_summary['down_diagnostic_nodes']}n/"
                        f"{tx.fire_summary['down_diagnostic_cards']}c"
                    )
                if rating == 1:
                    ai_review_items.append((entry.card_id, entry.goal_id, entry.node_id, "Again"))
                break

            output_fn("Введите 1, 2, 3, 4, f или q.")

        if aborted:
            break

    _print_summary(
        reviewed_total=reviewed_total,
        queue_total=len(queue),
        rating_counts=rating_counts,
        flagged_count=flagged_count,
        ai_review_items=ai_review_items,
        output_fn=output_fn,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_utf8_streams()
    args = _parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    try:
        paths = resolve_paths(args.root)
        today = parse_iso_date(args.today, "--today") if args.today is not None else study_today()
        return run_flashcards_session(
            paths=paths,
            explicit_goal=args.goal,
            all_goals=bool(args.all_goals),
            limit=args.limit,
            today=today,
        )
    except (FileNotFoundError, ValueError, RuntimeError, OSError) as exc:
        logger.error("%s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
