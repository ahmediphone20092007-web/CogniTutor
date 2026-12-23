"""Configuration constants, path validation, and date helpers for tracker CLI."""

from __future__ import annotations

import difflib
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

DEFAULT_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCHEMA_VERSION = 1

# Classic BKT parameters specified for CogniTutor mastery tracking.
BKT_P_L0 = 0.20
BKT_P_T = 0.15
BKT_P_G = 0.25
BKT_P_S = 0.10

WHEEL_SPINNING_ATTEMPTS = 10
MASTERY_STREAK_TARGET = 3

DEFAULT_DESIRED_RETENTION = 0.88
MAX_DESIRED_RETENTION = 0.95

EXAM_WEIGHT_ORDER = {"high": 0, "medium": 1, "low": 2}
VALID_STATUSES = (
    "locked",
    "available",
    "in_progress",
    "provisional",
    "mastered",
    "needs_review",
)
VALID_LEVELS = ("novice", "intermediate", "advanced")
VALID_ERROR_TYPES = ("slip", "lapse", "rule", "knowledge")
VALID_GATE_FLAGS = (
    "delayed_24h",
    "serial_3_or_bkt",
    "interleaved_transfer",
    "solo_depth",
    "cbm_c3",
    "format_ok",
)
VALID_CBM_VALUES = (1, 2, 3)
VALID_CARD_TYPES = ("concept", "cloze", "contrast")
HYPERCORRECTION_DAYS = 7
VALID_RATINGS = {1: "Again", 2: "Hard", 3: "Good", 4: "Easy"}

MENTAL_MODEL_MAX_ITEMS = 3
MISCONCEPTIONS_MAX_ITEMS = 3
ARCHIVED_REASONING_MAX_ITEMS = 20
MASTERY_BACKUP_RETENTION = 10
REASONING_NOTE_MAX_LEN = 140

_SAFE_GOAL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MULTI_WHITESPACE_RE = re.compile(r"\s+")


def truncate_reasoning_text(text: str, max_len: int = REASONING_NOTE_MAX_LEN) -> str:
    """Collapse whitespace and softly truncate long reasoning notes at a word boundary."""
    cleaned = _MULTI_WHITESPACE_RE.sub(" ", text).strip()
    if len(cleaned) <= max_len:
        return cleaned
    if max_len <= 1:
        return "…" if max_len == 1 else ""
    prefix = cleaned[: max_len - 1]
    space_idx = prefix.rfind(" ")
    if space_idx >= max_len // 2:
        trimmed = prefix[:space_idx]
    else:
        trimmed = prefix
    trimmed = trimmed.rstrip(" ,.;:-")
    if not trimmed:
        trimmed = prefix.rstrip()
    return f"{trimmed}…"


