"""Validated JSON loading and atomic saving for CogniTutor state files."""

from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from tracking.config import (
    DEFAULT_DESIRED_RETENTION,
    MAX_DESIRED_RETENTION,
    SCHEMA_VERSION,
    TrackerPaths,
    parse_iso_date,
    validate_goal_id,
)


def create_profile_data(default_desired_retention: float = DEFAULT_DESIRED_RETENTION) -> dict[str, Any]:
    """Build a new profile JSON payload stamped with the current schema version."""
    return {
        "schema_version": SCHEMA_VERSION,
        "active_goal": None,
        "default_desired_retention": default_desired_retention,
        "goals": {},
    }


def create_mastery_data(goal_id: str, nodes: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a new mastery JSON payload stamped with the current schema version."""
    return {
        "schema_version": SCHEMA_VERSION,
        "goal_id": validate_goal_id(goal_id),
        "nodes": dict(nodes or {}),
    }


def create_cards_data(cards: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Build a new cards JSON payload stamped with the current schema version."""
    return {
        "schema_version": SCHEMA_VERSION,
        "cards": list(cards or []),
    }


def create_errors_data(errors: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Build a new errors JSON payload stamped with the current schema version."""
    return {
        "schema_version": SCHEMA_VERSION,
        "errors": list(errors or []),
    }


def load_json_object(path: Path, label: str) -> dict[str, Any]:
    """Load a UTF-8 JSON object from disk without silently recreating missing files."""
    if not path.is_file():
        raise FileNotFoundError(f"Required {label} file not found: {path}")
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Failed to read valid JSON from {label} ({path}): {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"{label} ({path}) must contain a JSON object at top level.")
    if "schema_version" in data:
        version = data["schema_version"]
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError(
                f"{label} ({path}) field 'schema_version' must be a positive integer, got {version!r}."
            )
    return data


def save_json_object(path: Path, data: dict[str, Any]) -> None:
    """Atomically write a JSON object in UTF-8 with a single .bak backup of the previous file."""
    is_new_file = not path.is_file()
    # Stamp newly created files with schema_version while keeping legacy files unchanged on update.
    payload_to_write = (
        {"schema_version": SCHEMA_VERSION, **data}
        if is_new_file and "schema_version" not in data
        else data
    )
    serialized = f"{json.dumps(payload_to_write, indent=2, ensure_ascii=False)}\n"
    temp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(serialized)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        if path.is_file():
            # Keep one .bak snapshot before replacing so manual recovery is always possible.
            backup_path = path.with_name(f"{path.name}.bak")
            shutil.copy2(path, backup_path)
        os.replace(temp_path, path)
    except OSError as exc:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise OSError(f"Failed to save JSON to {path}: {exc}") from exc


def load_profile(paths: TrackerPaths) -> dict[str, Any]:
    """Load state/profile.json."""
    return load_json_object(paths.profile_path, "profile")


def _validate_retention(raw_value: object, field_name: str) -> float:
    if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
        raise ValueError(f"Field '{field_name}' must be a number, got {raw_value!r}.")
    retention = float(raw_value)
    if not math.isfinite(retention) or not (0.0 < retention <= MAX_DESIRED_RETENTION):
        raise ValueError(
            f"Field '{field_name}' must be in (0, {MAX_DESIRED_RETENTION}], got {retention}."
        )
    return retention


def get_desired_retention(profile: dict[str, Any], goal_id: str | None = None) -> float:
    """Read desired_retention with priority: goal override -> default_desired_retention -> legacy -> default."""
    if goal_id is not None:
        goals_map = profile.get("goals")
        if isinstance(goals_map, dict):
            entry = goals_map.get(goal_id)
            if isinstance(entry, dict) and entry.get("desired_retention") is not None:
                return _validate_retention(entry["desired_retention"], f"goals.{goal_id}.desired_retention")

    if profile.get("default_desired_retention") is not None:
        return _validate_retention(profile["default_desired_retention"], "default_desired_retention")

    if profile.get("desired_retention") is not None:
        return _validate_retention(profile["desired_retention"], "desired_retention")

    return DEFAULT_DESIRED_RETENTION


def get_goal_deadline(profile: dict[str, Any], goal_id: str) -> str | None:
    """Read and validate ISO deadline for goal_id from profile.goals (with legacy fallback)."""
    goals_map = profile.get("goals")
    if isinstance(goals_map, dict):
        entry = goals_map.get(goal_id)
        if not isinstance(entry, dict):
            return None
        raw_deadline = entry.get("deadline")
        field_name = f"goals.{goal_id}.deadline"
    else:
        raw_deadline = profile.get("deadline")
        field_name = "deadline"

    if raw_deadline is None:
        return None
    return parse_iso_date(raw_deadline, field_name).isoformat()


def get_goal_why(profile: dict[str, Any], goal_id: str) -> str | None:
    """Read optional personal motivation ('why') for goal_id from profile.goals."""
    goals_map = profile.get("goals")
    if not isinstance(goals_map, dict):
        return None
    entry = goals_map.get(goal_id)
    if not isinstance(entry, dict):
        return None
    raw_why = entry.get("why")
    if raw_why is None:
        return None
    if not isinstance(raw_why, str):
        raise ValueError(f"Field 'goals.{goal_id}.why' must be a string or null, got {raw_why!r}.")
    cleaned = raw_why.strip()
    return cleaned or None


def require_active_goal(profile: dict[str, Any]) -> str:
    """Extract and validate non-empty active_goal from profile."""
    goal_id = profile.get("active_goal")
    if not isinstance(goal_id, str) or not goal_id.strip():
        raise ValueError("No active goal configured in state/profile.json (active_goal is empty).")
    return validate_goal_id(goal_id)


def resolve_target_goal(profile: dict[str, Any], explicit_goal_id: str | None = None) -> str:
    """Return validated explicit goal_id if given, otherwise fall back to active_goal."""
    if explicit_goal_id is not None:
        return validate_goal_id(explicit_goal_id)
    return require_active_goal(profile)


def list_goal_ids(paths: TrackerPaths, profile: dict[str, Any]) -> list[str]:
    """Collect unique valid goal_ids registered in profile or present under goals/ or state/goals/."""
    found: set[str] = set()

    goals_map = profile.get("goals")
    if isinstance(goals_map, dict):
        for raw_id in goals_map:
            try:
                found.add(validate_goal_id(raw_id))
            except ValueError:
                continue

    active = profile.get("active_goal")
    if isinstance(active, str) and active.strip():
        try:
            found.add(validate_goal_id(active))
        except ValueError:
            pass

    if paths.goals_dir.is_dir():
        for entry in paths.goals_dir.iterdir():
            if entry.is_dir() and (entry / "roadmap.json").is_file():
                try:
                    found.add(validate_goal_id(entry.name))
                except ValueError:
                    continue

    if paths.state_goals_dir.is_dir():
        for entry in paths.state_goals_dir.iterdir():
            if entry.is_dir() and (entry / "mastery.json").is_file():
                try:
                    found.add(validate_goal_id(entry.name))
                except ValueError:
                    continue

    return sorted(found)


def load_roadmap(paths: TrackerPaths, goal_id: str) -> dict[str, Any]:
    """Load and validate goals/<goal_id>/roadmap.json."""
    roadmap_file = paths.roadmap_path(goal_id)
    roadmap = load_json_object(roadmap_file, "roadmap")
    if roadmap.get("goal_id") != goal_id:
        raise ValueError(
            f"Roadmap goal_id mismatch: expected {goal_id!r}, got {roadmap.get('goal_id')!r}."
        )
    nodes = roadmap.get("nodes")
    if not isinstance(nodes, list):
        raise ValueError(f"Roadmap ({roadmap_file}) field 'nodes' must be a list.")
    seen_ids: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str) or not node["id"].strip():
            raise ValueError(f"Roadmap ({roadmap_file}) contains a node without a valid string 'id'.")
        node_id = node["id"]
        if node_id in seen_ids:
            raise ValueError(f"Roadmap ({roadmap_file}) contains duplicate node id: {node_id!r}.")
        seen_ids.add(node_id)
    return roadmap


def load_mastery(paths: TrackerPaths, goal_id: str) -> dict[str, Any]:
    """Load and validate state/goals/<goal_id>/mastery.json, checking goal_id alignment."""
    mastery_file = paths.mastery_path(goal_id)
    mastery = load_json_object(mastery_file, "mastery")
    if not isinstance(mastery.get("nodes"), dict):
        raise ValueError(f"Mastery ({mastery_file}) field 'nodes' must be an object.")
    if mastery.get("goal_id") != goal_id:
        raise ValueError(
            f"Mastery goal_id mismatch: expected {goal_id!r}, "
            f"mastery.json has {mastery.get('goal_id')!r}."
        )
    return mastery


def load_cards(paths: TrackerPaths, goal_id: str) -> dict[str, Any]:
    """Load and validate state/goals/<goal_id>/cards.json."""
    cards_file = paths.cards_path(goal_id)
    cards_data = load_json_object(cards_file, "cards")
    cards = cards_data.get("cards")
    if not isinstance(cards, list) or not all(isinstance(card, dict) for card in cards):
        raise ValueError(f"Cards ({cards_file}) field 'cards' must be a list of objects.")
    return cards_data


def load_errors(paths: TrackerPaths, goal_id: str) -> dict[str, Any]:
    """Load and validate state/goals/<goal_id>/errors.json."""
    errors_file = paths.errors_path(goal_id)
    errors_data = load_json_object(errors_file, "errors")
    errors = errors_data.get("errors")
    if not isinstance(errors, list) or not all(isinstance(err, dict) for err in errors):
        raise ValueError(f"Errors ({errors_file}) field 'errors' must be a list of objects.")
    return errors_data


def switch_active_goal(paths: TrackerPaths, profile: dict[str, Any], goal_id: str) -> dict[str, Any]:
    """Validate goal roadmap/mastery, ensure registry entry, and switch active_goal atomically."""
    clean_id = validate_goal_id(goal_id)
    load_roadmap(paths, clean_id)
    load_mastery(paths, clean_id)

    goals_map = profile.get("goals")
    if not isinstance(goals_map, dict):
        goals_map = {}
        profile["goals"] = goals_map

    if not isinstance(goals_map.get(clean_id), dict):
        goals_map[clean_id] = {
            "deadline": None,
            "desired_retention": get_desired_retention(profile),
            "why": None,
        }

    profile["active_goal"] = clean_id
    save_json_object(paths.profile_path, profile)
    return profile
