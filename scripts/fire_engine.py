"""Pure-stdlib FIRe (Fractional Implicit Repetition) DAG engine, review transactions, undo, and calibration."""

from __future__ import annotations

import copy
import heapq
import math
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fsrs_exam import (
    FACTOR,
    INV_NEG_DECAY,
    LEECH_LAPSE_THRESHOLD,
    MIN_STABILITY,
    _STATUS_DEFAULT_READINESS,
    _fast_parse_date,
    clamp,
    dynamic_desired_retention,
    format_utc_iso,
    initial_difficulty,
    interval_for_retention,
    next_stability_forget,
    next_stability_recall,
    node_weight,
    percentile_linear,
    recompute_node_readiness,
    resolve_elapsed_days,
    resolve_ref_now_utc,
    retrievability,
    schedule_interval_days,
    _pick_int_in_range,
    _uniform_from_seed,
)
from tracking.config import TrackerPaths, parse_iso_date, validate_goal_id
from tracking.fsrs_adapter import CardReviewResult, apply_card_review
from tracking.storage import (
    append_review_log_events,
    file_lock,
    get_goal_exam_config,
    load_cards,
    load_mastery,
    load_profile,
    load_roadmap,
    read_review_log_events,
    save_cards_with_merge,
    save_mastery_with_merge,
    snapshot_goal_mastery,
)

DOWN_CREDIT_MAX_DEPTH = 4
DOWN_CREDIT_MIN_WEIGHT = 0.10
UP_PENALTY_MAX_DEPTH = 3
UP_PENALTY_MIN_WEIGHT = 0.15
MAX_DIFFICULTY_FOR_CREDIT = 7.5
MAX_IMP_STREAK = 3
MAX_R_FOR_CREDIT = 0.96
UP_PENALTY_R_FACTOR = 0.35
UP_PENALTY_MIN_R = 0.10
DIAG_S_DROP_FACTOR = 0.30
DIAG_MIN_BLAME = 0.08
DIAG_MAX_TARGETS = 2
DIAG_STREAK_WEIGHT = 0.12
CALIBRATION_MIN_SAMPLES = 5
CALIBRATION_EXPECTED_PROB: dict[int, float] = {
    1: 1.0 / 3.0,
    2: 2.0 / 3.0,
    3: 0.95,
}


@dataclass(frozen=True)
class ReviewTransactionResult:
    """Combined outcome of an explicit review, FIRe propagation, readiness recompute, and log events."""

    review_result: CardReviewResult
    events: list[dict[str, Any]]
    fire_summary: dict[str, Any]
    mastery_changed: bool


def _is_valid_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def normalize_node_encompassings(
    node: Mapping[str, Any],
    valid_node_ids: set[str] | None = None,
) -> dict[str, float]:
    """Read and sanitize optional node 'encompassings' (never copies from 'prerequisites')."""
    raw = node.get("encompassings")
    if not isinstance(raw, Mapping):
        return {}
    node_id = node.get("id")
    normalized: dict[str, float] = {}
    for target_id, raw_weight in raw.items():
        if not isinstance(target_id, str) or not target_id.strip():
            continue
        tid = target_id.strip()
        if isinstance(node_id, str) and tid == node_id:
            continue
        if valid_node_ids is not None and tid not in valid_node_ids:
            continue
        if not _is_valid_number(raw_weight):
            continue
        w = float(raw_weight)
        if w <= 0.0:
            continue
        normalized[tid] = min(1.0, w)
    return normalized


def build_encompassings_graph(roadmap: Mapping[str, Any]) -> dict[str, dict[str, float]]:
    """Build sanitized {node_id: {target_id: weight}} graph strictly from 'encompassings'."""
    nodes_list = roadmap.get("nodes", [])
    valid_ids = {
        str(node["id"])
        for node in nodes_list
        if isinstance(node, Mapping) and isinstance(node.get("id"), str) and node["id"].strip()
    }
    graph: dict[str, dict[str, float]] = {}
    for node in nodes_list:
        if not isinstance(node, Mapping):
            continue
        nid = node.get("id")
        if not isinstance(nid, str) or nid not in valid_ids:
            continue
        graph[nid] = normalize_node_encompassings(node, valid_ids)
    return graph


def build_dependents_graph(
    encompassings_graph: Mapping[str, Mapping[str, float]],
) -> dict[str, dict[str, float]]:
    """Build reverse graph {base_id: {upper_id: weight}} from an encompassings graph."""
    deps: dict[str, dict[str, float]] = {nid: {} for nid in encompassings_graph}
    for upper_id, targets in encompassings_graph.items():
        for base_id, weight in targets.items():
            if base_id == upper_id:
                continue
            bucket = deps.setdefault(base_id, {})
            prev = bucket.get(upper_id, 0.0)
            if weight > prev:
                bucket[upper_id] = weight
    return deps