def normalize_reasoning_list(
    raw: object,
    field_name: str,
    *,
    max_items: int = 3,
    max_len: int = REASONING_NOTE_MAX_LEN,
) -> list[str]:
    """Validate, normalize, deduplicate, and bound a reasoning memory string list."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"Field '{field_name}' must be a list of strings or null, got {raw!r}.")
    items: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise ValueError(f"Field '{field_name}' must contain only strings, got {item!r}.")
        cleaned = truncate_reasoning_text(item, max_len=max_len)
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        items.append(cleaned)
    return items[-max_items:] if max_items > 0 else []


def merge_reasoning_entries_with_evicted(
    existing: object,
    additions: Sequence[str],
    *,
    field_name: str,
    max_items: int = 3,
    max_len: int = REASONING_NOTE_MAX_LEN,
) -> tuple[list[str], list[str]]:
    """Append unique normalized reasoning notes and return (kept, evicted_fifo_items)."""
    current = normalize_reasoning_list(existing, field_name, max_items=max_items, max_len=max_len)
    seen = {item.casefold() for item in current}
    for raw_entry in additions:
        if not isinstance(raw_entry, str) or not raw_entry.strip():
            raise ValueError(f"Field '{field_name}' entry must be a non-empty string.")
        cleaned = truncate_reasoning_text(raw_entry, max_len=max_len)
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        current.append(cleaned)
    evicted: list[str] = []
    if max_items > 0 and len(current) > max_items:
        evicted = current[:-max_items]
        current = current[-max_items:]
    return current, evicted


def merge_reasoning_entries(
    existing: object,
    additions: Sequence[str],
    *,
    field_name: str,
    max_items: int = 3,
    max_len: int = REASONING_NOTE_MAX_LEN,
) -> list[str]:
    """Append unique normalized reasoning notes with FIFO eviction to max_items."""
    kept, _evicted = merge_reasoning_entries_with_evicted(
        existing,
        additions,
        field_name=field_name,
        max_items=max_items,
        max_len=max_len,
    )
    return kept


def resolve_misconceptions_with_removed(
    existing: object,
    patterns: Sequence[str],
    *,
    field_name: str = "misconceptions",
    max_items: int = MISCONCEPTIONS_MAX_ITEMS,
    max_len: int = REASONING_NOTE_MAX_LEN,
) -> tuple[list[str], list[str]]:
    """Remove misconceptions matching case-insensitive substrings or 'all'; return (kept, removed)."""
    current = normalize_reasoning_list(existing, field_name, max_items=max_items, max_len=max_len)
    removed: list[str] = []
    for raw_pattern in patterns:
        if not isinstance(raw_pattern, str) or not raw_pattern.strip():
            raise ValueError("Field '--resolve-misconception' must be a non-empty string.")
        pat = _MULTI_WHITESPACE_RE.sub(" ", raw_pattern).strip()
        pat_key = pat.casefold()
        if pat_key == "all":
            removed.extend(current)
            current = []
        else:
            next_current: list[str] = []
            for item in current:
                if pat_key in item.casefold():
                    removed.append(item)
                else:
                    next_current.append(item)
            current = next_current
    return current, removed


def resolve_misconceptions_entries(
    existing: object,
    patterns: Sequence[str],
    *,
    field_name: str = "misconceptions",
    max_items: int = MISCONCEPTIONS_MAX_ITEMS,
    max_len: int = REASONING_NOTE_MAX_LEN,
) -> list[str]:
    """Remove misconceptions matching case-insensitive substrings or 'all'; ignore misses."""
    kept, _removed = resolve_misconceptions_with_removed(
        existing,
        patterns,
        field_name=field_name,
        max_items=max_items,
        max_len=max_len,
    )
    return kept


def append_archived_reasoning(
    existing: object,
    items: Sequence[str],
    *,
    reason: str,
    archive_date: date,
    max_items: int = ARCHIVED_REASONING_MAX_ITEMS,
) -> list[str]:
    """Append dated evicted/resolved reasoning notes into a bounded archive list."""
    current: list[str] = []
    if existing is None:
        current = []
    elif isinstance(existing, list):
        for entry in existing:
            if isinstance(entry, str) and entry.strip():
                current.append(entry.strip())
            elif isinstance(entry, dict) and isinstance(entry.get("text"), str) and entry["text"].strip():
                tag_date = str(entry.get("date") or archive_date.isoformat())
                tag_reason = str(entry.get("reason") or "archived")
                current.append(f"[{tag_date} {tag_reason}] {entry['text'].strip()}")
    seen = {item.casefold() for item in current}
    stamp = archive_date.isoformat()
    for raw_item in items:
        cleaned = _MULTI_WHITESPACE_RE.sub(" ", str(raw_item)).strip()
        if not cleaned:
            continue
        formatted = f"[{stamp} {reason}] {cleaned}"
        key = formatted.casefold()
        if key in seen:
            continue
        seen.add(key)
        current.append(formatted)
    if max_items > 0 and len(current) > max_items:
        current = current[-max_items:]
    return current


def configure_utf8_streams() -> None:
    """Reconfigure stdout/stderr to UTF-8 with replacement so non-cp1251 symbols never crash."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def format_unknown_node_error(node_id: str, known_ids: Iterable[str], source: str) -> str:
    """Format a single-line error for an unknown node_id with close-match suggestions."""
    candidates = sorted({str(item) for item in known_ids if isinstance(item, str) and item})
    matches = difflib.get_close_matches(node_id, candidates, n=3, cutoff=0.45)
    message = f"Node {node_id!r} not found in {source}."
    if matches:
        return f"{message} Did you mean: {', '.join(matches)}?"
    return message


def validate_goal_id(goal_id: object) -> str:
    """Validate and normalize a goal_id so it is safe to use as a single path segment."""
    if not isinstance(goal_id, str):
        raise ValueError(f"Invalid goal_id: {goal_id!r}")
    cleaned = goal_id.strip()
    if not cleaned or not _SAFE_GOAL_ID_PATTERN.match(cleaned) or ".." in cleaned:
        raise ValueError(f"Invalid goal_id: {goal_id!r}")
    return cleaned


def _resolve_inside(base_dir: Path, *parts: str, label: str) -> Path:
    root = base_dir.resolve()
    candidate = root.joinpath(*parts).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"{label} escapes base directory {root}: {candidate}") from exc
    return candidate


