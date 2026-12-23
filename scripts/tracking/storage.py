"""Validated JSON loading and atomic saving for CogniTutor state files."""

from __future__ import annotations

import contextlib
import copy
import json
import logging
import math
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tracking.config import (
    DEFAULT_DESIRED_RETENTION,
    MASTERY_BACKUP_RETENTION,
    MAX_DESIRED_RETENTION,
    SCHEMA_VERSION,
    TrackerPaths,
    parse_iso_date,
    validate_goal_id,
)

REPLACE_MAX_ATTEMPTS = 5
REPLACE_BASE_DELAY_S = 0.05
LOCK_TIMEOUT_S = 5.0
LOCK_STALE_AFTER_S = 30.0
_LOCK_POLL_INTERVAL_S = 0.02


class ConcurrentModificationError(ValueError):
    """Raised when optimistic concurrency detects conflicting edits on the same record."""


@dataclass(frozen=True)
class UndoResult:
    """Summary returned after restoring mastery.json from a rotating .backups snapshot."""

    goal_id: str
    steps: int
    restored_from: Path
    safety_snapshot: Path | None
    previous_revision: int
    new_revision: int


def get_revision(data: dict[str, Any]) -> int:
    """Read optional integer revision field (defaulting to 0 for legacy schema_version 1 files)."""
    raw = data.get("revision")
    if raw is None:
        return 0
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raise ValueError(f"Field 'revision' must be a non-negative integer, got {raw!r}.")
    return raw


