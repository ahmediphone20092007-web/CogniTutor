"""Pure-stdlib FSRS-6 spaced repetition engine, exam scheduler, and DAG readiness planner."""

from __future__ import annotations

import hashlib
import math
import random
from collections import deque
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from typing import Any

# Official FSRS-6 default 21 parameters.
FSRS6_DEFAULT_WEIGHTS: tuple[float, ...] = (
    0.212, 1.2931, 2.3065, 8.2956,   # w0..w3: initial stability S0(G) for Again/Hard/Good/Easy
    6.4133, 0.8334, 3.0194, 0.001,   # w4..w7: initial & updated difficulty D
    1.8722, 0.1666, 0.796,           # w8..w10: recall stability gain
    1.4835, 0.0614, 0.2629, 1.6483,  # w11..w14: lapse (forget) stability
    0.6014, 1.8729,                  # w15: hard_penalty, w16: easy_bonus
    0.5425, 0.0912, 0.0658,          # w17..w19: same-day review stability
    0.1542,                          # w20: power-law forgetting curve decay
)

DECAY: float = FSRS6_DEFAULT_WEIGHTS[20]
FACTOR: float = (0.9 ** (-1.0 / DECAY)) - 1.0
INV_NEG_DECAY: float = -1.0 / DECAY

DEFAULT_DAILY_REVIEW_LIMIT = 60
DEFAULT_DESIRED_RETENTION = 0.90
DEFAULT_ROLLOVER_HOUR = 4
EXAM_RAMP_WINDOW_DAYS = 45
MAX_DYNAMIC_RETENTION = 0.965
MIN_STABILITY = 0.01
LEECH_LAPSE_THRESHOLD = 6
MAX_NEW_CARDS_PER_DAY = 25
PULL_FORWARD_MAX_TAU = 30
TRIAGE_TAU_DAYS = 21
TRIAGE_RHO_THRESHOLD = 0.50
PREREQ_ALPHA = 0.30
AVG_SECONDS_PER_CARD = 17
INTERLEAVE_WINDOW = 5

_ALL_GATE_FLAGS: tuple[str, ...] = (
    "delayed_24h",
    "serial_3_or_bkt",
    "interleaved_transfer",
    "solo_depth",
    "cbm_c3",
    "format_ok",
)

_STATUS_DEFAULT_READINESS: dict[str, float] = {
    "mastered": 0.92,
    "provisional": 0.75,
    "in_progress": 0.65,
    "needs_review": 0.55,
    "available": 0.0,
    "locked": 0.0,
}


def clamp(value: float, lo: float, hi: float) -> float:
    """Clamp value into the closed interval [lo, hi]."""
    if value < lo:
        return lo
    if value > hi:
        return hi
    return value


def _curve_params(weights: Sequence[float]) -> tuple[float, float, float]:
    if weights is FSRS6_DEFAULT_WEIGHTS:
        return DECAY, FACTOR, INV_NEG_DECAY
    decay = float(weights[20])
    if decay <= 0.0:
        raise ValueError(f"FSRS-6 decay parameter w[20] must be positive, got {decay}.")
    inv_neg_decay = -1.0 / decay
    factor = (0.9 ** inv_neg_decay) - 1.0
    return decay, factor, inv_neg_decay


def study_today(now: datetime | None = None, rollover_hour: int = DEFAULT_ROLLOVER_HOUR) -> date:
    """Return the Anki-style study date where hours before rollover_hour belong to the previous day."""
    if isinstance(rollover_hour, bool) or not (0 <= rollover_hour <= 23):
        raise ValueError(f"rollover_hour must be an integer in 0..23, got {rollover_hour!r}.")
    ref = now if now is not None else datetime.now()
    return (ref - timedelta(hours=rollover_hour)).date()


def _fast_parse_date(raw: object) -> date | None:
    if raw is None:
        return None
    if type(raw) is date:
        return raw
    if isinstance(raw, datetime):
        return raw.date()
    if type(raw) is not str:
        return None
    s = raw
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        try:
            return date(int(s[0:4]), int(s[5:7]), int(s[8:10]))
        except ValueError:
            return None
    s = s.strip()
    if not s:
        return None
    # Fast path for YYYY-MM-DD avoids regex/fromisoformat overhead on 2000+ cards.
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        try:
            return date(int(s[0:4]), int(s[5:7]), int(s[8:10]))
        except ValueError:
            return None
    if s.endswith("Z"):
        s = f"{s[:-1]}+00:00"
    try:
        return datetime.fromisoformat(s).date()
    except ValueError:
        return None


def _fast_parse_datetime_utc(raw: object) -> datetime | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = f"{s[:-1]}+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _validate_rating(rating: int) -> None:
    if isinstance(rating, bool) or rating not in (1, 2, 3, 4):
        raise ValueError(f"FSRS rating must be an integer in {{1, 2, 3, 4}}, got {rating!r}.")


def retrievability(
    elapsed_days: float,
    stability: float,
    weights: Sequence[float] = FSRS6_DEFAULT_WEIGHTS,
) -> float:
    """Compute power-law recall probability R(t, S) after elapsed_days >= 0."""
    if not math.isfinite(stability) or stability <= 0.0:
        raise ValueError(f"stability must be positive and finite, got {stability!r}.")
    t = elapsed_days if elapsed_days > 0.0 else 0.0
    decay, factor, _inv = _curve_params(weights)
    return (1.0 + factor * (t / stability)) ** (-decay)


def interval_for_retention(
    stability: float,
    desired_retention: float,
    weights: Sequence[float] = FSRS6_DEFAULT_WEIGHTS,
) -> float:
    """Compute continuous interval I(S, R_d) in days for target retention R_d in (0, 1)."""
    if not math.isfinite(stability) or stability <= 0.0:
        raise ValueError(f"stability must be positive and finite, got {stability!r}.")
    if not math.isfinite(desired_retention) or not (0.0 < desired_retention < 1.0):
        raise ValueError(f"desired_retention must be in (0, 1), got {desired_retention!r}.")
    _decay, factor, inv_neg_decay = _curve_params(weights)
    return (stability / factor) * ((desired_retention ** inv_neg_decay) - 1.0)


def initial_stability(rating: int, weights: Sequence[float] = FSRS6_DEFAULT_WEIGHTS) -> float:
    """Initial stability S0(G) for the first review of a new card."""
    _validate_rating(rating)
    return max(MIN_STABILITY, float(weights[rating - 1]))