@dataclass(frozen=True)
class TrackerPaths:
    """Resolved file locations for a CogniTutor workspace."""

    root: Path
    state_dir: Path
    profile_path: Path
    state_goals_dir: Path
    goals_dir: Path

    def goal_dir(self, goal_id: str) -> Path:
        """Return validated goals/<goal_id> directory path."""
        clean_id = validate_goal_id(goal_id)
        return _resolve_inside(self.goals_dir, clean_id, label=f"Goal directory {clean_id!r}")

    def roadmap_path(self, goal_id: str) -> Path:
        """Return validated roadmap.json path ensuring goal_id stays inside goals_dir."""
        clean_id = validate_goal_id(goal_id)
        return _resolve_inside(self.goals_dir, clean_id, "roadmap.json", label=f"Goal roadmap {clean_id!r}")

    def goal_state_dir(self, goal_id: str) -> Path:
        """Return validated state/goals/<goal_id> directory path."""
        clean_id = validate_goal_id(goal_id)
        return _resolve_inside(self.state_goals_dir, clean_id, label=f"Goal state {clean_id!r}")

    def mastery_path(self, goal_id: str) -> Path:
        """Return validated state/goals/<goal_id>/mastery.json path."""
        clean_id = validate_goal_id(goal_id)
        return _resolve_inside(self.state_goals_dir, clean_id, "mastery.json", label=f"Goal mastery {clean_id!r}")

    def cards_path(self, goal_id: str) -> Path:
        """Return validated state/goals/<goal_id>/cards.json path."""
        clean_id = validate_goal_id(goal_id)
        return _resolve_inside(self.state_goals_dir, clean_id, "cards.json", label=f"Goal cards {clean_id!r}")

    def errors_path(self, goal_id: str) -> Path:
        """Return validated state/goals/<goal_id>/errors.json path."""
        clean_id = validate_goal_id(goal_id)
        return _resolve_inside(self.state_goals_dir, clean_id, "errors.json", label=f"Goal errors {clean_id!r}")

    def review_log_path(self, goal_id: str) -> Path:
        """Return validated state/goals/<goal_id>/review_log.jsonl path."""
        clean_id = validate_goal_id(goal_id)
        return _resolve_inside(
            self.state_goals_dir,
            clean_id,
            "review_log.jsonl",
            label=f"Goal review log {clean_id!r}",
        )

    def sessions_dir(self, goal_id: str) -> Path:
        """Return validated state/goals/<goal_id>/sessions directory path."""
        clean_id = validate_goal_id(goal_id)
        return _resolve_inside(self.state_goals_dir, clean_id, "sessions", label=f"Goal sessions {clean_id!r}")

    def backups_dir(self, goal_id: str) -> Path:
        """Return validated state/goals/<goal_id>/.backups directory path."""
        clean_id = validate_goal_id(goal_id)
        return _resolve_inside(self.state_goals_dir, clean_id, ".backups", label=f"Goal backups {clean_id!r}")


def resolve_paths(root: Path | None = None) -> TrackerPaths:
    """Resolve and validate repository root and state directory locations."""
    base_dir = (root if root is not None else DEFAULT_REPO_ROOT).expanduser().resolve()
    if not base_dir.exists():
        raise FileNotFoundError(f"Workspace root not found: {base_dir}")
    if not base_dir.is_dir():
        raise ValueError(f"Workspace root is not a directory: {base_dir}")

    state_dir = base_dir / "state"
    return TrackerPaths(
        root=base_dir,
        state_dir=state_dir,
        profile_path=state_dir / "profile.json",
        state_goals_dir=state_dir / "goals",
        goals_dir=base_dir / "goals",
    )


def _normalize_iso_string(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Field '{field_name}' must be a non-empty ISO date string, got {value!r}.")
    cleaned = value.strip()
    if cleaned.endswith("Z"):
        cleaned = f"{cleaned[:-1]}+00:00"
    return cleaned


def parse_iso_date(value: object, field_name: str) -> date:
    """Parse YYYY-MM-DD or ISO-8601 datetime string into a date."""
    cleaned = _normalize_iso_string(value, field_name)
    if _ISO_DATE_PATTERN.match(cleaned):
        try:
            return date.fromisoformat(cleaned)
        except ValueError as exc:
            raise ValueError(f"Invalid date in '{field_name}': {value!r}") from exc
    try:
        return datetime.fromisoformat(cleaned).date()
    except ValueError as exc:
        raise ValueError(f"Invalid ISO date/datetime in '{field_name}': {value!r}") from exc


def parse_iso_datetime_utc(value: object, field_name: str) -> datetime:
    """Parse YYYY-MM-DD or ISO-8601 datetime string into a timezone-aware UTC datetime."""
    cleaned = _normalize_iso_string(value, field_name)
    if _ISO_DATE_PATTERN.match(cleaned):
        parsed_date = parse_iso_date(cleaned, field_name)
        return datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=timezone.utc)
    try:
        parsed_dt = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid ISO datetime in '{field_name}': {value!r}") from exc
    if parsed_dt.tzinfo is None:
        return parsed_dt.replace(tzinfo=timezone.utc)
    return parsed_dt.astimezone(timezone.utc)


def is_older_than_24h(
    last_studied_raw: object,
    reference_date: date,
    now_utc: datetime | None = None,
) -> bool:
    """Return True when last_studied is at least 24 hours before the reference date/time."""
    if last_studied_raw is None:
        return False

    if isinstance(last_studied_raw, str) and ("T" in last_studied_raw or " " in last_studied_raw):
        studied_dt = parse_iso_datetime_utc(last_studied_raw, "last_studied")
        if now_utc is not None and reference_date == date.today():
            ref_dt = now_utc.astimezone(timezone.utc) if now_utc.tzinfo else now_utc.replace(tzinfo=timezone.utc)
        else:
            ref_dt = datetime.combine(reference_date, time.max, tzinfo=timezone.utc)
        return (ref_dt - studied_dt) >= timedelta(hours=24)

    # Date-only values represent calendar days; yesterday or earlier satisfies the after-sleep 24h rule.
    studied_date = parse_iso_date(last_studied_raw, "last_studied")
    return (reference_date - studied_date) >= timedelta(days=1)
