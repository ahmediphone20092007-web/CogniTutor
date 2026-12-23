"""Safe backup, restore, and goal-deletion operations for CogniTutor state."""

from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from tracking.config import TrackerPaths, validate_goal_id
from tracking.storage import list_goal_ids, load_profile, save_json_object

BACKUP_PREFIX = "cognitutor-backup"
ALLOWED_ARCHIVE_ROOTS = ("state", "goals")
EXCLUDED_SUFFIXES = (".bak", ".tmp", ".lock", ".pyc", ".pyo", ".part")
EXCLUDED_NAMES = (".gitkeep", ".ds_store", "thumbs.db")
MAX_RESTORE_FILES = 10_000
MAX_RESTORE_UNCOMPRESSED_BYTES = 512 * 1024 * 1024

_SPLIT_PATH_PATTERN = re.compile(r"[/\\]")
_SYMLINK_MODE_MASK = 0o170000


@dataclass(frozen=True)
class BackupResult:
    """Summary of a created backup zip archive."""

    archive_path: Path
    files_count: int
    total_bytes: int
    included_files: list[str]


@dataclass(frozen=True)
class RestoreResult:
    """Summary of a restored backup zip archive."""

    archive_path: Path
    files_count: int
    restored_files: list[str]
    pre_restore_backup: Path | None


@dataclass(frozen=True)
class DeleteGoalResult:
    """Summary (or dry-run plan) for deleting a goal."""

    goal_id: str
    dry_run: bool
    deleted: bool
    removed_from_profile: bool
    was_active: bool
    previous_active_goal: str | None
    next_active_goal: str | None
    removed_paths: list[str]


def _should_exclude_file(root_name: str, file_path: Path) -> bool:
    name_lower = file_path.name.lower()
    if name_lower in EXCLUDED_NAMES:
        return True
    if file_path.suffix.lower() in EXCLUDED_SUFFIXES:
        return True
    if name_lower.startswith(".") and name_lower.endswith(".tmp"):
        return True
    if root_name == "state" and file_path.suffix.lower() == ".html":
        return True
    return False


def _collect_workspace_data_files(
    paths: TrackerPaths,
    *,
    exclude_path: Path | None = None,
) -> list[tuple[str, Path]]:
    """Collect restorable regular files inside state/ and goals/ excluding transient artifacts."""
    excluded_resolved = exclude_path.resolve() if exclude_path is not None else None
    root_dirs = (("state", paths.state_dir), ("goals", paths.goals_dir))
    collected: list[tuple[str, Path]] = []

    for root_name, base_dir in root_dirs:
        if not base_dir.is_dir() or base_dir.is_symlink():
            continue
        base_resolved = base_dir.resolve()
        for dirpath, dirnames, filenames in os.walk(base_dir, followlinks=False):
            current_dir = Path(dirpath)
            dirnames[:] = sorted(
                d
                for d in dirnames
                if d not in ("__pycache__", ".backups") and not (current_dir / d).is_symlink()
            )
            for filename in sorted(filenames):
                file_path = current_dir / filename
                if file_path.is_symlink() or not file_path.is_file():
                    continue
                if _should_exclude_file(root_name, file_path):
                    continue
                file_resolved = file_path.resolve()
                if excluded_resolved is not None and file_resolved == excluded_resolved:
                    continue
                rel_posix = file_resolved.relative_to(base_resolved).as_posix()
                collected.append((f"{root_name}/{rel_posix}", file_path))

    collected.sort(key=lambda item: item[0])
    return collected