def compute_max_path_weights(
    adjacency: Mapping[str, Mapping[str, float]],
    start_node: str,
    max_depth: int = DOWN_CREDIT_MAX_DEPTH,
    min_weight: float = DOWN_CREDIT_MIN_WEIGHT,
) -> dict[str, float]:
    """Compute max-product simple-path weights from start_node (immune to diamond inflation and cycles)."""
    if max_depth <= 0 or min_weight <= 0.0 or start_node not in adjacency:
        return {}

    # Max-heap via negated weight; ties broken by shallower depth so shortest equal-weight path expands first.
    heap: list[tuple[float, int, str, frozenset[str]]] = [(-1.0, 0, start_node, frozenset((start_node,)))]
    best: dict[str, float] = {}
    min_depth_expanded: dict[str, int] = {}

    while heap:
        neg_w, depth, cur, visited = heapq.heappop(heap)
        w = -neg_w
        if cur != start_node:
            prev_best = best.get(cur, 0.0)
            if w > prev_best:
                best[cur] = w

        if depth >= max_depth:
            continue
        prev_depth = min_depth_expanded.get(cur)
        if prev_depth is not None and depth >= prev_depth:
            continue
        min_depth_expanded[cur] = depth

        neighbors = adjacency.get(cur)
        if not neighbors:
            continue
        next_depth = depth + 1
        for nxt, raw_ew in neighbors.items():
            if nxt in visited or not _is_valid_number(raw_ew):
                continue
            ew = float(raw_ew)
            if ew <= 0.0:
                continue
            if ew > 1.0:
                ew = 1.0
            next_w = w * ew
            if next_w < min_weight:
                continue
            nxt_best = best.get(nxt, 0.0)
            nxt_min_d = min_depth_expanded.get(nxt)
            if next_w <= nxt_best and nxt_min_d is not None and next_depth >= nxt_min_d:
                continue
            heapq.heappush(heap, (-next_w, next_depth, nxt, visited | {nxt}))

    return best


def _virtual_elapsed_for_r(s_new: float, r_new: float) -> float:
    if r_new >= 0.999999:
        return 0.0
    r_clamped = clamp(r_new, 1e-6, 0.999999)
    return max(0.0, (s_new / FACTOR) * ((r_clamped ** INV_NEG_DECAY) - 1.0))


def _is_active_reviewed_card(card: Mapping[str, Any]) -> bool:
    if card.get("archived") or card.get("deleted"):
        return False
    fsrs = card.get("fsrs")
    if type(fsrs) is not dict and not isinstance(fsrs, dict):
        return False
    if fsrs.get("state", "new") == "new":
        return False
    reps_raw = fsrs.get("reps", 0)
    if type(reps_raw) is not int or reps_raw < 1:
        return False
    s_raw = fsrs.get("stability")
    s_type = type(s_raw)
    if s_type is float:
        return s_raw > 0.0 and math.isfinite(s_raw)
    if s_type is int:
        return s_raw > 0
    return False