def initial_difficulty(rating: int, weights: Sequence[float] = FSRS6_DEFAULT_WEIGHTS) -> float:
    """Initial difficulty D0(G) clamped to [1.0, 10.0]."""
    _validate_rating(rating)
    val = weights[4] - math.exp(weights[5] * (rating - 1)) + 1.0
    return clamp(val, 1.0, 10.0)


def next_difficulty(
    difficulty: float,
    rating: int,
    weights: Sequence[float] = FSRS6_DEFAULT_WEIGHTS,
) -> float:
    """Update difficulty with linear damping and mean reversion toward D0(4)."""
    _validate_rating(rating)
    d = clamp(float(difficulty), 1.0, 10.0)
    delta_d = -weights[6] * (rating - 3)
    d_next = d + delta_d * ((10.0 - d) / 9.0)
    d0_easy = initial_difficulty(4, weights)
    return clamp(weights[7] * d0_easy + (1.0 - weights[7]) * d_next, 1.0, 10.0)


def next_stability_same_day(
    stability: float,
    rating: int,
    weights: Sequence[float] = FSRS6_DEFAULT_WEIGHTS,
) -> float:
    """Update stability when reviewed again on the same day (elapsed_days < 1)."""
    _validate_rating(rating)
    s = max(MIN_STABILITY, float(stability))
    s_same = s * math.exp(weights[17] * (rating - 3 + weights[18])) * (s ** (-weights[19]))
    if rating >= 3:
        return max(s, s_same)
    return max(MIN_STABILITY, min(s, s_same))


def next_stability_recall(
    difficulty: float,
    stability: float,
    r_now: float,
    rating: int,
    weights: Sequence[float] = FSRS6_DEFAULT_WEIGHTS,
) -> float:
    """Update stability after a successful cross-day recall (G in {2, 3, 4})."""
    if rating not in (2, 3, 4):
        raise ValueError(f"Recall stability requires rating in {{2, 3, 4}}, got {rating!r}.")
    s = max(MIN_STABILITY, float(stability))
    d = clamp(float(difficulty), 1.0, 10.0)
    r = clamp(float(r_now), 0.0, 1.0)
    hard_penalty = weights[15] if rating == 2 else 1.0
    easy_bonus = weights[16] if rating == 4 else 1.0
    gain = (
        math.exp(weights[8])
        * (11.0 - d)
        * (s ** (-weights[9]))
        * (math.exp(weights[10] * (1.0 - r)) - 1.0)
        * hard_penalty
        * easy_bonus
    )
    return max(MIN_STABILITY, s * (1.0 + gain))


def next_stability_forget(
    difficulty: float,
    stability: float,
    r_now: float,
    weights: Sequence[float] = FSRS6_DEFAULT_WEIGHTS,
) -> float:
    """Update stability after a cross-day lapse (G == 1)."""
    s = max(MIN_STABILITY, float(stability))
    d = clamp(float(difficulty), 1.0, 10.0)
    r = clamp(float(r_now), 0.0, 1.0)
    s_f = (
        weights[11]
        * (d ** (-weights[12]))
        * (((s + 1.0) ** weights[13]) - 1.0)
        * math.exp(weights[14] * (1.0 - r))
    )
    return clamp(s_f, MIN_STABILITY, s)


def fsrs6_review_step(
    state: str,
    stability: float | None,
    difficulty: float | None,
    elapsed_days: float,
    rating: int,
    weights: Sequence[float] = FSRS6_DEFAULT_WEIGHTS,
) -> tuple[float, float]:
    """Compute (new_stability, new_difficulty) for any card state and rating."""
    _validate_rating(rating)
    if state == "new" or stability is None or stability <= 0.0:
        return initial_stability(rating, weights), initial_difficulty(rating, weights)

    s = max(MIN_STABILITY, float(stability))
    d = clamp(float(difficulty), 1.0, 10.0) if difficulty is not None else initial_difficulty(3, weights)
    new_d = next_difficulty(d, rating, weights)

    elapsed = elapsed_days if elapsed_days > 0.0 else 0.0
    if elapsed < 1.0:
        new_s = next_stability_same_day(s, rating, weights)
    else:
        r_now = retrievability(elapsed, s, weights)
        if rating == 1:
            new_s = next_stability_forget(d, s, r_now, weights)
        else:
            new_s = next_stability_recall(d, s, r_now, rating, weights)
    return new_s, new_d


def node_weight(node: Mapping[str, Any] | None) -> float:
    """Resolve numeric priority weight for a roadmap node (default 2.0 for high_weight, else 1.0)."""
    if not isinstance(node, Mapping):
        return 1.0
    raw_weight = node.get("weight")
    if isinstance(raw_weight, (int, float)) and not isinstance(raw_weight, bool):
        w = float(raw_weight)
        if math.isfinite(w) and w > 0.0:
            return w
    hw = node.get("high_weight")
    if isinstance(hw, bool):
        return 2.0 if hw else 1.0
    if node.get("exam_weight") == "high":
        return 2.0
    return 1.0


def dynamic_desired_retention(
    base_dr: float,
    weight: float,
    tau_days: int | None,
) -> float:
    """Compute weight- and deadline-aware desired retention with smooth quadratic ramp <= 0.965."""
    if weight >= 1.5:
        dr_base = clamp(base_dr + 0.02, 0.85, 0.93)
        dr_max = MAX_DYNAMIC_RETENTION
    elif weight >= 0.8:
        dr_base = clamp(base_dr, 0.82, 0.91)
        dr_max = 0.94
    else:
        dr_base = clamp(base_dr - 0.03, 0.80, 0.88)
        dr_max = 0.90

    if tau_days is None or tau_days <= 0 or tau_days > EXAM_RAMP_WINDOW_DAYS:
        return dr_base

    u = (float(EXAM_RAMP_WINDOW_DAYS) - float(tau_days)) / float(EXAM_RAMP_WINDOW_DAYS)
    return min(MAX_DYNAMIC_RETENTION, dr_base + (u * u) * (dr_max - dr_base))