def atomic_replace_with_retry(
    src: Path,
    dst: Path,
    *,
    max_attempts: int = REPLACE_MAX_ATTEMPTS,
    base_delay_s: float = REPLACE_BASE_DELAY_S,
) -> None:
    """Atomically replace dst with src, retrying briefly on Windows PermissionError."""
    for attempt in range(max_attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt + 1 >= max_attempts:
                raise
            time.sleep(min(0.15, base_delay_s * (attempt + 1)))


def _copy_backup_with_retry(
    src: Path,
    dst: Path,
    *,
    max_attempts: int = REPLACE_MAX_ATTEMPTS,
    base_delay_s: float = REPLACE_BASE_DELAY_S,
) -> None:
    for attempt in range(max_attempts):
        try:
            shutil.copy2(src, dst)
            return
        except PermissionError:
            if attempt + 1 >= max_attempts:
                raise
            time.sleep(min(0.15, base_delay_s * (attempt + 1)))


def _unlink_lock_with_retry(lock_path: Path) -> None:
    for attempt in range(REPLACE_MAX_ATTEMPTS):
        try:
            lock_path.unlink()
            return
        except FileNotFoundError:
            return
        except PermissionError:
            if attempt + 1 >= REPLACE_MAX_ATTEMPTS:
                return
            time.sleep(min(0.1, 0.02 * (attempt + 1)))


@contextlib.contextmanager
def file_lock(
    target_path: Path,
    *,
    timeout_s: float = LOCK_TIMEOUT_S,
    stale_after_s: float = LOCK_STALE_AFTER_S,
) -> Iterator[Path]:
    """Acquire a short inter-process O_CREAT|O_EXCL lockfile with stale-lock recovery."""
    lock_path = target_path.with_name(f"{target_path.name}.lock")
    target_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_s
    acquired = False

    while not acquired:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                os.write(fd, f"{os.getpid()}:{time.time():.6f}\n".encode("ascii"))
            finally:
                os.close(fd)
            acquired = True
        except FileExistsError:
            try:
                age = time.time() - lock_path.stat().st_mtime
                if age >= stale_after_s:
                    try:
                        lock_path.unlink()
                        continue
                    except (FileNotFoundError, PermissionError):
                        pass
            except FileNotFoundError:
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for lock on {target_path}")
            time.sleep(_LOCK_POLL_INTERVAL_S)

    try:
        yield lock_path
    finally:
        _unlink_lock_with_retry(lock_path)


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
        "revision": 0,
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


def save_json_object(
    path: Path,
    data: dict[str, Any],
    *,
    use_lock: bool = True,
    expected_revision: int | None = None,
    bump_revision: bool = False,
) -> None:
    """Atomically write a JSON object in UTF-8 with lock, PermissionError retry, and .bak backup."""
    lock_ctx: contextlib.AbstractContextManager[Any] = (
        file_lock(path) if use_lock else contextlib.nullcontext()
    )
    with lock_ctx:
        is_new_file = not path.is_file()
        disk_revision = 0
        if expected_revision is not None and not is_new_file:
            disk_data = load_json_object(path, path.name)
            disk_revision = get_revision(disk_data)
            if disk_revision != expected_revision:
                raise ConcurrentModificationError(
                    f"Revision conflict writing {path.name}: expected {expected_revision}, "
                    f"found {disk_revision}."
                )

        # Stamp newly created files with schema_version while keeping legacy files unchanged on update.
        payload_to_write: dict[str, Any] = (
            {"schema_version": SCHEMA_VERSION, **data}
            if is_new_file and "schema_version" not in data
            else dict(data)
        )
        if bump_revision:
            base_rev = (
                expected_revision
                if expected_revision is not None
                else max(disk_revision, get_revision(data))
            )
            next_rev = base_rev + 1
            payload_to_write["revision"] = next_rev
            data["revision"] = next_rev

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
                _copy_backup_with_retry(path, backup_path)
            atomic_replace_with_retry(temp_path, path)
        except OSError as exc:
            if temp_path is not None and temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass
            raise OSError(f"Failed to save JSON to {path}: {exc}") from exc


def _merge_node_dict(
    node_id: str,
    base_node: dict[str, Any],
    upd_node: dict[str, Any],
    disk_node: dict[str, Any],
    *,
    path_name: str,
    base_rev: int,
    disk_rev: int,
) -> dict[str, Any]:
    """Merge non-overlapping field updates on the same mastery node or raise on conflict."""
    sentinel = object()
    all_keys = set(base_node) | set(upd_node) | set(disk_node)
    our_fields = {k for k in all_keys if upd_node.get(k, sentinel) != base_node.get(k, sentinel)}
    disk_fields = {k for k in all_keys if disk_node.get(k, sentinel) != base_node.get(k, sentinel)}
    overlap = sorted(our_fields & disk_fields)
    if overlap:
        raise ConcurrentModificationError(
            f"Conflict updating node {node_id!r} in {path_name}: fields {overlap} "
            f"changed concurrently (base rev {base_rev}, disk rev {disk_rev})."
        )
    merged_node = copy.deepcopy(disk_node)
    for field in our_fields:
        if field in upd_node:
            merged_node[field] = copy.deepcopy(upd_node[field])
        else:
            merged_node.pop(field, None)
    return merged_node


def save_mastery_with_merge(
    path: Path,
    base_mastery: dict[str, Any],
    updated_mastery: dict[str, Any],
    *,
    before_write: Callable[[], None] | None = None,
    use_lock: bool = True,
) -> dict[str, Any]:
    """Save mastery.json under lock with optimistic revision check and node/field-level merge."""
    lock_ctx: contextlib.AbstractContextManager[Any] = (
        file_lock(path) if use_lock else contextlib.nullcontext()
    )
    with lock_ctx:
        base_rev = get_revision(base_mastery)
        disk_rev = base_rev
        if path.is_file():
            disk_mastery = load_json_object(path, "mastery")
            if not isinstance(disk_mastery.get("nodes"), dict):
                raise ValueError(f"Mastery ({path}) field 'nodes' must be an object.")
            disk_rev = get_revision(disk_mastery)
            base_nodes = base_mastery.get("nodes", {})
            upd_nodes = updated_mastery.get("nodes", {})
            disk_nodes = disk_mastery.get("nodes", {})

            if disk_rev == base_rev and disk_nodes == base_nodes:
                merged = copy.deepcopy(updated_mastery)
            else:
                merged = copy.deepcopy(disk_mastery)
                merged_nodes = merged["nodes"]
                sentinel = object()
                all_node_ids = set(base_nodes) | set(upd_nodes) | set(disk_nodes)
                for nid in all_node_ids:
                    base_val = base_nodes.get(nid, sentinel)
                    upd_val = upd_nodes.get(nid, sentinel)
                    if upd_val == base_val:
                        continue
                    disk_val = disk_nodes.get(nid, sentinel)
                    if disk_val == base_val:
                        if upd_val is sentinel:
                            merged_nodes.pop(nid, None)
                        else:
                            merged_nodes[nid] = copy.deepcopy(upd_val)
                    elif (
                        isinstance(base_val, dict)
                        and isinstance(upd_val, dict)
                        and isinstance(disk_val, dict)
                    ):
                        merged_nodes[nid] = _merge_node_dict(
                            nid,
                            base_val,
                            upd_val,
                            disk_val,
                            path_name=path.name,
                            base_rev=base_rev,
                            disk_rev=disk_rev,
                        )
                    else:
                        raise ConcurrentModificationError(
                            f"Conflict updating node {nid!r} in {path.name} "
                            f"(base rev {base_rev}, disk rev {disk_rev})."
                        )
        else:
            merged = copy.deepcopy(updated_mastery)

        if before_write is not None:
            before_write()

        merged["revision"] = disk_rev + 1
        save_json_object(path, merged, use_lock=False)
        updated_mastery.clear()
        updated_mastery.update(merged)
        return merged


def save_cards_with_merge(
    path: Path,
    base_cards_data: dict[str, Any],
    updated_cards_data: dict[str, Any],
) -> dict[str, Any]:
    """Save cards.json under lock with optimistic revision check and per-card merge."""
    with file_lock(path):
        base_rev = get_revision(base_cards_data)
        disk_rev = base_rev
        if path.is_file():
            disk_cards_data = load_json_object(path, "cards")
            disk_cards = disk_cards_data.get("cards")
            if not isinstance(disk_cards, list):
                raise ValueError(f"Cards ({path}) field 'cards' must be a list.")
            disk_rev = get_revision(disk_cards_data)
            base_cards = base_cards_data.get("cards", [])
            upd_cards = updated_cards_data.get("cards", [])

            if disk_rev == base_rev and disk_cards == base_cards:
                merged = copy.deepcopy(updated_cards_data)
            else:
                base_by_id = {str(c.get("id")): c for c in base_cards if isinstance(c, dict) and c.get("id") is not None}
                upd_by_id = {str(c.get("id")): c for c in upd_cards if isinstance(c, dict) and c.get("id") is not None}
                disk_by_id = {str(c.get("id")): c for c in disk_cards if isinstance(c, dict) and c.get("id") is not None}

                merged = copy.deepcopy(disk_cards_data)
                merged_list: list[dict[str, Any]] = merged["cards"]
                pos_by_id = {
                    str(c.get("id")): idx
                    for idx, c in enumerate(merged_list)
                    if isinstance(c, dict) and c.get("id") is not None
                }

                # Handle modified and deleted existing cards.
                for cid, base_card in base_by_id.items():
                    if cid not in upd_by_id:
                        if cid in disk_by_id:
                            if disk_by_id[cid] != base_card:
                                raise ConcurrentModificationError(
                                    f"Conflict deleting card {cid!r} in {path.name}: modified concurrently."
                                )
                            merged_list[:] = [
                                item for item in merged_list if str(item.get("id")) != cid
                            ]
                            pos_by_id = {
                                str(c.get("id")): idx
                                for idx, c in enumerate(merged_list)
                                if isinstance(c, dict) and c.get("id") is not None
                            }
                    elif upd_by_id[cid] != base_card:
                        if cid not in disk_by_id or disk_by_id[cid] != base_card:
                            raise ConcurrentModificationError(
                                f"Conflict updating card {cid!r} in {path.name}: changed concurrently "
                                f"(base rev {base_rev}, disk rev {disk_rev})."
                            )
                        merged_list[pos_by_id[cid]] = copy.deepcopy(upd_by_id[cid])

                # Handle newly added cards.
                for cid, upd_card in upd_by_id.items():
                    if cid in base_by_id:
                        continue
                    if cid in disk_by_id:
                        raise ConcurrentModificationError(
                            f"Conflict adding card {cid!r} in {path.name}: id already exists on disk."
                        )
                    merged_list.append(copy.deepcopy(upd_card))
        else:
            merged = copy.deepcopy(updated_cards_data)

        merged["revision"] = disk_rev + 1
        save_json_object(path, merged, use_lock=False)
        updated_cards_data.clear()
        updated_cards_data.update(merged)
        return merged


def save_errors_with_merge(
    path: Path,
    base_errors_data: dict[str, Any],
    updated_errors_data: dict[str, Any],
) -> dict[str, Any]:
    """Save errors.json under lock, preserving concurrently appended errors."""
    with file_lock(path):
        base_rev = get_revision(base_errors_data)
        disk_rev = base_rev
        if path.is_file():
            disk_errors_data = load_json_object(path, "errors")
            disk_errors = disk_errors_data.get("errors")
            if not isinstance(disk_errors, list):
                raise ValueError(f"Errors ({path}) field 'errors' must be a list.")
            disk_rev = get_revision(disk_errors_data)
            base_errors = base_errors_data.get("errors", [])
            upd_errors = updated_errors_data.get("errors", [])

            if disk_rev == base_rev and disk_errors == base_errors:
                merged = copy.deepcopy(updated_errors_data)
            else:
                base_ids = {str(e.get("id")) for e in base_errors if isinstance(e, dict) and e.get("id")}
                disk_ids = {str(e.get("id")) for e in disk_errors if isinstance(e, dict) and e.get("id")}
                merged = copy.deepcopy(disk_errors_data)
                for err in upd_errors:
                    if not isinstance(err, dict):
                        continue
                    eid = str(err.get("id", ""))
                    if eid and eid not in base_ids:
                        if eid in disk_ids:
                            raise ConcurrentModificationError(
                                f"Conflict adding error {eid!r} in {path.name}: id already exists."
                            )
                        merged["errors"].append(copy.deepcopy(err))
                        disk_ids.add(eid)
        else:
            merged = copy.deepcopy(updated_errors_data)

        merged["revision"] = disk_rev + 1
        save_json_object(path, merged, use_lock=False)
        updated_errors_data.clear()
        updated_errors_data.update(merged)
        return merged


def _list_mastery_backups(backups_dir: Path) -> list[Path]:
    if not backups_dir.is_dir() or backups_dir.is_symlink():
        return []
    return sorted(
        entry
        for entry in backups_dir.glob("mastery-*.json")
        if not entry.is_symlink() and entry.is_file()
    )


def _rotate_mastery_backups(backups_dir: Path, max_backups: int) -> None:
    if max_backups < 1:
        return
    snapshots = _list_mastery_backups(backups_dir)
    excess = len(snapshots) - max_backups
    for old_path in snapshots[: max(0, excess)]:
        try:
            old_path.unlink()
        except OSError:
            pass


def snapshot_goal_mastery(
    paths: TrackerPaths,
    goal_id: str,
    *,
    max_backups: int = MASTERY_BACKUP_RETENTION,
) -> Path | None:
    """Save a timestamped snapshot of mastery.json in state/goals/<goal_id>/.backups/ with rotation."""
    clean_goal_id = validate_goal_id(goal_id)
    mastery_path = paths.mastery_path(clean_goal_id)
    if not mastery_path.is_file():
        return None
    backups_dir = paths.backups_dir(clean_goal_id)
    if backups_dir.is_symlink():
        raise ValueError(f"Refusing to write into symlinked backups directory: {backups_dir}")
    backups_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    target = backups_dir / f"mastery-{stamp}.json"
    counter = 1
    while target.exists():
        target = backups_dir / f"mastery-{stamp}-{counter:02d}.json"
        counter += 1

    raw_bytes = mastery_path.read_bytes()
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=backups_dir,
            prefix=".mastery-snap.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(raw_bytes)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        atomic_replace_with_retry(temp_path, target)
    except OSError as exc:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise OSError(f"Failed to create mastery snapshot {target}: {exc}") from exc

    _rotate_mastery_backups(backups_dir, max_backups)
    return target


def undo_goal_mastery(
    paths: TrackerPaths,
    goal_id: str,
    *,
    steps: int = 1,
    max_backups: int = MASTERY_BACKUP_RETENTION,
) -> UndoResult:
    """Restore mastery.json from the N-th newest backup while snapshotting the current state first."""
    clean_goal_id = validate_goal_id(goal_id)
    if isinstance(steps, bool) or not isinstance(steps, int) or steps < 1:
        raise ValueError(f"Argument --steps must be a positive integer, got {steps!r}.")

    mastery_path = paths.mastery_path(clean_goal_id)
    backups_dir = paths.backups_dir(clean_goal_id)
    with file_lock(mastery_path):
        snapshots = _list_mastery_backups(backups_dir)
        if len(snapshots) < steps:
            raise ValueError(
                f"Cannot undo {steps} step(s) for goal {clean_goal_id!r}: "
                f"only {len(snapshots)} backup(s) available in {backups_dir}."
            )
        target_snapshot = snapshots[-steps]
        restored = load_json_object(target_snapshot, "mastery backup")
        if restored.get("goal_id") != clean_goal_id:
            raise ValueError(
                f"Backup goal_id mismatch: expected {clean_goal_id!r}, got {restored.get('goal_id')!r}."
            )
        if not isinstance(restored.get("nodes"), dict):
            raise ValueError(f"Backup ({target_snapshot}) field 'nodes' must be an object.")

        prev_rev = 0
        if mastery_path.is_file():
            prev_rev = get_revision(load_json_object(mastery_path, "mastery"))
        safety_snapshot = snapshot_goal_mastery(paths, clean_goal_id, max_backups=max_backups)
        new_rev = max(prev_rev, get_revision(restored)) + 1
        restored["revision"] = new_rev
        save_json_object(mastery_path, restored, use_lock=False)

    return UndoResult(
        goal_id=clean_goal_id,
        steps=steps,
        restored_from=target_snapshot,
        safety_snapshot=safety_snapshot,
        previous_revision=prev_rev,
        new_revision=new_rev,
    )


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


DEFAULT_DAILY_REVIEW_LIMIT = 60


def get_goal_exam_date(profile: dict[str, Any], goal_id: str) -> str | None:
    """Read exam_date for goal_id, falling back to legacy deadline when absent."""
    goals_map = profile.get("goals")
    if isinstance(goals_map, dict):
        entry = goals_map.get(goal_id)
        if not isinstance(entry, dict):
            return None
        raw_exam = entry.get("exam_date")
        if raw_exam is not None:
            return parse_iso_date(raw_exam, f"goals.{goal_id}.exam_date").isoformat()
    return get_goal_deadline(profile, goal_id)


def get_goal_daily_review_limit(profile: dict[str, Any], goal_id: str) -> int:
    """Read optional daily_review_limit for goal_id (default 60)."""
    goals_map = profile.get("goals")
    if isinstance(goals_map, dict):
        entry = goals_map.get(goal_id)
        if isinstance(entry, dict) and entry.get("daily_review_limit") is not None:
            raw_limit = entry["daily_review_limit"]
            if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 1:
                raise ValueError(
                    f"Field 'goals.{goal_id}.daily_review_limit' must be a positive integer, got {raw_limit!r}."
                )
            return raw_limit
    return DEFAULT_DAILY_REVIEW_LIMIT


def get_goal_exam_config(profile: dict[str, Any], goal_id: str) -> dict[str, Any]:
    """Return normalized exam scheduling configuration for a goal."""
    exam_date = get_goal_exam_date(profile, goal_id)
    return {
        "exam_date": exam_date,
        "deadline": exam_date,
        "daily_review_limit": get_goal_daily_review_limit(profile, goal_id),
        "desired_retention": get_desired_retention(profile, goal_id),
    }


_CONFIG_UNSET: Any = object()


def update_goal_exam_config(
    paths: TrackerPaths,
    goal_id: str,
    *,
    exam_date: Any = _CONFIG_UNSET,
    daily_review_limit: Any = _CONFIG_UNSET,
    desired_retention: Any = _CONFIG_UNSET,
) -> dict[str, Any]:
    """Atomically update exam_date/deadline, daily_review_limit, and desired_retention in profile.json."""
    clean_id = validate_goal_id(goal_id)
    if (
        exam_date is _CONFIG_UNSET
        and daily_review_limit is _CONFIG_UNSET
        and desired_retention is _CONFIG_UNSET
    ):
        raise ValueError("No exam config updates specified.")

    with file_lock(paths.profile_path):
        profile = load_profile(paths)
        goals_map = profile.get("goals")
        if not isinstance(goals_map, dict):
            goals_map = {}
            profile["goals"] = goals_map
        entry = goals_map.get(clean_id)
        if not isinstance(entry, dict):
            entry = {
                "deadline": None,
                "desired_retention": get_desired_retention(profile),
                "why": None,
            }
            goals_map[clean_id] = entry

        if exam_date is not _CONFIG_UNSET:
            if exam_date is None or (isinstance(exam_date, str) and exam_date.strip().lower() in ("", "none", "null")):
                entry["exam_date"] = None
                entry["deadline"] = None
            else:
                normalized_date = parse_iso_date(exam_date, "exam_date").isoformat()
                entry["exam_date"] = normalized_date
                entry["deadline"] = normalized_date

        if daily_review_limit is not _CONFIG_UNSET:
            if isinstance(daily_review_limit, bool) or not isinstance(daily_review_limit, int) or not (1 <= daily_review_limit <= 500):
                raise ValueError(
                    f"daily_review_limit must be an integer in 1..500, got {daily_review_limit!r}."
                )
            entry["daily_review_limit"] = daily_review_limit

        if desired_retention is not _CONFIG_UNSET:
            entry["desired_retention"] = _validate_retention(desired_retention, "desired_retention")

        save_json_object(paths.profile_path, profile, use_lock=False)
        return get_goal_exam_config(profile, clean_id)


_storage_logger = logging.getLogger("tracking.storage")


def append_review_log_events(
    log_path: Path,
    events: Sequence[Mapping[str, Any]],
    *,
    lock_target: Path | None = None,
) -> int:
    """Append JSON event lines strictly append-only to review_log.jsonl under optional lock."""
    if not events:
        return 0
    lock_ctx: contextlib.AbstractContextManager[Any] = (
        file_lock(lock_target) if lock_target is not None else contextlib.nullcontext()
    )
    with lock_ctx:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            f"{json.dumps(dict(ev), ensure_ascii=False, separators=(',', ':'))}\n"
            for ev in events
        ]
        with log_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.writelines(lines)
            handle.flush()
            os.fsync(handle.fileno())
    return len(lines)


def read_review_log_events(log_path: Path) -> list[dict[str, Any]]:
    """Read valid JSON object records from review_log.jsonl (returns [] if missing)."""
    if not log_path.is_file():
        return []
    events: list[dict[str, Any]] = []
    try:
        raw_text = log_path.read_text(encoding="utf-8")
    except OSError as exc:
        _storage_logger.warning("Failed to read review log %s: %s", log_path, exc)
        return []
    for line_no, raw_line in enumerate(raw_text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError as exc:
            _storage_logger.warning("Skipping malformed line %d in %s: %s", line_no, log_path, exc)
            continue
        if isinstance(parsed, dict):
            events.append(parsed)
    return events
