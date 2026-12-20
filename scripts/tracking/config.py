"""Configuration constants, path validation, and date helpers for tracker CLI."""

from __future__ import annotations

import difflib
import re
import sys
from collections.abc import Iterable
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

_SAFE_GOAL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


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

    def sessions_dir(self, goal_id: str) -> Path:
        """Return validated state/goals/<goal_id>/sessions directory path."""
        clean_id = validate_goal_id(goal_id)
        return _resolve_inside(self.state_goals_dir, clean_id, "sessions", label=f"Goal sessions {clean_id!r}")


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