def _unique_backup_path(directory: Path, stem_prefix: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = directory / f"{stem_prefix}-{stamp}.zip"
    if not candidate.exists():
        return candidate
    suffix = 2
    while True:
        numbered = directory / f"{stem_prefix}-{stamp}-{suffix}.zip"
        if not numbered.exists():
            return numbered
        suffix += 1


def create_backup(
    paths: TrackerPaths,
    output_path: Path | None = None,
    *,
    stem_prefix: str = BACKUP_PREFIX,
) -> BackupResult:
    """Create an atomic zip backup containing state/ and goals/ data files."""
    target = (
        output_path.expanduser().resolve()
        if output_path is not None
        else _unique_backup_path(paths.root, stem_prefix).resolve()
    )
    if target.exists() and target.is_dir():
        raise ValueError(f"Backup output path is a directory, expected a file: {target}")

    entries = _collect_workspace_data_files(paths, exclude_path=target)
    if not entries:
        raise ValueError("Nothing to back up: state/ and goals/ contain no data files.")

    temp_path: Path | None = None
    total_bytes = 0
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)

        with zipfile.ZipFile(temp_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
            for arc_name, file_path in entries:
                archive.write(file_path, arcname=arc_name)
                total_bytes += int(file_path.stat().st_size)

        os.replace(temp_path, target)
    except OSError as exc:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise OSError(f"Failed to create backup archive {target}: {exc}") from exc

    return BackupResult(
        archive_path=target,
        files_count=len(entries),
        total_bytes=total_bytes,
        included_files=[arc_name for arc_name, _path in entries],
    )


def _validate_zip_member(
    info: zipfile.ZipInfo,
    root_resolved: Path,
    allowed_roots: dict[str, Path],
) -> tuple[str, Path] | None:
    """Validate one ZipInfo against zip-slip, symlinks, and root allowlist."""
    mode = (info.external_attr >> 16) & _SYMLINK_MODE_MASK
    if stat.S_ISLNK(mode):
        raise ValueError(f"Unsafe symlink entry in backup archive: {info.filename!r}")

    raw_name = info.filename
    if not raw_name or "\x00" in raw_name:
        raise ValueError(f"Invalid entry path in backup archive: {raw_name!r}")
    if raw_name.startswith("/") or raw_name.startswith("\\"):
        raise ValueError(f"Absolute path not allowed in backup archive: {raw_name!r}")

    parts = _SPLIT_PATH_PATTERN.split(raw_name)
    is_dir = info.is_dir() or raw_name.endswith("/") or raw_name.endswith("\\")
    if is_dir and parts and parts[-1] == "":
        parts.pop()

    if not parts:
        raise ValueError(f"Empty path entry in backup archive: {raw_name!r}")

    for part in parts:
        if part in ("", ".", "..") or ":" in part:
            raise ValueError(f"Unsafe path segment in backup archive: {raw_name!r}")

    top_dir = parts[0]
    if top_dir not in allowed_roots:
        raise ValueError(
            f"Archive entry outside allowed directories {ALLOWED_ARCHIVE_ROOTS}: {raw_name!r}"
        )

    allowed_base = allowed_roots[top_dir]
    resolved_target = (root_resolved / Path(*parts)).resolve()
    try:
        resolved_target.relative_to(allowed_base)
    except ValueError as exc:
        raise ValueError(f"Archive entry escapes workspace boundary: {raw_name!r}") from exc

    if is_dir:
        return None
    if len(parts) < 2:
        raise ValueError(f"Archive entry must point to a file inside {top_dir}/: {raw_name!r}")

    return ("/".join(parts), resolved_target)


def _clear_dir_preserving_gitkeep(directory: Path) -> None:
    """Remove all non-.gitkeep files and empty subdirectories without following symlinks."""
    if not directory.is_dir():
        return
    if directory.is_symlink():
        raise ValueError(f"Refusing to clear symlink directory: {directory}")

    for dirpath, dirnames, filenames in os.walk(directory, topdown=False, followlinks=False):
        current_dir = Path(dirpath)
        for filename in filenames:
            if filename.lower() == ".gitkeep":
                continue
            target = current_dir / filename
            if target.is_symlink() or target.is_file():
                target.unlink()
        for dirname in dirnames:
            subdir = current_dir / dirname
            if subdir.is_symlink():
                raise ValueError(f"Refusing to remove symlink directory: {subdir}")
            if subdir.is_dir() and not any(subdir.iterdir()):
                subdir.rmdir()


def _stage_zip_entries(
    archive: zipfile.ZipFile,
    validated: list[tuple[zipfile.ZipInfo, str]],
    stage_root: Path,
) -> None:
    """Extract validated zip members safely via streaming copy and enforce byte caps."""
    total_written = 0
    for info, norm_rel in validated:
        dest = stage_root / Path(*norm_rel.split("/"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info, "r") as src, dest.open("wb") as dst:
            while True:
                chunk = src.read(65_536)
                if not chunk:
                    break
                total_written += len(chunk)
                if total_written > MAX_RESTORE_UNCOMPRESSED_BYTES:
                    raise ValueError("Backup archive exceeds maximum allowed uncompressed size.")
                dst.write(chunk)


def restore_backup(
    paths: TrackerPaths,
    archive_path: Path,
    *,
    force: bool = False,
) -> RestoreResult:
    """Validate and restore state/ and goals/ from a zip archive with zip-slip protection."""
    archive_file = archive_path.expanduser().resolve()
    if not archive_file.is_file():
        raise FileNotFoundError(f"Backup archive not found: {archive_file}")

    root_resolved = paths.root.resolve()
    allowed_roots = {
        "state": paths.state_dir.resolve(),
        "goals": paths.goals_dir.resolve(),
    }

    try:
        archive = zipfile.ZipFile(archive_file, mode="r")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Invalid zip backup archive ({archive_file}): {exc}") from exc

    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_RESTORE_FILES:
            raise ValueError(
                f"Backup archive has too many entries ({len(infos)} > {MAX_RESTORE_FILES})."
            )

        validated: list[tuple[zipfile.ZipInfo, str]] = []
        seen_names: set[str] = set()
        declared_bytes = 0
        for info in infos:
            checked = _validate_zip_member(info, root_resolved, allowed_roots)
            if checked is None:
                continue
            norm_rel, _resolved_target = checked
            if norm_rel in seen_names:
                raise ValueError(f"Duplicate entry in backup archive: {norm_rel!r}")
            seen_names.add(norm_rel)
            declared_bytes += int(info.file_size)
            if declared_bytes > MAX_RESTORE_UNCOMPRESSED_BYTES:
                raise ValueError("Backup archive exceeds maximum allowed uncompressed size.")
            validated.append((info, norm_rel))

        if not validated:
            raise ValueError("Backup archive contains no restorable files under state/ or goals/.")

        existing_files = _collect_workspace_data_files(paths)
        if existing_files and not force:
            raise ValueError(
                "Existing data found in state/ or goals/. "
                "Re-run with --force to overwrite (a pre-restore backup will be created automatically)."
            )

        pre_restore_backup: Path | None = None
        paths.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=paths.root, prefix=".cogni-restore-") as stage_dir_str:
            stage_root = Path(stage_dir_str)
            _stage_zip_entries(archive, validated, stage_root)

            if existing_files:
                safety_result = create_backup(paths, stem_prefix=f"{BACKUP_PREFIX}-pre-restore")
                pre_restore_backup = safety_result.archive_path

            _clear_dir_preserving_gitkeep(paths.state_dir)
            _clear_dir_preserving_gitkeep(paths.goals_dir)

            for _info, norm_rel in validated:
                rel_parts = norm_rel.split("/")
                src_path = stage_root / Path(*rel_parts)
                dst_path = root_resolved / Path(*rel_parts)
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(src_path, dst_path)

    restored_names = sorted(norm_rel for _info, norm_rel in validated)
    return RestoreResult(
        archive_path=archive_file,
        files_count=len(restored_names),
        restored_files=restored_names,
        pre_restore_backup=pre_restore_backup,
    )


def _pick_next_active_goal(
    paths: TrackerPaths,
    profile: dict[str, Any],
    deleted_goal_id: str,
) -> str | None:
    remaining = [gid for gid in list_goal_ids(paths, profile) if gid != deleted_goal_id]
    if not remaining:
        return None
    for gid in remaining:
        if paths.roadmap_path(gid).is_file() and paths.mastery_path(gid).is_file():
            return gid
    return remaining[0]


def delete_goal(
    paths: TrackerPaths,
    goal_id: str,
    *,
    confirm: bool = False,
) -> DeleteGoalResult:
    """Preview or permanently delete a goal from profile.json, goals/, and state/goals/."""
    clean_id = validate_goal_id(goal_id)
    goal_dir = paths.goal_dir(clean_id)
    goal_state_dir = paths.goal_state_dir(clean_id)

    profile: dict[str, Any] | None = load_profile(paths) if paths.profile_path.is_file() else None
    goals_map = (
        profile.get("goals")
        if isinstance(profile, dict) and isinstance(profile.get("goals"), dict)
        else {}
    )
    in_profile = clean_id in goals_map

    previous_active: str | None = None
    if isinstance(profile, dict):
        raw_active = profile.get("active_goal")
        if isinstance(raw_active, str) and raw_active.strip():
            previous_active = raw_active.strip()

    was_active = previous_active == clean_id
    has_goal_dir = goal_dir.exists() or goal_dir.is_symlink()
    has_state_dir = goal_state_dir.exists() or goal_state_dir.is_symlink()

    if not any((in_profile, was_active, has_goal_dir, has_state_dir)):
        raise FileNotFoundError(
            f"Goal {clean_id!r} not found in state/profile.json, goals/, or state/goals/."
        )

    removed_paths: list[str] = []
    if has_goal_dir:
        removed_paths.append(f"goals/{clean_id}")
    if has_state_dir:
        removed_paths.append(f"state/goals/{clean_id}")

    next_active = (
        _pick_next_active_goal(paths, profile, clean_id)
        if was_active and profile is not None
        else previous_active
    )

    if not confirm:
        return DeleteGoalResult(
            goal_id=clean_id,
            dry_run=True,
            deleted=False,
            removed_from_profile=in_profile or was_active,
            was_active=was_active,
            previous_active_goal=previous_active,
            next_active_goal=next_active,
            removed_paths=removed_paths,
        )

    for target_dir in (goal_dir, goal_state_dir):
        if target_dir.is_symlink():
            raise ValueError(f"Refusing to delete symlink path: {target_dir}")
    for target_dir in (goal_dir, goal_state_dir):
        if target_dir.exists():
            shutil.rmtree(target_dir)

    if profile is not None and (in_profile or was_active):
        if isinstance(profile.get("goals"), dict):
            profile["goals"].pop(clean_id, None)
        if was_active:
            profile["active_goal"] = next_active
        save_json_object(paths.profile_path, profile)

    return DeleteGoalResult(
        goal_id=clean_id,
        dry_run=False,
        deleted=True,
        removed_from_profile=in_profile or was_active,
        was_active=was_active,
        previous_active_goal=previous_active,
        next_active_goal=next_active,
        removed_paths=removed_paths,
    )