def _uniform_from_seed(seed: str) -> float:
    digest = hashlib.blake2b(seed.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") / float(1 << 64)


def _pick_int_in_range(lo: int, hi: int, u: float) -> int:
    if hi <= lo:
        return lo
    span = hi - lo + 1
    offset = int(u * span)
    if offset >= span:
        offset = span - 1
    return lo + offset


def schedule_interval_days(
    stability: float,
    base_dr: float,
    weight: float,
    tau_days: int | None,
    *,
    enable_fuzz: bool = True,
    fuzz_seed: str | None = None,
    rng: random.Random | None = None,
    weights: Sequence[float] = FSRS6_DEFAULT_WEIGHTS,
) -> tuple[int, float, bool]:
    """Return (interval_days, effective_r_d, exam_safe) with anti-Fuzz-Collapse clamping."""
    r_d = dynamic_desired_retention(base_dr, weight, tau_days)
    i_raw = max(1, round(interval_for_retention(stability, r_d, weights)))

    if rng is not None:
        u = rng.random()
    elif fuzz_seed is not None:
        u = _uniform_from_seed(fuzz_seed)
    else:
        u = random.random()

    if enable_fuzz and i_raw >= 4:
        delta = max(1, round(0.05 * i_raw))
        i_normal = _pick_int_in_range(max(1, i_raw - delta), i_raw + delta, u)
    else:
        i_normal = i_raw

    if tau_days is None:
        return i_normal, r_d, False

    if tau_days < 0:
        # Exam already passed: resume normal spacing without crashing or trapping at 1 day.
        return i_normal, r_d, False

    if tau_days <= 1:
        # Avoid zero-day or division edge cases right on exam eve / exam day.
        return 1, r_d, False

    r_exam_proj = retrievability(float(tau_days), stability, weights)
    if r_exam_proj >= r_d:
        # Exam-safe: card will still meet target retention on exam day without wasting reviews.
        return i_normal, r_d, True

    if i_raw >= tau_days or i_normal >= tau_days:
        # Pull back before exam using an inward-shifted fuzz window to avoid Fuzz Collapse.
        spread = max(2, round(0.15 * tau_days))
        lo = max(1, tau_days - spread)
        hi = max(1, tau_days - 1)
        i_clamped = _pick_int_in_range(lo, hi, u) if enable_fuzz else hi
        return i_clamped, r_d, False

    return i_normal, r_d, False


def percentile_linear(sorted_values: Sequence[float], q: float = 0.20) -> float:
    """Compute linear-interpolated quantile on a pre-sorted non-empty sequence."""
    n = len(sorted_values)
    if n == 0:
        return 0.0
    if n == 1:
        return float(sorted_values[0])
    # Position q*n - 1 aligns Q20 cleanly with the bottom 20% tail (e.g., 1/5, 2/10).
    pos = clamp(q * n - 1.0, 0.0, float(n - 1))
    lo = int(math.floor(pos))
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return float(sorted_values[lo]) + frac * (float(sorted_values[hi]) - float(sorted_values[lo]))


def _has_recent_manual_override(node_state: Mapping[str, Any], ref_now: datetime) -> bool:
    raw = node_state.get("manual_override_at")
    if raw is None:
        return False
    override_dt = _fast_parse_datetime_utc(raw)
    if override_dt is None:
        return False
    return (ref_now - override_dt) < timedelta(hours=24)


def _topological_order(node_ids: list[str], prereqs_map: dict[str, list[str]]) -> list[str]:
    id_set = set(node_ids)
    in_degree: dict[str, int] = {nid: 0 for nid in node_ids}
    dependents: dict[str, list[str]] = {nid: [] for nid in node_ids}

    for nid in node_ids:
        seen_p: set[str] = set()
        for pid in prereqs_map[nid]:
            if pid in id_set and pid != nid and pid not in seen_p:
                seen_p.add(pid)
                dependents[pid].append(nid)
                in_degree[nid] += 1

    queue = deque(nid for nid in node_ids if in_degree[nid] == 0)
    order: list[str] = []
    while queue:
        cur = queue.popleft()
        order.append(cur)
        for nxt in dependents[cur]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    if len(order) < len(node_ids):
        placed = set(order)
        order.extend(nid for nid in node_ids if nid not in placed)
    return order


def _study_day_start_utc(d: date, rollover_hour: int = DEFAULT_ROLLOVER_HOUR) -> datetime:
    return datetime(d.year, d.month, d.day, rollover_hour, 0, 0, tzinfo=timezone.utc)


def resolve_ref_now_utc(
    today: date,
    now_utc: datetime | None = None,
    rollover_hour: int = DEFAULT_ROLLOVER_HOUR,
) -> datetime:
    """Resolve a timezone-aware UTC timestamp corresponding to the active study date."""
    if now_utc is not None:
        return now_utc.astimezone(timezone.utc) if now_utc.tzinfo is not None else now_utc.replace(tzinfo=timezone.utc)
    if today == study_today(rollover_hour=rollover_hour):
        return datetime.now(timezone.utc)
    return _study_day_start_utc(today, rollover_hour)


def format_utc_iso(dt: datetime) -> str:
    """Format a datetime as ISO-8601 UTC string ending in 'Z'."""
    utc_dt = dt.astimezone(timezone.utc) if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return utc_dt.isoformat().replace("+00:00", "Z")


def resolve_elapsed_days(
    fsrs_data: Mapping[str, Any],
    today: date,
    *,
    now_utc: datetime | None = None,
    rollover_hour: int = DEFAULT_ROLLOVER_HOUR,
    _ref_now_resolved: datetime | None = None,
) -> float:
    """Compute elapsed days from virtual_last_review (preferred) or last_review, supporting fractional days."""
    raw_virtual = fsrs_data.get("virtual_last_review")
    if raw_virtual:
        raw_anchor: Any = raw_virtual if type(raw_virtual) is not str else raw_virtual.strip()
    else:
        raw_anchor = fsrs_data.get("last_review")

    if type(raw_anchor) is str:
        anchor_str = raw_anchor
        if len(anchor_str) == 10 and anchor_str[4] == "-" and anchor_str[7] == "-":
            try:
                anchor_date = date(int(anchor_str[0:4]), int(anchor_str[5:7]), int(anchor_str[8:10]))
            except ValueError:
                anchor_date = None
            if anchor_date is not None:
                day_diff = (today - anchor_date).days
                if _ref_now_resolved is None and now_utc is None:
                    return float(day_diff) if day_diff > 0 else 0.0
                ref_now = _ref_now_resolved if _ref_now_resolved is not None else resolve_ref_now_utc(today, now_utc, rollover_hour)
                anchor_dt = datetime(anchor_date.year, anchor_date.month, anchor_date.day, rollover_hour, 0, 0, tzinfo=timezone.utc)
                raw_elapsed = (ref_now - anchor_dt).total_seconds() / 86400.0
                if raw_elapsed < 0.0:
                    raw_elapsed = 0.0
                # Guard against local-vs-UTC rollover mismatch crossing the 1.0-day same-day boundary.
                if day_diff >= 1 and raw_elapsed < 1.0:
                    return float(day_diff)
                if day_diff <= 0 and raw_elapsed >= 1.0:
                    return 0.0
                return raw_elapsed
        anchor_str = anchor_str.strip()
        if anchor_str:
            if len(anchor_str) == 10 and anchor_str[4] == "-" and anchor_str[7] == "-":
                anchor_date = _fast_parse_date(anchor_str)
                if anchor_date is not None:
                    return max(0.0, float((today - anchor_date).days))
            anchor_dt = _fast_parse_datetime_utc(anchor_str)
            if anchor_dt is not None:
                ref_now = _ref_now_resolved if _ref_now_resolved is not None else resolve_ref_now_utc(today, now_utc, rollover_hour)
                elapsed = (ref_now - anchor_dt).total_seconds() / 86400.0
                return elapsed if elapsed > 0.0 else 0.0
    elif raw_anchor is not None:
        anchor_date = _fast_parse_date(raw_anchor)
        if anchor_date is not None:
            return max(0.0, float((today - anchor_date).days))

    due_date = _fast_parse_date(fsrs_data.get("due"))
    stability = fsrs_data.get("stability")
    if due_date is not None and isinstance(stability, (int, float)) and not isinstance(stability, bool) and stability > 0:
        est_last = due_date - timedelta(days=max(1, round(float(stability))))
        return max(0.0, float((today - est_last).days))
    return 0.0


def _resolve_elapsed_days(fsrs_data: Mapping[str, Any], today: date) -> float:
    return resolve_elapsed_days(fsrs_data, today)


def recompute_node_readiness(
    roadmap: Mapping[str, Any],
    mastery: dict[str, Any],
    cards_data: Mapping[str, Any] | None = None,
    *,
    today: date | None = None,
    now_utc: datetime | None = None,
    apply_to_mastery: bool = False,
) -> dict[str, dict[str, Any]]:
    """Compute tail-sensitive node readiness, bounded topological R_eff, and hysteresis transitions."""
    ref_today = today if today is not None else study_today()
    ref_now = (
        now_utc.astimezone(timezone.utc)
        if now_utc is not None and now_utc.tzinfo is not None
        else (now_utc.replace(tzinfo=timezone.utc) if now_utc is not None else datetime.now(timezone.utc))
    )

    nodes_list = roadmap.get("nodes", [])
    mastery_nodes: dict[str, Any] = mastery.get("nodes", {})

    if cards_data is not None:
        cards_list = cards_data.get("cards", [])
    elif isinstance(mastery.get("cards"), list):
        cards_list = mastery["cards"]
    else:
        cards_list = []

    r_vals_by_node: dict[str, list[float]] = {}
    min_s_by_node: dict[str, float] = {}
    due_cnt_by_node: dict[str, int] = {}
    leech_cnt_by_node: dict[str, int] = {}

    has_now_utc = now_utc is not None
    ref_now_resolved = ref_now if has_now_utc else None
    today_date_cache: dict[str, date | None] = {}
    today_elapsed_cache: dict[str, float] = {}
    ref_ts_utc = ref_now.timestamp() if has_now_utc else 0.0
    anchor_utc_cache: dict[str, float] = {}
    rollover_h = DEFAULT_ROLLOVER_HOUR

    for card in cards_list:
        if type(card) is not dict and not isinstance(card, Mapping):
            continue
        nid = card.get("node_id")
        if type(nid) is not str:
            continue
        fsrs_raw = card.get("fsrs")
        if type(fsrs_raw) is not dict and not isinstance(fsrs_raw, Mapping):
            continue
        lapses_raw = fsrs_raw.get("lapses")
        lapses = int(lapses_raw) if lapses_raw else 0
        if lapses >= LEECH_LAPSE_THRESHOLD:
            leech_cnt_by_node[nid] = leech_cnt_by_node.get(nid, 0) + 1
            continue
        s_raw = fsrs_raw.get("stability")
        s_type = type(s_raw)
        if s_type is float:
            s_val = s_raw
        elif s_type is int:
            s_val = float(s_raw)
        else:
            continue
        if s_val <= 0.0 or not math.isfinite(s_val):
            continue
        if fsrs_raw.get("state", "new") == "new":
            continue

        # Cached fast elapsed-days lookup avoids reparsing identical ISO date strings 2000+ times.
        v_raw = fsrs_raw.get("virtual_last_review")
        anchor_key = v_raw if (type(v_raw) is str and v_raw) else fsrs_raw.get("last_review")
        if type(anchor_key) is str:
            cached_el = today_elapsed_cache.get(anchor_key)
            if cached_el is not None:
                elapsed = cached_el
            elif len(anchor_key) == 10 and anchor_key[4] == "-" and anchor_key[7] == "-":
                elapsed = resolve_elapsed_days(
                    fsrs_raw, ref_today, now_utc=now_utc, rollover_hour=rollover_h, _ref_now_resolved=ref_now_resolved
                )
                today_elapsed_cache[anchor_key] = elapsed
            else:
                a_dt = _fast_parse_datetime_utc(anchor_key)
                if a_dt is not None and has_now_utc:
                    raw_el = (ref_ts_utc - a_dt.timestamp()) / 86400.0
                    elapsed = raw_el if raw_el > 0.0 else 0.0
                    today_elapsed_cache[anchor_key] = elapsed
                else:
                    elapsed = resolve_elapsed_days(
                        fsrs_raw, ref_today, now_utc=now_utc, rollover_hour=rollover_h, _ref_now_resolved=ref_now_resolved
                    )
        else:
            elapsed = resolve_elapsed_days(
                fsrs_raw, ref_today, now_utc=now_utc, rollover_hour=rollover_h, _ref_now_resolved=ref_now_resolved
            )

        r_now = (1.0 + FACTOR * (elapsed / s_val)) ** (-DECAY)
        bucket = r_vals_by_node.get(nid)
        if bucket is None:
            r_vals_by_node[nid] = [r_now]
            min_s_by_node[nid] = s_val
        else:
            bucket.append(r_now)
            if s_val < min_s_by_node[nid]:
                min_s_by_node[nid] = s_val

        due_raw = fsrs_raw.get("due")
        if type(due_raw) is str:
            due_date = today_date_cache.get(due_raw)
            if due_date is None and due_raw not in today_date_cache:
                due_date = _fast_parse_date(due_raw)
                today_date_cache[due_raw] = due_date
        else:
            due_date = _fast_parse_date(due_raw)
        if due_date is not None and due_date <= ref_today:
            due_cnt_by_node[nid] = due_cnt_by_node.get(nid, 0) + 1

    node_ids: list[str] = []
    prereqs_map: dict[str, list[str]] = {}
    readiness: dict[str, dict[str, Any]] = {}

    for node in nodes_list:
        if not isinstance(node, Mapping):
            continue
        nid = node.get("id")
        if not isinstance(nid, str):
            continue
        node_ids.append(nid)
        raw_prereqs = node.get("prerequisites", [])
        prereqs_map[nid] = [p for p in raw_prereqs if isinstance(p, str)] if isinstance(raw_prereqs, list) else []

        node_state = mastery_nodes.get(nid)
        if not isinstance(node_state, dict):
            node_state = {}
        orig_status = str(node_state.get("status", "available"))
        status = orig_status
        prev_remedial = bool(node_state.get("remedial", False))
        remedial = prev_remedial
        consec_fails = int(node_state.get("consec_fails", 0) or 0)
        leech_count = leech_cnt_by_node.get(nid, 0)
        r_vals = r_vals_by_node.get(nid)
        changed = False
        was_mastered_flag = bool(node_state.get("was_mastered", False))

        if r_vals:
            r_vals.sort()
            count = len(r_vals)
            q20 = percentile_linear(r_vals, 0.20)
            mean_r = sum(r_vals) / count
            r_own = 0.6 * q20 + 0.4 * mean_r
            min_s = min_s_by_node[nid]
            overdue_ratio = due_cnt_by_node.get(nid, 0) / count
            has_cards = True

            gate = node_state.get("gate")
            gate_complete = isinstance(gate, Mapping) and all(bool(gate.get(f, False)) for f in _ALL_GATE_FLAGS)
            passed_mastery = was_mastered_flag or gate_complete or orig_status == "mastered"

            # Never downgrade back to locked, and respect recent manual status overrides (24h).
            if not _has_recent_manual_override(node_state, ref_now):
                if status == "mastered":
                    if r_own < 0.78 or q20 < 0.65 or overdue_ratio >= (1.0 / 3.0):
                        status = "needs_review"
                        was_mastered_flag = True
                        changed = True
                        if r_own < 0.50 or consec_fails >= 2:
                            remedial = True
                    elif prev_remedial and consec_fails == 0 and r_own >= 0.75:
                        remedial = False
                elif status == "needs_review":
                    if prev_remedial and consec_fails == 0 and r_own >= 0.75:
                        remedial = False
                    if r_own < 0.50 or consec_fails >= 2:
                        remedial = True
                    elif r_own >= 0.88 and q20 >= 0.78 and min_s >= 7.0 and not remedial and passed_mastery:
                        status = "mastered"
                        changed = True
                else:
                    if prev_remedial and consec_fails == 0 and r_own >= 0.75:
                        remedial = False
            elif prev_remedial and consec_fails == 0 and r_own >= 0.75:
                remedial = False

            if status == "locked":
                status = orig_status
        else:
            has_cards = False
            count = 0
            q20 = _STATUS_DEFAULT_READINESS.get(status, 0.0)
            mean_r = q20
            r_own = q20
            min_s = None
            overdue_ratio = 0.0

        if apply_to_mastery and isinstance(mastery_nodes.get(nid), dict):
            target_state = mastery_nodes[nid]
            if status != orig_status:
                target_state["status"] = status
                changed = True
            if remedial != prev_remedial:
                target_state["remedial"] = remedial
                changed = True
            if was_mastered_flag and not bool(target_state.get("was_mastered", False)):
                target_state["was_mastered"] = True
                changed = True

        readiness[nid] = {
            "has_cards": has_cards,
            "active_cards": count,
            "leech_count": leech_count,
            "r_own": round(r_own, 4),
            "q20": round(q20, 4),
            "mean_r": round(mean_r, 4),
            "r_eff": round(r_own, 4),
            "min_s": round(min_s, 4) if min_s is not None else None,
            "overdue_ratio": round(overdue_ratio, 4),
            "status": status,
            "previous_status": orig_status,
            "remedial": remedial,
            "consec_fails": consec_fails,
            "changed": changed,
        }

    # Bounded topological propagation: R_eff = R_own * (1 - alpha + alpha * min_prereq_reff).
    topo_order = _topological_order(node_ids, prereqs_map)
    r_eff_raw: dict[str, float] = {}
    base_factor = 1.0 - PREREQ_ALPHA
    for nid in topo_order:
        r_own_val = readiness[nid]["r_own"]
        prereqs = [p for p in prereqs_map[nid] if p in r_eff_raw and p != nid]
        if prereqs:
            min_p = min(r_eff_raw[p] for p in prereqs)
            eff = r_own_val * (base_factor + PREREQ_ALPHA * min_p)
        else:
            eff = r_own_val
        r_eff_raw[nid] = eff
        readiness[nid]["r_eff"] = round(eff, 4)

    return readiness


def micro_interleave(items: Sequence[dict[str, Any]], window: int = INTERLEAVE_WINDOW) -> list[dict[str, Any]]:
    """Reorder queue greedily within a small lookahead window to avoid consecutive same node_id."""
    n = len(items)
    if n <= 2 or window <= 1:
        return list(items)

    used = [False] * n
    result: list[dict[str, Any]] = []
    head = 0
    last_node: str | None = None

    while len(result) < n:
        while head < n and used[head]:
            head += 1
        if head >= n:
            break

        chosen = head
        if last_node is not None and items[head].get("node_id") == last_node:
            checked = 0
            idx = head + 1
            while idx < n and checked < window:
                if not used[idx]:
                    checked += 1
                    if items[idx].get("node_id") != last_node:
                        chosen = idx
                        break
                idx += 1

        used[chosen] = True
        picked = items[chosen]
        result.append(picked)
        last_node = str(picked.get("node_id", ""))

    return result


def select_next_recommended_node(
    roadmap: Mapping[str, Any],
    mastery: Mapping[str, Any],
    readiness: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Pick exactly one highest-priority next node without ever blocking on soft prerequisites."""
    nodes_list = roadmap.get("nodes", [])
    if not nodes_list:
        return None

    mastery_nodes = mastery.get("nodes", {})
    node_ids_set = {str(n.get("id")) for n in nodes_list if isinstance(n, Mapping) and n.get("id")}

    def _entry(node: Mapping[str, Any], reason: str) -> dict[str, Any]:
        nid = str(node["id"])
        rd = readiness.get(nid, {})
        ns = mastery_nodes.get(nid, {})
        return {
            "node_id": nid,
            "title": str(node.get("title", nid)),
            "status": str(rd.get("status", ns.get("status", "available"))),
            "tier": int(node.get("tier", 0)),
            "weight": node_weight(node),
            "high_weight": node_weight(node) >= 1.5,
            "remedial": bool(rd.get("remedial", ns.get("remedial", False))),
            "r_own": float(rd.get("r_own", 0.0)),
            "r_eff": float(rd.get("r_eff", 0.0)),
            "why": str(node.get("why") or "").strip() or None,
            "reason": reason,
        }

    remedial_candidates: list[tuple[tuple[Any, ...], Mapping[str, Any]]] = []
    hw_review_candidates: list[tuple[tuple[Any, ...], Mapping[str, Any]]] = []
    fringe_candidates: list[tuple[tuple[Any, ...], Mapping[str, Any]]] = []
    fallback_candidates: list[tuple[tuple[Any, ...], Mapping[str, Any]]] = []

    for node in nodes_list:
        if not isinstance(node, Mapping) or not isinstance(node.get("id"), str):
            continue
        nid = node["id"]
        rd = readiness.get(nid, {})
        ns = mastery_nodes.get(nid, {})
        status = str(rd.get("status", ns.get("status", "available")))
        is_remedial = bool(rd.get("remedial", ns.get("remedial", False)))
        w = node_weight(node)
        tier = int(node.get("tier", 0))

        if is_remedial:
            remedial_candidates.append(((-w, tier, nid), node))
            continue

        if status == "needs_review" and w >= 1.5:
            hw_review_candidates.append(((-w, float(rd.get("r_own", 0.0)), tier, nid), node))

        if status in ("available", "in_progress"):
            raw_prereqs = node.get("prerequisites", [])
            prereqs = [p for p in raw_prereqs if isinstance(p, str) and p in node_ids_set]
            all_ready = True
            for pid in prereqs:
                p_rd = readiness.get(pid, {})
                p_status = str(p_rd.get("status", mastery_nodes.get(pid, {}).get("status", "available")))
                p_reff = float(p_rd.get("r_eff", 0.0))
                if p_status != "mastered" or p_reff < 0.85:
                    all_ready = False
                    break
            if all_ready:
                in_prog_rank = 0 if status == "in_progress" else 1
                fringe_candidates.append(((-w, tier, in_prog_rank, nid), node))

        if status != "mastered":
            fallback_candidates.append(((tier, -w, nid), node))

    if remedial_candidates:
        remedial_candidates.sort(key=lambda pair: pair[0])
        return _entry(remedial_candidates[0][1], "remedial")
    if hw_review_candidates:
        hw_review_candidates.sort(key=lambda pair: pair[0])
        return _entry(hw_review_candidates[0][1], "needs_review_high_weight")
    if fringe_candidates:
        fringe_candidates.sort(key=lambda pair: pair[0])
        return _entry(fringe_candidates[0][1], "outer_fringe")
    if fallback_candidates:
        fallback_candidates.sort(key=lambda pair: pair[0])
        return _entry(fallback_candidates[0][1], "fallback")
    return None


def _compute_pace_forecast(
    roadmap: Mapping[str, Any],
    readiness: Mapping[str, Mapping[str, Any]],
    *,
    tau_days: int | None,
    daily_limit: int,
) -> dict[str, Any]:
    hw_total = 0
    hw_mastered = 0
    for node in roadmap.get("nodes", []):
        if not isinstance(node, Mapping) or not isinstance(node.get("id"), str):
            continue
        if node_weight(node) >= 1.5:
            hw_total += 1
            if readiness.get(node["id"], {}).get("status") == "mastered":
                hw_mastered += 1

    hw_remaining = max(0, hw_total - hw_mastered)
    if tau_days is None or tau_days <= 0:
        return {
            "status": "none",
            "hw_mastered": hw_mastered,
            "hw_total": hw_total,
            "hw_remaining": hw_remaining,
            "recommendation_ru": "",
            "recommendation_en": "",
        }

    if hw_remaining == 0:
        return {
            "status": "on_track",
            "hw_mastered": hw_mastered,
            "hw_total": hw_total,
            "hw_remaining": 0,
            "recommendation_ru": "Все ключевые темы освоены — удерживайте сохранность повторением.",
            "recommendation_en": "All high-weight topics mastered — maintain retention via reviews.",
        }

    # Heuristic budget: ~18 effective review-units per remaining high-weight topic before exam.
    required_budget = hw_remaining * 18.0
    available_budget = float(daily_limit * tau_days)
    ratio = required_budget / max(1.0, available_budget)
    if ratio <= 0.65:
        status = "on_track"
        rec_ru = "Темп в графике: продолжайте плановое повторение и 1 фокус-тему в день."
        rec_en = "On track: keep daily reviews and one focus topic per day."
    elif ratio <= 1.0:
        status = "tight"
        rec_ru = "Запас невелик: держите фокус на ключевых темах и не пропускайте повторения."
        rec_en = "Tight margin: prioritize high-weight topics and avoid skipping reviews."
    else:
        suggested = min(150, max(daily_limit + 10, math.ceil(required_budget / max(1, tau_days))))
        status = "behind"
        rec_ru = f"Темп низкий: сфокусируйтесь на high_weight или поднимите лимит до ~{suggested}/день."
        rec_en = f"Behind pace: focus on high-weight topics or raise daily limit to ~{suggested}/day."

    return {
        "status": status,
        "hw_mastered": hw_mastered,
        "hw_total": hw_total,
        "hw_remaining": hw_remaining,
        "recommendation_ru": rec_ru,
        "recommendation_en": rec_en,
    }


def build_session_handoff_prompt(
    goal_id: str,
    daily_plan: Mapping[str, Any],
    *,
    lang: str = "ru",
) -> str:
    """Build a compact structured handoff prompt for starting a new AI tutor chat."""
    mode = str(daily_plan.get("mode", "normal"))
    tau = daily_plan.get("tau_days")
    flagged_ids = list(daily_plan.get("flagged_card_ids", []))
    urgent_nodes = list(daily_plan.get("urgent_node_ids", []))
    rec_node = daily_plan.get("next_recommended_node")
    rec_id = str(rec_node["node_id"]) if isinstance(rec_node, Mapping) and rec_node.get("node_id") else None

    if lang == "en":
        exam_part = f", exam in {tau}d (mode={mode})" if isinstance(tau, int) and tau > 0 else f" (mode={mode})"
        lines = [f"CogniTutor session — goal `{goal_id}`{exam_part}."]
        if flagged_ids:
            shown = ", ".join(flagged_ids[:8])
            extra = f" (+{len(flagged_ids) - 8})" if len(flagged_ids) > 8 else ""
            lines.append(f"Run `/review` for flagged cards (F): {shown}{extra}.")
        if urgent_nodes:
            shown_u = ", ".join(urgent_nodes[:5])
            lines.append(f"Urgent nodes needing review/repair: {shown_u}.")
        if rec_id:
            lines.append(
                f"Next focus topic: `/learn` `{rec_id}` "
                f"(load context via `python scripts/tracker.py context {rec_id}`)."
            )
        elif not flagged_ids and not urgent_nodes:
            lines.append("Run `python scripts/tracker.py brief` and suggest one maintenance drill.")
        return "\n".join(lines)

    exam_part = f", до экзамена {tau} дн. (режим={mode})" if isinstance(tau, int) and tau > 0 else f" (режим={mode})"
    lines = [f"Сессия CogniTutor — цель `{goal_id}`{exam_part}."]
    if flagged_ids:
        shown = ", ".join(flagged_ids[:8])
        extra = f" (+{len(flagged_ids) - 8})" if len(flagged_ids) > 8 else ""
        lines.append(f"Запусти `/review` для карточек с флагом F: {shown}{extra}.")
    if urgent_nodes:
        shown_u = ", ".join(urgent_nodes[:5])
        lines.append(f"Срочные узлы (ремонт/повтор): {shown_u}.")
    if rec_id:
        lines.append(
            f"Следующая тема: `/learn` `{rec_id}` "
            f"(сначала выполни `python scripts/tracker.py context {rec_id}`)."
        )
    elif not flagged_ids and not urgent_nodes:
        lines.append("Запусти `python scripts/tracker.py brief` и предложи короткое закрепление.")
    return "\n".join(lines)


def build_daily_plan(
    roadmap: Mapping[str, Any],
    mastery: dict[str, Any],
    cards_data: Mapping[str, Any],
    goal_config: Mapping[str, Any] | None = None,
    *,
    today: date | None = None,
    now_utc: datetime | None = None,
    errors_data: Mapping[str, Any] | None = None,
    limit_override: int | None = None,
    readiness: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the dual-mode daily exam plan, interleaved queue, Burden limits, and handoff prompts."""
    ref_today = today if today is not None else study_today()
    cfg = goal_config if isinstance(goal_config, Mapping) else {}

    raw_exam = cfg.get("exam_date")
    if raw_exam is None:
        raw_exam = cfg.get("deadline")
    exam_date = _fast_parse_date(raw_exam)
    tau_days: int | None = (exam_date - ref_today).days if exam_date is not None else None

    raw_limit = cfg.get("daily_review_limit", DEFAULT_DAILY_REVIEW_LIMIT)
    if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 1:
        daily_limit = DEFAULT_DAILY_REVIEW_LIMIT
    else:
        daily_limit = raw_limit

    raw_dr = cfg.get("desired_retention", DEFAULT_DESIRED_RETENTION)
    if isinstance(raw_dr, bool) or not isinstance(raw_dr, (int, float)) or not (0.0 < float(raw_dr) < 1.0):
        base_dr = DEFAULT_DESIRED_RETENTION
    else:
        base_dr = float(raw_dr)

    effective_limit = (
        limit_override
        if isinstance(limit_override, int) and not isinstance(limit_override, bool) and limit_override > 0
        else daily_limit
    )

    node_readiness = (
        readiness
        if readiness is not None
        else recompute_node_readiness(roadmap, mastery, cards_data, today=ref_today, now_utc=now_utc)
    )

    weights_by_node: dict[str, float] = {}
    for node in roadmap.get("nodes", []):
        if isinstance(node, Mapping) and isinstance(node.get("id"), str):
            weights_by_node[node["id"]] = node_weight(node)

    burden = 0.0
    counts_7d = [0] * 7
    due_review_items: list[dict[str, Any]] = []
    due_new_items: list[dict[str, Any]] = []
    pull_forward_candidates: list[dict[str, Any]] = []
    flagged_card_ids: list[str] = []
    overdue_count = 0

    has_positive_tau = tau_days is not None and tau_days > 0
    tau_f = float(tau_days) if has_positive_tau else 0.0
    can_pull_forward = tau_days is not None and 1 <= tau_days <= PULL_FORWARD_MAX_TAU
    r_d_cache: dict[float, float] = {}
    today_iso = ref_today.isoformat()

    for card in cards_data.get("cards", []):
        if not isinstance(card, Mapping):
            continue
        card_id = str(card.get("id", ""))
        node_id = str(card.get("node_id", ""))
        fsrs_raw = card.get("fsrs")
        if not isinstance(fsrs_raw, Mapping):
            continue

        if bool(card.get("flagged_for_review", False)) and card_id:
            flagged_card_ids.append(card_id)

        state_str = str(fsrs_raw.get("state", "new"))
        due_date = _fast_parse_date(fsrs_raw.get("due"))
        due_iso = due_date.isoformat() if due_date is not None else None
        is_due = (due_date <= ref_today) if due_date is not None else (state_str == "new")

        if is_due:
            counts_7d[0] += 1
            if due_date is not None and due_date < ref_today:
                overdue_count += 1
        elif due_date is not None:
            delta_due = (due_date - ref_today).days
            if 1 <= delta_due < 7:
                counts_7d[delta_due] += 1

        w = weights_by_node.get(node_id, 1.0)
        s_raw = fsrs_raw.get("stability")
        d_raw = fsrs_raw.get("difficulty")
        has_stability = (
            state_str != "new"
            and isinstance(s_raw, (int, float))
            and not isinstance(s_raw, bool)
            and float(s_raw) > 0.0
            and math.isfinite(float(s_raw))
        )

        if not has_stability:
            if is_due:
                due_new_items.append(
                    {
                        "id": card_id,
                        "node_id": node_id,
                        "type": str(card.get("type", "concept")),
                        "state": state_str,
                        "due": due_iso,
                        "weight": w,
                        "r_now": 0.0,
                        "exam_ev_gain": 0.0,
                        "pull_forward": False,
                        "flagged_for_review": bool(card.get("flagged_for_review", False)),
                    }
                )
            continue

        s_val = float(s_raw)
        d_val = clamp(float(d_raw), 1.0, 10.0) if isinstance(d_raw, (int, float)) and not isinstance(d_raw, bool) else initial_difficulty(3)
        burden += 1.0 / (s_val if s_val > 1.0 else 1.0)

        elapsed = resolve_elapsed_days(fsrs_raw, ref_today, now_utc=now_utc)
        r_now = (1.0 + FACTOR * (elapsed / s_val)) ** (-DECAY)

        ev_gain = 0.0
        r_no_rev_exam = r_now
        if has_positive_tau:
            r_no_rev_exam = (1.0 + FACTOR * ((elapsed + tau_f) / s_val)) ** (-DECAY)
            # Inline Good (G=3) recall stability update to keep 2000-card loop under 50 ms.
            gain = (
                math.exp(FSRS6_DEFAULT_WEIGHTS[8])
                * (11.0 - d_val)
                * (s_val ** (-FSRS6_DEFAULT_WEIGHTS[9]))
                * (math.exp(FSRS6_DEFAULT_WEIGHTS[10] * (1.0 - r_now)) - 1.0)
            )
            s_if_good = max(MIN_STABILITY, s_val * (1.0 + gain))
            r_rev_exam = (1.0 + FACTOR * (tau_f / s_if_good)) ** (-DECAY)
            diff_r = r_rev_exam - r_no_rev_exam
            ev_gain = w * (diff_r if diff_r > 0.0 else 0.0)

        if is_due:
            due_review_items.append(
                {
                    "id": card_id,
                    "node_id": node_id,
                    "type": str(card.get("type", "concept")),
                    "state": state_str,
                    "due": due_iso,
                    "weight": w,
                    "r_now": round(r_now, 4),
                    "exam_ev_gain": round(ev_gain, 6),
                    "pull_forward": False,
                    "flagged_for_review": bool(card.get("flagged_for_review", False)),
                }
            )
        elif can_pull_forward:
            last_rev_iso = str(fsrs_raw.get("last_review") or "")
            if last_rev_iso == today_iso:
                continue
            r_target = r_d_cache.get(w)
            if r_target is None:
                r_target = dynamic_desired_retention(base_dr, w, tau_days)
                r_d_cache[w] = r_target
            if r_no_rev_exam < r_target:
                pull_forward_candidates.append(
                    {
                        "id": card_id,
                        "node_id": node_id,
                        "type": str(card.get("type", "concept")),
                        "state": state_str,
                        "due": due_iso,
                        "weight": w,
                        "r_now": round(r_now, 4),
                        "exam_ev_gain": round(ev_gain, 6),
                        "pull_forward": True,
                        "flagged_for_review": bool(card.get("flagged_for_review", False)),
                    }
                )

    load_7d = sum(counts_7d) / 7.0
    effective_load = max(burden, load_7d)
    free_slots = max(0.0, 0.80 * daily_limit - effective_load)

    due_total_count = len(due_review_items) + len(due_new_items)
    overdue_and_due_reviews = len(due_review_items)
    rho = (overdue_and_due_reviews / max(1.0, float(daily_limit * tau_days))) if has_positive_tau else 0.0

    if has_positive_tau and tau_days is not None and (tau_days <= TRIAGE_TAU_DAYS or rho > TRIAGE_RHO_THRESHOLD):
        mode = "triage"
        sort_strategy = "exam_ev_gain_desc"
        due_review_items.sort(key=lambda c: (-c["exam_ev_gain"], -c["weight"], -c["r_now"], c["id"]))
        new_cards_limit = 0
    elif overdue_and_due_reviews > daily_limit:
        mode = "catch_up"
        sort_strategy = "retrievability_desc"
        due_review_items.sort(key=lambda c: (-c["r_now"], -c["weight"], c["id"]))
        new_cards_limit = 0
    else:
        mode = "normal"
        sort_strategy = "retrievability_desc"
        due_review_items.sort(key=lambda c: (-c["r_now"], -c["weight"], c["due"] or "", c["id"]))
        new_cards_limit = min(MAX_NEW_CARDS_PER_DAY, int(free_slots // 3.5))

    due_new_items.sort(key=lambda c: (-c["weight"], c["due"] or "", c["id"]))

    selected: list[dict[str, Any]] = list(due_review_items[:effective_limit])
    remaining_slots = effective_limit - len(selected)

    new_selected_count = 0
    if remaining_slots > 0 and new_cards_limit > 0 and due_new_items:
        take_new = due_new_items[: min(new_cards_limit, remaining_slots)]
        selected.extend(take_new)
        new_selected_count = len(take_new)
        remaining_slots -= new_selected_count

    pull_forward_count = 0
    if remaining_slots > 0 and can_pull_forward and pull_forward_candidates:
        pull_forward_candidates.sort(key=lambda c: (-c["exam_ev_gain"], -c["weight"], c["id"]))
        take_pf = pull_forward_candidates[:remaining_slots]
        selected.extend(take_pf)
        pull_forward_count = len(take_pf)

    queue = micro_interleave(selected, window=INTERLEAVE_WINDOW)
    est_minutes = 0 if not queue else max(1, round(len(queue) * AVG_SECONDS_PER_CARD / 60))

    pace_forecast = _compute_pace_forecast(
        roadmap,
        node_readiness,
        tau_days=tau_days,
        daily_limit=daily_limit,
    )
    next_node = select_next_recommended_node(roadmap, mastery, node_readiness)

    urgent_node_ids = [
        nid
        for nid, rd in sorted(
            node_readiness.items(),
            key=lambda kv: (0 if kv[1]["remedial"] else 1, kv[1]["r_own"], kv[0]),
        )
        if rd["remedial"] or rd["status"] == "needs_review"
    ]

    goal_id = str(mastery.get("goal_id") or roadmap.get("goal_id") or "")
    open_errors_count = 0
    if errors_data is not None:
        open_errors_count = sum(
            1 for err in errors_data.get("errors", []) if isinstance(err, Mapping) and not bool(err.get("resolved", False))
        )

    plan: dict[str, Any] = {
        "goal_id": goal_id,
        "date": today_iso,
        "exam_date": exam_date.isoformat() if exam_date is not None else None,
        "tau_days": tau_days,
        "daily_review_limit": daily_limit,
        "desired_retention": round(base_dr, 4),
        "mode": mode,
        "sort_strategy": sort_strategy,
        "rho": round(rho, 4),
        "burden": round(burden, 2),
        "load_7d": round(load_7d, 2),
        "effective_load": round(effective_load, 2),
        "free_slots": round(free_slots, 2),
        "new_cards_limit": new_cards_limit,
        "due_reviews_total": len(due_review_items),
        "due_new_total": len(due_new_items),
        "due_total": due_total_count,
        "overdue_count": overdue_count,
        "new_selected_count": new_selected_count,
        "pull_forward_count": pull_forward_count,
        "today_count": len(queue),
        "est_minutes": est_minutes,
        "flagged_card_ids": flagged_card_ids,
        "flagged_cards_total": len(flagged_card_ids),
        "urgent_node_ids": urgent_node_ids,
        "open_errors_count": open_errors_count,
        "pace_forecast": pace_forecast,
        "next_recommended_node": next_node,
        "queue": queue,
    }
    plan["handoff_prompt_ru"] = build_session_handoff_prompt(goal_id, plan, lang="ru")
    plan["handoff_prompt_en"] = build_session_handoff_prompt(goal_id, plan, lang="en")
    return plan