def _index_cards_by_node(cards_data: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    indexed: dict[str, list[dict[str, Any]]] = {}
    for card in cards_data.get("cards", []):
        if not isinstance(card, dict):
            continue
        nid = card.get("node_id")
        if isinstance(nid, str):
            indexed.setdefault(nid, []).append(card)
    return indexed


def _card_fire_snapshot(fsrs: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "s": fsrs.get("stability"),
        "d": fsrs.get("difficulty"),
        "due": fsrs.get("due"),
        "virtual_last_review": fsrs.get("virtual_last_review"),
        "imp_streak": int(fsrs.get("imp_streak", 0) or 0),
    }


def _card_explicit_snapshot(fsrs: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "s": fsrs.get("stability"),
        "d": fsrs.get("difficulty"),
        "due": fsrs.get("due"),
        "state": fsrs.get("state", "new"),
        "reps": int(fsrs.get("reps", 0) or 0),
        "lapses": int(fsrs.get("lapses", 0) or 0),
        "last_review": fsrs.get("last_review"),
        "virtual_last_review": fsrs.get("virtual_last_review"),
        "imp_streak": int(fsrs.get("imp_streak", 0) or 0),
    }


def _make_implicit_event(
    *,
    parent_event_id: str,
    direction: str,
    ts_iso: str,
    study_day_iso: str,
    trigger_node_id: str,
    card_id: str,
    node_id: str,
    credit: float,
    before: dict[str, Any],
    after: dict[str, Any],
) -> dict[str, Any]:
    return {
        "event_id": str(uuid.uuid4()),
        "parent_event_id": parent_event_id,
        "type": "fire_implicit",
        "source_type": "fire_implicit",
        "direction": direction,
        "ts_utc": ts_iso,
        "study_day": study_day_iso,
        "trigger_node_id": trigger_node_id,
        "card_id": card_id,
        "node_id": node_id,
        "credit": round(float(credit), 6),
        "before": before,
        "after": after,
    }


def _compute_node_blame_stats(
    node_id: str,
    node_state: Mapping[str, Any],
    node_cards: Sequence[Mapping[str, Any]],
    today: date,
    ref_now_utc: datetime,
) -> tuple[float, float]:
    r_vals: list[float] = []
    streaks: list[int] = []
    for card in node_cards:
        if not _is_active_reviewed_card(card):
            continue
        fsrs = card["fsrs"]
        streaks.append(int(fsrs.get("imp_streak", 0) or 0))
        lapses = int(fsrs.get("lapses", 0) or 0)
        if lapses >= LEECH_LAPSE_THRESHOLD:
            continue
        s_val = float(fsrs["stability"])
        elapsed = resolve_elapsed_days(fsrs, today, now_utc=ref_now_utc)
        r_vals.append(retrievability(elapsed, s_val))

    if r_vals:
        r_vals.sort()
        r_own = 0.6 * percentile_linear(r_vals, 0.20) + 0.4 * (sum(r_vals) / len(r_vals))
    else:
        status = str(node_state.get("status", "available"))
        r_own = _STATUS_DEFAULT_READINESS.get(status, 0.0)
    avg_streak = (sum(streaks) / len(streaks)) if streaks else 0.0
    return r_own, avg_streak


def _down_credit_days_remaining(
    *,
    s_new: float,
    r_new: float,
    t_eff: float,
    desired_retention: float,
    weight_v: float,
    tau_days: int | None,
    enable_fuzz: bool,
    fuzz_seed: str,
) -> int:
    r_d_v = dynamic_desired_retention(desired_retention, weight_v, tau_days)
    if r_new < r_d_v:
        return 0

    ivl_full, _eff_dr, exam_safe = schedule_interval_days(
        stability=s_new,
        base_dr=desired_retention,
        weight=weight_v,
        tau_days=tau_days,
        enable_fuzz=enable_fuzz,
        fuzz_seed=fuzz_seed,
    )
    i_raw = interval_for_retention(s_new, r_d_v)
    if tau_days is not None and tau_days > 0:
        if tau_days <= 1:
            rem_raw = max(0, round(i_raw - t_eff))
            return min(1, rem_raw)
        if retrievability(t_eff + float(tau_days), s_new) >= r_d_v:
            # Exam-safe: use unfrozen retention interval shifted by virtual elapsed time.
            if exam_safe:
                return max(0, round(ivl_full - t_eff))
            return max(0, round(i_raw - t_eff))
        rem = max(0, round(ivl_full - t_eff))
        if rem >= tau_days:
            spread = max(2, round(0.15 * tau_days))
            lo = max(1, tau_days - spread)
            hi = max(1, tau_days - 1)
            return _pick_int_in_range(lo, hi, _uniform_from_seed(fuzz_seed)) if enable_fuzz else hi
        return rem

    return max(0, round(ivl_full - t_eff))


def apply_diagnostic_rollback(
    *,
    roadmap: Mapping[str, Any],
    mastery: Mapping[str, Any],
    cards_data: Mapping[str, Any],
    trigger_node_id: str,
    targets: Sequence[tuple[str, float]],
    parent_event_id: str,
    today: date,
    ref_now_utc: datetime,
    cards_by_node: dict[str, list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """Apply soft diagnostic rollback (Flow 3) to selected prerequisite nodes and return log events."""
    if not targets:
        return []
    indexed = cards_by_node if cards_by_node is not None else _index_cards_by_node(cards_data)
    ts_iso = format_utc_iso(ref_now_utc)
    today_iso = today.isoformat()
    events: list[dict[str, Any]] = []

    for prereq_id, raw_beta in targets:
        beta = clamp(float(raw_beta), 0.0, 1.0)
        if beta <= 0.0:
            continue
        for card in indexed.get(prereq_id, []):
            if not _is_active_reviewed_card(card):
                continue
            fsrs = card["fsrs"]
            before = _card_fire_snapshot(fsrs)
            s_val = float(fsrs["stability"])
            elapsed = resolve_elapsed_days(fsrs, today, now_utc=ref_now_utc)
            r_now = retrievability(elapsed, s_val)
            s_new = max(MIN_STABILITY, s_val * (1.0 - DIAG_S_DROP_FACTOR * beta))
            t_eff = _virtual_elapsed_for_r(s_new, r_now)

            fsrs["stability"] = round(s_new, 4)
            fsrs["due"] = today_iso
            fsrs["virtual_last_review"] = format_utc_iso(ref_now_utc - timedelta(days=t_eff))
            after = _card_fire_snapshot(fsrs)
            events.append(
                _make_implicit_event(
                    parent_event_id=parent_event_id,
                    direction="down_diagnostic",
                    ts_iso=ts_iso,
                    study_day_iso=today_iso,
                    trigger_node_id=trigger_node_id,
                    card_id=str(card.get("id", "")),
                    node_id=prereq_id,
                    credit=beta,
                    before=before,
                    after=after,
                )
            )
    return events


def propagate_fire(
    roadmap: Mapping[str, Any],
    mastery: dict[str, Any],
    cards_data: dict[str, Any],
    *,
    trigger_node_id: str,
    grade: int,
    parent_event_id: str,
    today: date,
    ref_now_utc: datetime,
    desired_retention: float,
    exam_date: date | None = None,
    failed_prereq_id: str | None = None,
    consec_fails: int = 0,
    enable_fuzz: bool = True,
    cards_by_node: dict[str, list[dict[str, Any]]] | None = None,
    encompassings_graph: dict[str, dict[str, float]] | None = None,
) -> list[dict[str, Any]]:
    """Run FIRe credit/penalty/diagnostic propagation in memory and return fire_implicit log events."""
    if grade == 2:
        # Hard (G=2) never propagates implicit credit or penalty.
        return []

    enc_graph = encompassings_graph if encompassings_graph is not None else build_encompassings_graph(roadmap)
    indexed = cards_by_node if cards_by_node is not None else _index_cards_by_node(cards_data)
    mastery_nodes = mastery.get("nodes", {})
    weights_by_node = {
        str(node["id"]): node_weight(node)
        for node in roadmap.get("nodes", [])
        if isinstance(node, Mapping) and isinstance(node.get("id"), str)
    }
    valid_node_ids = set(weights_by_node)
    tau_days: int | None = (exam_date - today).days if exam_date is not None else None
    ts_iso = format_utc_iso(ref_now_utc)
    today_iso = today.isoformat()
    events: list[dict[str, Any]] = []
    elapsed_cache: dict[str, float] = {}
    date_cache: dict[str, date | None] = {}
    ref_ts = ref_now_utc.timestamp()

    if grade in (3, 4):
        credits = compute_max_path_weights(
            enc_graph,
            trigger_node_id,
            max_depth=DOWN_CREDIT_MAX_DEPTH,
            min_weight=DOWN_CREDIT_MIN_WEIGHT,
        )
        for target_id, credit in sorted(credits.items(), key=lambda kv: (-kv[1], kv[0])):
            # Guard 1: only mastered, non-remedial nodes receive implicit credit.
            ns = mastery_nodes.get(target_id)
            if type(ns) is not dict:
                continue
            if ns.get("status") != "mastered" or ns.get("remedial"):
                continue
            weight_v = weights_by_node.get(target_id, 1.0)
            node_cards = indexed.get(target_id)
            if not node_cards:
                continue
            for card in node_cards:
                # Guard 2: active reviewed card with reps >= 1 and positive stability.
                if not _is_active_reviewed_card(card):
                    continue
                fsrs = card["fsrs"]
                s_val = float(fsrs["stability"])
                d_raw = fsrs.get("difficulty")
                d_val = clamp(float(d_raw), 1.0, 10.0) if (type(d_raw) is float or type(d_raw) is int) else initial_difficulty(3)
                lapses = int(fsrs.get("lapses", 0) or 0)
                imp_streak = int(fsrs.get("imp_streak", 0) or 0)
                # Guard 3: difficulty gate, leech exclusion, and implicit streak cap.
                if d_val > MAX_DIFFICULTY_FOR_CREDIT or lapses >= LEECH_LAPSE_THRESHOLD or imp_streak >= MAX_IMP_STREAK:
                    continue
                # Guard 4: skip very fresh cards without incrementing imp_streak.
                v_raw = fsrs.get("virtual_last_review")
                a_key = v_raw if (type(v_raw) is str and v_raw) else fsrs.get("last_review")
                if type(a_key) is str:
                    cached_el = elapsed_cache.get(a_key)
                    if cached_el is not None:
                        elapsed = cached_el
                    else:
                        elapsed = resolve_elapsed_days(fsrs, today, now_utc=ref_now_utc, _ref_now_resolved=ref_now_utc)
                        elapsed_cache[a_key] = elapsed
                else:
                    elapsed = resolve_elapsed_days(fsrs, today, now_utc=ref_now_utc, _ref_now_resolved=ref_now_utc)
                r_now = retrievability(elapsed, s_val)
                if r_now > MAX_R_FOR_CREDIT:
                    continue

                before = _card_fire_snapshot(fsrs)
                s_full = max(s_val, next_stability_recall(d_val, s_val, r_now, 3))
                s_new = s_val * ((s_full / s_val) ** credit)
                r_new = min(1.0, r_now + credit * (1.0 - r_now))
                t_eff = 0.0 if r_new >= 0.999999 else (s_new / FACTOR) * ((max(r_new, 1e-6) ** INV_NEG_DECAY) - 1.0)
                if t_eff < 0.0:
                    t_eff = 0.0
                card_id = card.get("id") if type(card.get("id")) is str else str(card.get("id", ""))
                days_rem = _down_credit_days_remaining(
                    s_new=s_new,
                    r_new=r_new,
                    t_eff=t_eff,
                    desired_retention=desired_retention,
                    weight_v=weight_v,
                    tau_days=tau_days,
                    enable_fuzz=enable_fuzz,
                    fuzz_seed=f"fire:{card_id}:{imp_streak + 1}:{today_iso}",
                )
                candidate_due = today + timedelta(days=days_rem)
                due_raw = fsrs.get("due")
                if type(due_raw) is str:
                    old_due = date_cache.get(due_raw)
                    if old_due is None and due_raw not in date_cache:
                        old_due = _fast_parse_date(due_raw)
                        date_cache[due_raw] = old_due
                else:
                    old_due = _fast_parse_date(due_raw)
                if old_due is not None and old_due >= today and candidate_due < old_due:
                    due_new = old_due
                else:
                    due_new = candidate_due

                v_iso = datetime.fromtimestamp(ref_ts - t_eff * 86400.0, tz=timezone.utc).isoformat().replace("+00:00", "Z")
                fsrs["stability"] = round(s_new, 4)
                fsrs["due"] = due_new.isoformat()
                fsrs["virtual_last_review"] = v_iso
                fsrs["imp_streak"] = imp_streak + 1
                after = _card_fire_snapshot(fsrs)
                events.append({
                    "event_id": str(uuid.uuid4()),
                    "parent_event_id": parent_event_id,
                    "type": "fire_implicit",
                    "source_type": "fire_implicit",
                    "direction": "down_credit",
                    "ts_utc": ts_iso,
                    "study_day": today_iso,
                    "trigger_node_id": trigger_node_id,
                    "card_id": card_id,
                    "node_id": target_id,
                    "credit": round(credit, 6),
                    "before": before,
                    "after": after,
                })
        return events

    if grade == 1:
        # Flow 2: upward penalty to nodes that encompass the failed base node.
        deps_graph = build_dependents_graph(enc_graph)
        penalties = compute_max_path_weights(
            deps_graph,
            trigger_node_id,
            max_depth=UP_PENALTY_MAX_DEPTH,
            min_weight=UP_PENALTY_MIN_WEIGHT,
        )
        for upper_id, credit in sorted(penalties.items(), key=lambda kv: (-kv[1], kv[0])):
            weight_u = weights_by_node.get(upper_id, 1.0)
            r_d_u = dynamic_desired_retention(desired_retention, weight_u, tau_days)
            for card in indexed.get(upper_id, []):
                if not _is_active_reviewed_card(card):
                    continue
                fsrs = card["fsrs"]
                before = _card_fire_snapshot(fsrs)
                s_val = float(fsrs["stability"])
                d_raw = fsrs.get("difficulty")
                d_val = clamp(float(d_raw), 1.0, 10.0) if _is_valid_number(d_raw) else initial_difficulty(3)
                elapsed = resolve_elapsed_days(fsrs, today, now_utc=ref_now_utc)
                r_now = retrievability(elapsed, s_val)
                s_f = next_stability_forget(d_val, s_val, r_now)
                s_new = clamp(s_val * ((s_f / s_val) ** credit), MIN_STABILITY, s_val)
                r_new = clamp(r_now * (1.0 - UP_PENALTY_R_FACTOR * credit), UP_PENALTY_MIN_R, r_now)
                t_eff = _virtual_elapsed_for_r(s_new, r_new)
                days_rem = max(0, round(interval_for_retention(s_new, r_d_u) - t_eff))
                pulled_due = today + timedelta(days=days_rem)
                old_due = _fast_parse_date(fsrs.get("due"))
                due_new = min(old_due, pulled_due) if old_due is not None else pulled_due

                fsrs["stability"] = round(s_new, 4)
                fsrs["due"] = due_new.isoformat()
                fsrs["virtual_last_review"] = format_utc_iso(ref_now_utc - timedelta(days=t_eff))
                after = _card_fire_snapshot(fsrs)
                events.append(
                    _make_implicit_event(
                        parent_event_id=parent_event_id,
                        direction="up_penalty",
                        ts_iso=ts_iso,
                        study_day_iso=today_iso,
                        trigger_node_id=trigger_node_id,
                        card_id=str(card.get("id", "")),
                        node_id=upper_id,
                        credit=credit,
                        before=before,
                        after=after,
                    )
                )

        # Flow 3: conditional diagnostic rollback down to encompassed prerequisite(s).
        diag_targets: list[tuple[str, float]] = []
        if failed_prereq_id is not None:
            clean_fp = failed_prereq_id.strip()
            if clean_fp and clean_fp in valid_node_ids and clean_fp != trigger_node_id:
                diag_targets = [(clean_fp, 1.0)]
        elif consec_fails >= 2:
            direct = enc_graph.get(trigger_node_id, {})
            scored: list[tuple[float, str]] = []
            for prereq_id, edge_w in direct.items():
                p_state = mastery_nodes.get(prereq_id)
                if not isinstance(p_state, Mapping):
                    p_state = {}
                r_own_p, avg_streak_p = _compute_node_blame_stats(
                    prereq_id,
                    p_state,
                    indexed.get(prereq_id, []),
                    today,
                    ref_now_utc,
                )
                blame = edge_w * ((1.0 - r_own_p) + DIAG_STREAK_WEIGHT * min(3.0, avg_streak_p))
                if blame >= DIAG_MIN_BLAME:
                    scored.append((blame, prereq_id))
            scored.sort(key=lambda item: (-item[0], item[1]))
            diag_targets = [(pid, min(1.0, blame)) for blame, pid in scored[:DIAG_MAX_TARGETS]]

        if diag_targets:
            events.extend(
                apply_diagnostic_rollback(
                    roadmap=roadmap,
                    mastery=mastery,
                    cards_data=cards_data,
                    trigger_node_id=trigger_node_id,
                    targets=diag_targets,
                    parent_event_id=parent_event_id,
                    today=today,
                    ref_now_utc=ref_now_utc,
                    cards_by_node=indexed,
                )
            )
    return events


def summarize_fire_events(parent_event_id: str, implicit_events: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Build a compact UI/CLI summary of FIRe events emitted during one explicit review."""
    down_credit_nodes: set[str] = set()
    down_credit_cards = 0
    up_penalty_nodes: set[str] = set()
    up_penalty_cards = 0
    down_diagnostic_nodes: set[str] = set()
    down_diagnostic_cards = 0
    for ev in implicit_events:
        direction = ev.get("direction")
        nid = str(ev.get("node_id", ""))
        if direction == "down_credit":
            down_credit_nodes.add(nid)
            down_credit_cards += 1
        elif direction == "up_penalty":
            up_penalty_nodes.add(nid)
            up_penalty_cards += 1
        elif direction == "down_diagnostic":
            down_diagnostic_nodes.add(nid)
            down_diagnostic_cards += 1

    return {
        "event_id": parent_event_id,
        "down_credit_nodes": len(down_credit_nodes),
        "down_credit_cards": down_credit_cards,
        "up_penalty_nodes": len(up_penalty_nodes),
        "up_penalty_cards": up_penalty_cards,
        "down_diagnostic_nodes": len(down_diagnostic_nodes),
        "down_diagnostic_cards": down_diagnostic_cards,
        "total_affected_cards": down_credit_cards + up_penalty_cards + down_diagnostic_cards,
    }


def execute_card_review_with_fire(
    roadmap: Mapping[str, Any],
    mastery: dict[str, Any],
    cards_data: dict[str, Any],
    *,
    card_record: dict[str, Any],
    rating: int,
    today: date,
    now_utc: datetime | None = None,
    desired_retention: float,
    exam_date: date | None = None,
    confidence: int | None = None,
    failed_prereq_id: str | None = None,
    enable_fuzz: bool = True,
) -> ReviewTransactionResult:
    """Apply explicit FSRS-6 review, FIRe propagation, and readiness recompute atomically in memory."""
    ref_now = resolve_ref_now_utc(today, now_utc)
    card_node_id = str(card_record.get("node_id", ""))
    valid_node_ids = {
        str(node["id"])
        for node in roadmap.get("nodes", [])
        if isinstance(node, Mapping) and isinstance(node.get("id"), str)
    }
    clean_failed_prereq: str | None = None
    if failed_prereq_id is not None:
        clean_failed_prereq = failed_prereq_id.strip()
        if not clean_failed_prereq:
            clean_failed_prereq = None
        else:
            if rating != 1:
                raise ValueError("--failed-prereq can only be used with rating 1 (Again).")
            if clean_failed_prereq == card_node_id:
                raise ValueError("--failed-prereq must differ from the card's own node_id.")
            if valid_node_ids and clean_failed_prereq not in valid_node_ids:
                raise ValueError(f"Unknown --failed-prereq node_id: {clean_failed_prereq!r}.")

    weights_by_node = {
        str(node["id"]): node_weight(node)
        for node in roadmap.get("nodes", [])
        if isinstance(node, Mapping) and isinstance(node.get("id"), str)
    }
    fsrs_obj = card_record.get("fsrs")
    if not isinstance(fsrs_obj, dict):
        raise ValueError(f"Card {card_record.get('id')!r} is missing a valid 'fsrs' object.")
    before_card = _card_explicit_snapshot(fsrs_obj)

    mastery_nodes = mastery.get("nodes", {})
    node_state = mastery_nodes.get(card_node_id)
    node_cf_before = int(node_state.get("consec_fails", 0) or 0) if isinstance(node_state, dict) else 0
    node_status_before = node_state.get("status") if isinstance(node_state, dict) else None
    node_remedial_before = bool(node_state.get("remedial", False)) if isinstance(node_state, dict) else False

    review_res = apply_card_review(
        card_record=card_record,
        rating_value=rating,
        today=today,
        desired_retention=desired_retention,
        exam_date=exam_date,
        node_weight=weights_by_node.get(card_node_id, 1.0),
        enable_fuzz=enable_fuzz,
        now_utc=ref_now,
    )
    after_card = _card_explicit_snapshot(fsrs_obj)

    mastery_changed = False
    node_cf_after = node_cf_before
    if isinstance(node_state, dict):
        node_cf_after = node_cf_before + 1 if rating == 1 else 0
        if node_cf_after != node_cf_before:
            node_state["consec_fails"] = node_cf_after
            mastery_changed = True

    event_id = str(uuid.uuid4())
    explicit_event: dict[str, Any] = {
        "event_id": event_id,
        "type": "review_explicit",
        "source_type": "explicit",
        "ts_utc": format_utc_iso(ref_now),
        "study_day": today.isoformat(),
        "card_id": review_res.card_id,
        "node_id": card_node_id,
        "grade": rating,
        "confidence": confidence,
        "failed_prereq_id": clean_failed_prereq,
        "elapsed_days": round(review_res.elapsed_days, 4),
        "before": before_card,
        "after": after_card,
        "node_consec_fails_before": node_cf_before,
        "node_consec_fails_after": node_cf_after,
        "node_status_before": node_status_before,
        "node_remedial_before": node_remedial_before,
    }

    enc_graph = build_encompassings_graph(roadmap)
    indexed_cards = _index_cards_by_node(cards_data)
    implicit_events = propagate_fire(
        roadmap,
        mastery,
        cards_data,
        trigger_node_id=card_node_id,
        grade=rating,
        parent_event_id=event_id,
        today=today,
        ref_now_utc=ref_now,
        desired_retention=desired_retention,
        exam_date=exam_date,
        failed_prereq_id=clean_failed_prereq,
        consec_fails=node_cf_after,
        enable_fuzz=enable_fuzz,
        cards_by_node=indexed_cards,
        encompassings_graph=enc_graph,
    )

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

    all_events = [explicit_event, *implicit_events]
    fire_summary = summarize_fire_events(event_id, implicit_events)
    return ReviewTransactionResult(
        review_result=review_res,
        events=all_events,
        fire_summary=fire_summary,
        mastery_changed=mastery_changed,
    )


def _locate_card(cards_data: dict[str, Any], goal_id: str, card_id: str) -> dict[str, Any]:
    matches = [c for c in cards_data["cards"] if c.get("id") == card_id]
    if not matches:
        raise ValueError(f"Card {card_id!r} not found in state/goals/{goal_id}/cards.json.")
    if len(matches) > 1:
        raise ValueError(f"Duplicate card id {card_id!r} found in state/goals/{goal_id}/cards.json.")
    return matches[0]


def run_card_review_transaction(
    paths: TrackerPaths,
    goal_id: str,
    card_id: str,
    rating: int,
    *,
    today: date,
    now_utc: datetime | None = None,
    confidence: int | None = None,
    failed_prereq_id: str | None = None,
    snapshot_mastery: bool = True,
    enable_fuzz: bool = True,
) -> ReviewTransactionResult:
    """Persist an explicit review + FIRe updates + review_log.jsonl under one outer mastery lock."""
    clean_goal_id = validate_goal_id(goal_id)
    mastery_path = paths.mastery_path(clean_goal_id)
    cards_path = paths.cards_path(clean_goal_id)
    log_path = paths.review_log_path(clean_goal_id)

    with file_lock(mastery_path):
        profile = load_profile(paths)
        exam_cfg = get_goal_exam_config(profile, clean_goal_id)
        desired_retention = exam_cfg["desired_retention"]
        exam_date = parse_iso_date(exam_cfg["exam_date"], "exam_date") if exam_cfg.get("exam_date") else None
        roadmap = (
            load_roadmap(paths, clean_goal_id)
            if paths.roadmap_path(clean_goal_id).is_file()
            else {"goal_id": clean_goal_id, "nodes": []}
        )
        cards_data = load_cards(paths, clean_goal_id)
        base_cards = copy.deepcopy(cards_data)
        has_mastery = mastery_path.is_file()
        mastery = load_mastery(paths, clean_goal_id) if has_mastery else {"goal_id": clean_goal_id, "nodes": {}}
        base_mastery = copy.deepcopy(mastery) if has_mastery else None
        target_card = _locate_card(cards_data, clean_goal_id, card_id)

        tx = execute_card_review_with_fire(
            roadmap,
            mastery,
            cards_data,
            card_record=target_card,
            rating=rating,
            today=today,
            now_utc=now_utc,
            desired_retention=desired_retention,
            exam_date=exam_date,
            confidence=confidence,
            failed_prereq_id=failed_prereq_id,
            enable_fuzz=enable_fuzz,
        )

        if snapshot_mastery and has_mastery:
            snapshot_goal_mastery(paths, clean_goal_id)
        save_cards_with_merge(cards_path, base_cards, cards_data)
        if has_mastery and base_mastery is not None and (tx.mastery_changed or mastery != base_mastery):
            save_mastery_with_merge(mastery_path, base_mastery, mastery, use_lock=False)
        append_review_log_events(log_path, tx.events, lock_target=None)
        return tx


def _restore_card_snapshot(fsrs: dict[str, Any], snap: Mapping[str, Any], *, explicit: bool) -> None:
    if "s" in snap:
        fsrs["stability"] = snap["s"]
    if "d" in snap:
        fsrs["difficulty"] = snap["d"]
    if "due" in snap:
        fsrs["due"] = snap["due"]
    if "virtual_last_review" in snap:
        fsrs["virtual_last_review"] = snap["virtual_last_review"]
    if "imp_streak" in snap:
        fsrs["imp_streak"] = int(snap["imp_streak"] or 0)
    if explicit:
        if "state" in snap:
            fsrs["state"] = snap["state"]
        if "reps" in snap:
            fsrs["reps"] = int(snap["reps"] or 0)
        if "lapses" in snap:
            fsrs["lapses"] = int(snap["lapses"] or 0)
        if "last_review" in snap:
            fsrs["last_review"] = snap["last_review"]


def undo_last_review_in_memory(
    roadmap: Mapping[str, Any],
    mastery: dict[str, Any],
    cards_data: dict[str, Any],
    events: Sequence[Mapping[str, Any]],
    *,
    goal_id: str,
    today: date,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Revert the latest un-reverted review_explicit and all its child fire_implicit events."""
    reverted_ids = {
        str(ev["reverted_event_id"])
        for ev in events
        if ev.get("type") == "review_reverted" and ev.get("reverted_event_id")
    }
    target_event: Mapping[str, Any] | None = None
    for ev in reversed(events):
        if ev.get("type") == "review_explicit":
            eid = str(ev.get("event_id", ""))
            if eid and eid not in reverted_ids:
                target_event = ev
                break

    if target_event is None:
        return {
            "status": "nothing_to_undo",
            "reverted": False,
            "goal_id": goal_id,
            "reverted_event_id": None,
            "card_id": None,
            "node_id": None,
            "restored_fire_events": 0,
            "restored_fire_cards": 0,
            "revert_event": None,
        }

    target_event_id = str(target_event["event_id"])
    cards_by_id = {
        str(c.get("id")): c
        for c in cards_data.get("cards", [])
        if isinstance(c, dict) and c.get("id") is not None
    }

    child_events = [
        ev
        for ev in events
        if ev.get("type") == "fire_implicit" and str(ev.get("parent_event_id", "")) == target_event_id
    ]
    restored_fire_cards: set[str] = set()
    for child in reversed(child_events):
        cid = str(child.get("card_id", ""))
        card = cards_by_id.get(cid)
        before_snap = child.get("before")
        if card is not None and isinstance(card.get("fsrs"), dict) and isinstance(before_snap, Mapping):
            _restore_card_snapshot(card["fsrs"], before_snap, explicit=False)
            restored_fire_cards.add(cid)

    target_card_id = str(target_event.get("card_id", ""))
    target_card = cards_by_id.get(target_card_id)
    target_before = target_event.get("before")
    if target_card is not None and isinstance(target_card.get("fsrs"), dict) and isinstance(target_before, Mapping):
        _restore_card_snapshot(target_card["fsrs"], target_before, explicit=True)

    target_node_id = str(target_event.get("node_id", ""))
    node_state = mastery.get("nodes", {}).get(target_node_id)
    if isinstance(node_state, dict):
        if "node_consec_fails_before" in target_event:
            node_state["consec_fails"] = int(target_event["node_consec_fails_before"] or 0)
        if target_event.get("node_status_before") is not None:
            node_state["status"] = target_event["node_status_before"]
        if "node_remedial_before" in target_event:
            node_state["remedial"] = bool(target_event["node_remedial_before"])

    ref_now = resolve_ref_now_utc(today, now_utc)
    recompute_node_readiness(
        roadmap,
        mastery,
        cards_data,
        today=today,
        now_utc=ref_now,
        apply_to_mastery=True,
    )

    revert_event = {
        "event_id": str(uuid.uuid4()),
        "type": "review_reverted",
        "reverted_event_id": target_event_id,
        "ts_utc": format_utc_iso(ref_now),
    }
    return {
        "status": "reverted",
        "reverted": True,
        "goal_id": goal_id,
        "reverted_event_id": target_event_id,
        "card_id": target_card_id,
        "node_id": target_node_id,
        "restored_fire_events": len(child_events),
        "restored_fire_cards": len(restored_fire_cards),
        "revert_event": revert_event,
    }


def run_undo_last_review_transaction(
    paths: TrackerPaths,
    goal_id: str,
    *,
    today: date,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Undo the last explicit review and its FIRe effects on disk while keeping review_log.jsonl append-only."""
    clean_goal_id = validate_goal_id(goal_id)
    mastery_path = paths.mastery_path(clean_goal_id)
    cards_path = paths.cards_path(clean_goal_id)
    log_path = paths.review_log_path(clean_goal_id)

    with file_lock(mastery_path):
        events = read_review_log_events(log_path)
        if not events:
            return {
                "status": "nothing_to_undo",
                "reverted": False,
                "goal_id": clean_goal_id,
                "reverted_event_id": None,
                "card_id": None,
                "node_id": None,
                "restored_fire_events": 0,
                "restored_fire_cards": 0,
                "revert_event": None,
            }
        roadmap = (
            load_roadmap(paths, clean_goal_id)
            if paths.roadmap_path(clean_goal_id).is_file()
            else {"goal_id": clean_goal_id, "nodes": []}
        )
        cards_data = load_cards(paths, clean_goal_id)
        base_cards = copy.deepcopy(cards_data)
        has_mastery = mastery_path.is_file()
        mastery = load_mastery(paths, clean_goal_id) if has_mastery else {"goal_id": clean_goal_id, "nodes": {}}
        base_mastery = copy.deepcopy(mastery) if has_mastery else None

        res = undo_last_review_in_memory(
            roadmap,
            mastery,
            cards_data,
            events,
            goal_id=clean_goal_id,
            today=today,
            now_utc=now_utc,
        )
        if not res["reverted"]:
            return res

        save_cards_with_merge(cards_path, base_cards, cards_data)
        if has_mastery and base_mastery is not None and mastery != base_mastery:
            save_mastery_with_merge(mastery_path, base_mastery, mastery, use_lock=False)
        append_review_log_events(log_path, [res["revert_event"]], lock_target=None)
        return res


def build_fire_preview(roadmap: Mapping[str, Any], node_id: str) -> dict[str, Any]:
    """Return calculated Max-Path FIRe credit (down) and penalty (up) weights for node_id."""
    enc_graph = build_encompassings_graph(roadmap)
    if node_id not in enc_graph:
        raise ValueError(f"Node {node_id!r} not found in roadmap.")
    deps_graph = build_dependents_graph(enc_graph)
    down = compute_max_path_weights(
        enc_graph,
        node_id,
        max_depth=DOWN_CREDIT_MAX_DEPTH,
        min_weight=DOWN_CREDIT_MIN_WEIGHT,
    )
    up = compute_max_path_weights(
        deps_graph,
        node_id,
        max_depth=UP_PENALTY_MAX_DEPTH,
        min_weight=UP_PENALTY_MIN_WEIGHT,
    )
    return {
        "node_id": node_id,
        "direct_encompassings": dict(sorted(enc_graph[node_id].items())),
        "down_credit": [
            {"node_id": nid, "weight": round(w, 6)}
            for nid, w in sorted(down.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "up_penalty": [
            {"node_id": nid, "weight": round(w, 6)}
            for nid, w in sorted(up.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
    }


def make_confidence_check_event(
    node_id: str,
    confidence: int,
    correct: bool,
    *,
    today: date,
    now_utc: datetime | None = None,
    failed_prereq_id: str | None = None,
) -> dict[str, Any]:
    """Build an explicit confidence_check event for review_log.jsonl."""
    ref_now = resolve_ref_now_utc(today, now_utc)
    return {
        "event_id": str(uuid.uuid4()),
        "type": "confidence_check",
        "source_type": "explicit",
        "ts_utc": format_utc_iso(ref_now),
        "study_day": today.isoformat(),
        "node_id": node_id,
        "confidence": int(confidence),
        "correct": bool(correct),
        "failed_prereq_id": failed_prereq_id,
    }


def compute_confidence_calibration(
    events: Sequence[Mapping[str, Any]],
    *,
    goal_id: str | None = None,
) -> dict[str, Any]:
    """Compute confidence calibration strictly from un-reverted source_type == 'explicit' events."""
    reverted_ids = {
        str(ev["reverted_event_id"])
        for ev in events
        if ev.get("type") == "review_reverted" and ev.get("reverted_event_id")
    }
    stats: dict[int, dict[str, int]] = {
        3: {"total": 0, "correct": 0},
        2: {"total": 0, "correct": 0},
        1: {"total": 0, "correct": 0},
    }
    expected_sum = 0.0
    total_correct = 0
    total_samples = 0
    false_confident = 0

    for ev in events:
        if ev.get("source_type") != "explicit":
            continue
        eid = str(ev.get("event_id", ""))
        if eid and eid in reverted_ids:
            continue
        ev_type = ev.get("type")
        conf_raw = ev.get("confidence")
        if isinstance(conf_raw, bool) or conf_raw not in (1, 2, 3):
            continue
        conf = int(conf_raw)

        if ev_type == "confidence_check":
            corr_raw = ev.get("correct")
            if not isinstance(corr_raw, bool):
                continue
            is_correct = corr_raw
        elif ev_type == "review_explicit":
            grade_raw = ev.get("grade")
            if isinstance(grade_raw, bool) or grade_raw not in (1, 2, 3, 4):
                continue
            is_correct = int(grade_raw) >= 2
        else:
            continue

        stats[conf]["total"] += 1
        if is_correct:
            stats[conf]["correct"] += 1
            total_correct += 1
        elif conf == 3:
            false_confident += 1
        expected_sum += CALIBRATION_EXPECTED_PROB[conf]
        total_samples += 1

    levels: dict[str, dict[str, Any]] = {}
    for lvl in (3, 2, 1):
        cnt = stats[lvl]["total"]
        cor = stats[lvl]["correct"]
        acc = round((cor / cnt) * 100.0, 1) if cnt > 0 else None
        levels[str(lvl)] = {
            "total": cnt,
            "correct": cor,
            "accuracy_pct": acc,
        }

    overconfidence_gap = (
        round((expected_sum / total_samples) - (total_correct / total_samples), 4)
        if total_samples > 0
        else None
    )
    return {
        "goal_id": goal_id,
        "total_samples": total_samples,
        "min_samples": CALIBRATION_MIN_SAMPLES,
        "sufficient_data": total_samples >= CALIBRATION_MIN_SAMPLES,
        "levels": levels,
        "false_confident_count": false_confident,
        "overconfidence_gap": overconfidence_gap,
    }
