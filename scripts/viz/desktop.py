"""Native pywebview desktop window, Windows dark titlebar helper, and JS API bridge."""

from __future__ import annotations

import base64
import copy
import ctypes
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from fire_engine import (
    execute_card_review_with_fire,
    run_card_review_transaction,
    run_undo_last_review_transaction,
    undo_last_review_in_memory,
)
from fsrs_exam import build_daily_plan, study_today
from obsidian_export import (
    build_obsidian_open_uri,
    default_obsidian_export_dir,
    export_goal_data_to_obsidian,
    export_goal_to_obsidian,
    validate_export_dir,
)
from tracking.config import VALID_RATINGS, TrackerPaths, parse_iso_date, validate_goal_id
from tracking.mutations import apply_node_update, delete_card_record, update_card_record
from tracking.queries import collect_due_cards
from tracking.storage import (
    get_desired_retention,
    get_goal_exam_config,
    load_cards,
    load_errors,
    load_mastery,
    load_profile,
    load_roadmap,
    save_cards_with_merge,
    save_json_object,
    save_mastery_with_merge,
    update_goal_exam_config,
)
from viz.data_builder import (
    build_dashboard_payload,
    build_demo_payload_from_state,
    build_demo_workspace_state,
)
from viz.renderer import render_dashboard_html

logger = logging.getLogger("desktop")


class DesktopLaunchError(RuntimeError):
    """Raised when the native pywebview window cannot be imported or started."""


def is_frameless_platform() -> bool:
    """Use custom frameless chrome only on Windows; keep native frames on macOS/Linux."""
    return sys.platform == "win32"

WINDOW_TITLE = "CogniTutor"
WINDOW_WIDTH = 1240
WINDOW_HEIGHT = 780
WINDOW_MIN_SIZE = (920, 600)
WINDOW_BG_COLOR = "#0e1013"
APP_ICON_PATH = Path(__file__).resolve().with_name("cognitutor.ico")
_WINDOWS_APP_USER_MODEL_ID = "CogniTutor.Desktop"
MISSING_PYWEBVIEW_HINT = (
    "Desktop window requires 'pywebview'. Install it with: "
    "pip install -r requirements.txt (or pass --html for static offline HTML)."
)

_GOAL_STATE_FILES = ("mastery.json", "cards.json", "errors.json", "review_log.jsonl")
ALLOWED_SOURCE_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".md",
        ".txt",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".svg",
        ".html",
        ".htm",
        ".csv",
        ".json",
        ".py",
        ".ts",
        ".tsx",
        ".css",
        ".yaml",
        ".yml",
        ".toml",
        ".docx",
        ".xlsx",
        ".pptx",
        ".epub",
        ".djvu",
        ".tex",
        ".rtf",
        ".odt",
    }
)
MAX_NODE_NOTES_LENGTH = 100_000
ALLOWED_IMAGE_MIMES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}
MAX_INLINE_IMAGE_BYTES = 5 * 1024 * 1024
_REL_PATH_SPLIT_RE = re.compile(r"[/\\]")


def read_safe_image_data_uri(
    paths: TrackerPaths,
    goal_id: str,
    rel_path: str,
    max_bytes: int = MAX_INLINE_IMAGE_BYTES,
) -> str:
    """Validate and encode a local image inside sources/ or goals/<goal_id>/ as a data URI."""
    resolved = resolve_safe_source_path(paths, goal_id, rel_path)
    mime = ALLOWED_IMAGE_MIMES.get(resolved.suffix.lower())
    if mime is None:
        raise ValueError(f"Unsupported image extension {resolved.suffix!r}: {rel_path!r}")
    size = resolved.stat().st_size
    if size > max_bytes:
        raise ValueError(f"Image exceeds size limit ({size} > {max_bytes} bytes): {rel_path!r}")
    encoded = base64.b64encode(resolved.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def resolve_safe_source_path(paths: TrackerPaths, goal_id: str, rel_path: str) -> Path:
    """Resolve a user source path strictly inside sources/ or goals/<goal_id>/."""
    clean_goal_id = validate_goal_id(goal_id)
    if not isinstance(rel_path, str):
        raise ValueError(f"Invalid source path: {rel_path!r}")
    cleaned = rel_path.strip()
    if not cleaned or "\x00" in cleaned:
        raise ValueError(f"Invalid source path: {rel_path!r}")
    if cleaned.startswith("/") or cleaned.startswith("\\") or ":" in cleaned:
        raise ValueError(f"Absolute or drive-qualified source path is forbidden: {rel_path!r}")
    if Path(cleaned).is_absolute():
        raise ValueError(f"Absolute source path is forbidden: {rel_path!r}")

    parts = _REL_PATH_SPLIT_RE.split(cleaned)
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Unsafe path segment in source path: {rel_path!r}")

    root_resolved = paths.root.resolve()
    sources_root = (root_resolved / "sources").resolve()
    goal_root = paths.goal_dir(clean_goal_id).resolve()

    candidates: list[tuple[Path, Path]]
    if parts[0] == "sources":
        if len(parts) < 2:
            raise ValueError(f"Source path must point to a file inside sources/: {rel_path!r}")
        candidates = [(sources_root, root_resolved.joinpath(*parts))]
    elif parts[0] == "goals":
        if len(parts) < 3 or parts[1] != clean_goal_id:
            raise ValueError(
                f"Source path inside goals/ must belong to active goal {clean_goal_id!r}: {rel_path!r}"
            )
        candidates = [(goal_root, root_resolved.joinpath(*parts))]
    else:
        user_sources_root = (sources_root / "user").resolve()
        auto_sources_root = (sources_root / "auto").resolve()
        candidates = [
            (user_sources_root, user_sources_root.joinpath(*parts)),
            (auto_sources_root, auto_sources_root.joinpath(*parts)),
            (goal_root, goal_root.joinpath(*parts)),
        ]

    for allowed_base, candidate in candidates:
        if candidate.is_symlink() and not candidate.exists():
            raise ValueError(f"Broken symlink source path is forbidden: {rel_path!r}")
        if not candidate.exists() and not candidate.is_symlink():
            continue
        resolved = candidate.resolve(strict=True)
        try:
            resolved.relative_to(allowed_base)
        except ValueError as exc:
            raise ValueError(f"Source path escapes allowed directory {allowed_base}: {rel_path!r}") from exc
        if not resolved.is_file():
            raise ValueError(f"Source path is not a regular file: {rel_path!r}")
        if resolved.suffix.lower() not in ALLOWED_SOURCE_EXTENSIONS:
            raise ValueError(
                f"Opening files with extension {resolved.suffix!r} is not allowed: {rel_path!r}"
            )
        return resolved

    raise FileNotFoundError(f"Source file not found in sources/ or goals/{clean_goal_id}/: {rel_path!r}")


def _launch_local_file(target_path: Path) -> None:
    """Open a validated local file using the platform's default application."""
    if sys.platform == "win32":
        os.startfile(str(target_path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(
            ["open", str(target_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        subprocess.Popen(
            ["xdg-open", str(target_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _get_obsidian_config_path() -> Path:
    """Return the platform-default path to Obsidian's local vault registry JSON."""
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            return Path(appdata) / "obsidian" / "obsidian.json"
        return Path.home() / "AppData" / "Roaming" / "obsidian" / "obsidian.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "obsidian" / "obsidian.json"
    xdg_config = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base / "obsidian" / "obsidian.json"


def _is_same_or_subpath(child: Path, parent: Path) -> bool:
    child_norm = Path(os.path.normcase(str(child.resolve(strict=False))))
    parent_norm = Path(os.path.normcase(str(parent.resolve(strict=False))))
    try:
        child_norm.relative_to(parent_norm)
        return True
    except ValueError:
        return False


def is_registered_obsidian_vault(target_path: Path, config_path: Path | None = None) -> bool:
    """Return True if target_path matches or lies inside a vault registered in obsidian.json."""
    cfg_path = config_path if config_path is not None else _get_obsidian_config_path()
    if not cfg_path.is_file():
        return False
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    vaults = data.get("vaults")
    if not isinstance(vaults, dict):
        return False

    target_dir = target_path.parent if target_path.is_file() else target_path
    for entry in vaults.values():
        if not isinstance(entry, dict):
            continue
        raw_vault_path = entry.get("path")
        if not isinstance(raw_vault_path, str) or not raw_vault_path.strip():
            continue
        if _is_same_or_subpath(target_dir, Path(raw_vault_path.strip()).expanduser()):
            return True
    return False


def _launch_obsidian_uri(uri: str) -> None:
    """Open a validated obsidian://open?path=... deep link via the OS handler."""
    if not isinstance(uri, str) or not uri.startswith("obsidian://open?path="):
        raise ValueError(f"Unsupported Obsidian URI: {uri!r}")
    if sys.platform == "win32":
        os.startfile(uri)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(
            ["open", uri],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        subprocess.Popen(
            ["xdg-open", uri],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _resolve_saved_export_dir(profile: dict[str, Any], clean_goal_id: str) -> Path | None:
    goals_map = profile.get("goals")
    if not isinstance(goals_map, dict):
        return None
    entry = goals_map.get(clean_goal_id)
    if not isinstance(entry, dict):
        return None
    raw = entry.get("obsidian_export_dir")
    if isinstance(raw, str) and raw.strip():
        return Path(raw.strip())
    return None
_DWMWA_DARK_MODE_ATTRS = (20, 19)
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWCP_DONOTROUND = 1
_DWMWCP_ROUND = 2
_SWP_REFRESH_FRAME = 0x0037  # NOSIZE | NOMOVE | NOZORDER | NOACTIVATE | FRAMECHANGED
_WM_NCLBUTTONDOWN = 0x00A1
_HTCAPTION = 2
_RESIZE_EDGE_HT_CODES: dict[str, int] = {
    "left": 10,
    "right": 11,
    "top": 12,
    "top-left": 13,
    "top-right": 14,
    "bottom": 15,
    "bottom-left": 16,
    "bottom-right": 17,
}


def _dispatch_win32_nclbuttondown(window: Any, ht_code: int) -> bool:
    """Start native Win32 window drag/resize on the WinForms UI thread via BeginInvoke."""
    if sys.platform != "win32":
        return False
    try:
        native = getattr(window, "native", None)
        if native is None or not hasattr(native, "BeginInvoke"):
            return False
        from ctypes import wintypes
        from System import Action

        user32 = ctypes.windll.user32
        user32.ReleaseCapture.argtypes = []
        user32.ReleaseCapture.restype = wintypes.BOOL
        user32.SendMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.SendMessageW.restype = wintypes.LPARAM

        def _perform() -> None:
            hwnd = int(native.Handle.ToInt64())
            # ReleaseCapture must run on the WinForms UI thread that owns the message loop.
            user32.ReleaseCapture()
            user32.SendMessageW(
                wintypes.HWND(hwnd),
                wintypes.UINT(_WM_NCLBUTTONDOWN),
                wintypes.WPARAM(ht_code),
                wintypes.LPARAM(0),
            )

        native.BeginInvoke(Action(_perform))
        return True
    except Exception as exc:
        logger.debug("Skipping Win32 NCLBUTTONDOWN dispatch (ht=%s): %s", ht_code, exc)
        return False


def _stat_file_entry(root: Path, target: Path) -> tuple[str, int, int] | None:
    try:
        stat = target.stat()
    except OSError:
        return None
    if not target.is_file():
        return None
    try:
        rel_posix = target.relative_to(root).as_posix()
    except ValueError:
        rel_posix = target.as_posix()
    return (rel_posix, int(stat.st_mtime_ns), int(stat.st_size))


def compute_workspace_stamp(paths: TrackerPaths) -> str:
    """Return a string fingerprint of state/ and goals/ JSON mtimes and sizes."""
    entries: list[tuple[str, int, int]] = []

    profile_entry = _stat_file_entry(paths.root, paths.profile_path)
    if profile_entry is not None:
        entries.append(profile_entry)

    if paths.goals_dir.is_dir():
        try:
            goal_dirs = sorted(paths.goals_dir.iterdir(), key=lambda item: item.name)
        except OSError:
            goal_dirs = []
        for entry in goal_dirs:
            if not entry.is_dir():
                continue
            roadmap_entry = _stat_file_entry(paths.root, entry / "roadmap.json")
            if roadmap_entry is not None:
                entries.append(roadmap_entry)

    if paths.state_goals_dir.is_dir():
        try:
            state_dirs = sorted(paths.state_goals_dir.iterdir(), key=lambda item: item.name)
        except OSError:
            state_dirs = []
        for entry in state_dirs:
            if not entry.is_dir():
                continue
            for filename in _GOAL_STATE_FILES:
                file_entry = _stat_file_entry(paths.root, entry / filename)
                if file_entry is not None:
                    entries.append(file_entry)

    entries.sort()
    hasher = hashlib.sha256()
    max_mtime_ns = 0
    for rel_posix, mtime_ns, size in entries:
        if mtime_ns > max_mtime_ns:
            max_mtime_ns = mtime_ns
        hasher.update(f"{rel_posix}|{mtime_ns}|{size}\n".encode("utf-8"))

    # String representation avoids IEEE-754 53-bit integer truncation of st_mtime_ns in JS.
    return f"{len(entries)}:{max_mtime_ns}:{hasher.hexdigest()[:16]}"


class DashboardApi:
    """Thread-safe JS API bridge exposed as window.pywebview.api."""

    def __init__(
        self,
        paths: TrackerPaths,
        *,
        explicit_goal: str | None = None,
        today_override: date | None = None,
        demo_mode: bool = False,
        frameless: bool | None = None,
    ) -> None:
        self._paths = paths
        self._demo_mode = bool(demo_mode)
        self._started_in_demo = bool(demo_mode)
        self._frameless = is_frameless_platform() if frameless is None else bool(frameless)
        self._explicit_goal = (
            None
            if self._demo_mode or explicit_goal is None
            else validate_goal_id(explicit_goal)
        )
        self._today_override = today_override
        self._demo_state = build_demo_workspace_state(self._effective_today()) if self._demo_mode else None
        self._demo_revision = 0
        self._lock = threading.Lock()
        self._window: Any = None
        self._is_maximized = False
        self._allowed_export_dirs: set[Path] = set()
        self._demo_export_dir: Path | None = None

    def _attach_window(self, window: Any) -> None:
        self._window = window
        self._is_maximized = False
        if sys.platform != "win32":
            return
        events = getattr(window, "events", None)
        if events is None:
            return

        def _on_maximized() -> None:
            with self._lock:
                self._is_maximized = True
            enable_windows_dark_titlebar(window, rounded_corners=False)

        def _on_restored() -> None:
            with self._lock:
                self._is_maximized = False
            enable_windows_dark_titlebar(window, rounded_corners=True)

        try:
            events.maximized += _on_maximized
            events.restored += _on_restored
        except Exception:
            pass

    def _detect_maximized(self, win: Any) -> bool:
        native = getattr(win, "native", None)
        state = getattr(native, "WindowState", None)
        if state is not None:
            state_str = str(state)
            if state_str == "Maximized":
                return True
            if state_str == "Normal":
                return False
        return self._is_maximized

    def _sync_winforms_max_bounds(self, win: Any, *, maximize: bool) -> None:
        if sys.platform != "win32":
            return
        try:
            native = getattr(win, "native", None)
            if native is None or not hasattr(native, "Invoke"):
                return
            import System.Windows.Forms as WinForms
            from System import Func, Type
            from System.Drawing import Size

            def _apply_bounds() -> None:
                if maximize:
                    work_area = WinForms.Screen.FromControl(native).WorkingArea
                    native.MaximumSize = work_area.Size
                else:
                    native.MaximumSize = Size(0, 0)

            if native.InvokeRequired:
                native.Invoke(Func[Type](_apply_bounds))
            else:
                _apply_bounds()
        except Exception as exc:
            logger.debug("Skipping WinForms max-bounds sync: %s", exc)

    def _effective_today(self) -> date:
        return self._today_override if self._today_override is not None else study_today()

    def _normalize_optional_goal(self, goal_id: str | None) -> str | None:
        if goal_id is None:
            return None
        if not isinstance(goal_id, str):
            raise ValueError(f"Invalid goal_id: {goal_id!r}")
        if not goal_id.strip():
            return None
        return validate_goal_id(goal_id)

    def _build_live_payload(self, selected_goal: str | None = None) -> dict[str, Any]:
        if self._demo_mode:
            assert self._demo_state is not None
            payload = build_demo_payload_from_state(self._demo_state, self._effective_today())
            payload["state_stamp"] = f"demo:{self._demo_revision}"
            payload["desktop_mode"] = True
            payload["frameless"] = self._frameless
            payload["demo_mode"] = True
            payload["can_exit_demo"] = not self._started_in_demo
            return payload

        requested_goal = self._normalize_optional_goal(selected_goal)
        payload = build_dashboard_payload(
            self._paths,
            today=self._effective_today(),
            explicit_goal=self._explicit_goal,
        )
        if self._explicit_goal is None and requested_goal is not None:
            available_ids = [item["goal_id"] for item in payload["goals"]]
            if requested_goal in available_ids:
                payload["selected_goal"] = requested_goal
        payload["state_stamp"] = compute_workspace_stamp(self._paths)
        payload["desktop_mode"] = True
        payload["frameless"] = self._frameless
        payload["demo_mode"] = False
        payload["can_exit_demo"] = False
        return payload

    def get_state_stamp(self) -> dict[str, Any]:
        """Return the current workspace mtime/size fingerprint for lightweight polling."""
        with self._lock:
            if self._demo_mode:
                return {"stamp": f"demo:{self._demo_revision}"}
            return {"stamp": compute_workspace_stamp(self._paths)}

    def get_payload(self, goal_id: str | None = None) -> dict[str, Any]:
        """Reload workspace state from disk and return the updated dashboard payload."""
        with self._lock:
            return self._build_live_payload(selected_goal=goal_id)

    def _load_cards_context(self, clean_goal_id: str) -> tuple[dict[str, Any], float]:
        if self._demo_mode:
            assert self._demo_state is not None
            if clean_goal_id != self._demo_state["goal_id"]:
                raise ValueError(
                    f"Goal {clean_goal_id!r} is outside the active demo scope ({self._demo_state['goal_id']!r})."
                )
            desired_retention = get_desired_retention(self._demo_state["profile"], clean_goal_id)
            return self._demo_state["cards_data"], desired_retention

        if self._explicit_goal is not None and clean_goal_id != self._explicit_goal:
            raise ValueError(
                f"Goal {clean_goal_id!r} is outside the active window scope ({self._explicit_goal!r})."
            )
        profile = load_profile(self._paths)
        desired_retention = get_desired_retention(profile, clean_goal_id)
        return load_cards(self._paths, clean_goal_id), desired_retention

    def _load_mastery_context(self, clean_goal_id: str) -> dict[str, Any]:
        if self._demo_mode:
            assert self._demo_state is not None
            if clean_goal_id != self._demo_state["goal_id"]:
                raise ValueError(
                    f"Goal {clean_goal_id!r} is outside the active demo scope ({self._demo_state['goal_id']!r})."
                )
            return self._demo_state["mastery"]

        if self._explicit_goal is not None and clean_goal_id != self._explicit_goal:
            raise ValueError(
                f"Goal {clean_goal_id!r} is outside the active window scope ({self._explicit_goal!r})."
            )
        return load_mastery(self._paths, clean_goal_id)

    def _find_card_record(self, cards_data: dict[str, Any], clean_goal_id: str, card_id: str) -> dict[str, Any]:
        if not isinstance(card_id, str) or not card_id.strip():
            raise ValueError(f"Invalid card_id: {card_id!r}")
        clean_card_id = card_id.strip()
        matches = [card for card in cards_data["cards"] if card.get("id") == clean_card_id]
        if not matches:
            raise ValueError(f"Card {clean_card_id!r} not found in goal {clean_goal_id!r}.")
        if len(matches) > 1:
            raise ValueError(
                f"Duplicate card id {clean_card_id!r} in state/goals/{clean_goal_id}/cards.json."
            )
        return matches[0]

    def _load_goal_bundle(
        self,
        clean_goal_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        if self._demo_mode:
            assert self._demo_state is not None
            if clean_goal_id != self._demo_state["goal_id"]:
                raise ValueError(
                    f"Goal {clean_goal_id!r} is outside the active demo scope ({self._demo_state['goal_id']!r})."
                )
            return (
                self._demo_state["profile"],
                self._demo_state["roadmap"],
                self._demo_state["mastery"],
                self._demo_state["cards_data"],
                self._demo_state["errors_data"],
            )
        if self._explicit_goal is not None and clean_goal_id != self._explicit_goal:
            raise ValueError(
                f"Goal {clean_goal_id!r} is outside the active window scope ({self._explicit_goal!r})."
            )
        profile = load_profile(self._paths)
        roadmap = load_roadmap(self._paths, clean_goal_id)
        mastery = load_mastery(self._paths, clean_goal_id)
        cards_data = load_cards(self._paths, clean_goal_id)
        errors_data = (
            load_errors(self._paths, clean_goal_id)
            if self._paths.errors_path(clean_goal_id).is_file()
            else {"errors": []}
        )
        return profile, roadmap, mastery, cards_data, errors_data

    def get_daily_plan(self, goal_id: str | None = None) -> dict[str, Any]:
        """Compute a fresh daily FSRS-6 exam plan for the requested or active goal."""
        with self._lock:
            target = self._normalize_optional_goal(goal_id)
            if target is None:
                payload = self._build_live_payload()
                target = payload.get("selected_goal")
            if not target:
                raise ValueError("No active goal available for daily plan.")
            profile, roadmap, mastery, cards_data, errors_data = self._load_goal_bundle(target)
            exam_cfg = get_goal_exam_config(profile, target)
            return build_daily_plan(
                roadmap,
                mastery,
                cards_data,
                exam_cfg,
                today=self._effective_today(),
                errors_data=errors_data,
            )

    def update_exam_config(
        self,
        goal_id: str,
        exam_date: str | None = None,
        daily_review_limit: int | None = None,
        desired_retention: float | None = None,
    ) -> dict[str, Any]:
        """Update exam_date, daily_review_limit, and/or desired_retention atomically."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            if self._demo_mode:
                assert self._demo_state is not None
                if clean_goal_id != self._demo_state["goal_id"]:
                    raise ValueError(
                        f"Goal {clean_goal_id!r} is outside the active demo scope ({self._demo_state['goal_id']!r})."
                    )
                entry = self._demo_state["profile"]["goals"][clean_goal_id]
                if exam_date is not None:
                    if str(exam_date).strip().lower() in ("", "none", "null"):
                        entry["exam_date"] = None
                        entry["deadline"] = None
                    else:
                        norm_date = parse_iso_date(exam_date, "exam_date").isoformat()
                        entry["exam_date"] = norm_date
                        entry["deadline"] = norm_date
                if daily_review_limit is not None:
                    if (
                        isinstance(daily_review_limit, bool)
                        or not isinstance(daily_review_limit, int)
                        or not (1 <= daily_review_limit <= 500)
                    ):
                        raise ValueError(
                            f"daily_review_limit must be an integer in 1..500, got {daily_review_limit!r}."
                        )
                    entry["daily_review_limit"] = daily_review_limit
                if desired_retention is not None:
                    if (
                        isinstance(desired_retention, bool)
                        or not isinstance(desired_retention, (int, float))
                        or not (0.0 < float(desired_retention) <= 0.95)
                    ):
                        raise ValueError(
                            f"desired_retention must be in (0, 0.95], got {desired_retention!r}."
                        )
                    entry["desired_retention"] = float(desired_retention)
                self._demo_revision += 1
                updated_cfg = get_goal_exam_config(self._demo_state["profile"], clean_goal_id)
            else:
                if self._explicit_goal is not None and clean_goal_id != self._explicit_goal:
                    raise ValueError(
                        f"Goal {clean_goal_id!r} is outside the active window scope ({self._explicit_goal!r})."
                    )
                from tracking.storage import _CONFIG_UNSET

                updated_cfg = update_goal_exam_config(
                    self._paths,
                    clean_goal_id,
                    exam_date=_CONFIG_UNSET if exam_date is None else exam_date,
                    daily_review_limit=_CONFIG_UNSET if daily_review_limit is None else daily_review_limit,
                    desired_retention=_CONFIG_UNSET if desired_retention is None else desired_retention,
                )

            payload = self._build_live_payload(selected_goal=clean_goal_id)
            goal_snap = next((g for g in payload.get("goals", []) if g.get("goal_id") == clean_goal_id), None)
            return {
                "goal_id": clean_goal_id,
                "config": updated_cfg,
                "daily_plan": goal_snap.get("daily_plan") if isinstance(goal_snap, dict) else None,
                "payload": payload,
            }

    def review_card(
        self,
        goal_id: str,
        card_id: str,
        rating: int,
        failed_prereq_id: str | None = None,
    ) -> dict[str, Any]:
        """Apply an FSRS-6 rating with FIRe propagation to a due or pull-forward card."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            if isinstance(rating, bool) or not isinstance(rating, int) or rating not in VALID_RATINGS:
                raise ValueError(
                    f"Invalid rating {rating!r}; expected an integer in {tuple(VALID_RATINGS)}."
                )

            today = self._effective_today()
            profile, roadmap, mastery, cards_data, errors_data = self._load_goal_bundle(clean_goal_id)
            exam_cfg = get_goal_exam_config(profile, clean_goal_id)
            desired_retention = exam_cfg["desired_retention"]
            exam_date = parse_iso_date(exam_cfg["exam_date"], "exam_date") if exam_cfg.get("exam_date") else None
            target_card = self._find_card_record(cards_data, clean_goal_id, card_id)
            clean_card_id = str(target_card["id"])

            due_ids = {str(item.get("id", "")) for item in collect_due_cards(cards_data, today)}
            is_pull_forward_allowed = False
            if clean_card_id not in due_ids:
                current_plan = build_daily_plan(
                    roadmap,
                    mastery,
                    cards_data,
                    exam_cfg,
                    today=today,
                    errors_data=errors_data,
                )
                pf_ids = {
                    str(item.get("id", ""))
                    for item in current_plan.get("queue", [])
                    if item.get("pull_forward")
                }
                last_rev_raw = str((target_card.get("fsrs") or {}).get("last_review") or "")
                is_pull_forward_allowed = clean_card_id in pf_ids and last_rev_raw != today.isoformat()
            if clean_card_id not in due_ids and not is_pull_forward_allowed:
                raise ValueError(f"Card {clean_card_id!r} is not due on {today.isoformat()}.")

            if self._demo_mode:
                assert self._demo_state is not None
                tx = execute_card_review_with_fire(
                    roadmap,
                    mastery,
                    cards_data,
                    card_record=target_card,
                    rating=rating,
                    today=today,
                    desired_retention=desired_retention,
                    exam_date=exam_date,
                    failed_prereq_id=failed_prereq_id,
                )
                self._demo_state.setdefault("review_log", []).extend(tx.events)
                self._demo_revision += 1
            else:
                tx = run_card_review_transaction(
                    self._paths,
                    clean_goal_id,
                    clean_card_id,
                    rating,
                    today=today,
                    failed_prereq_id=failed_prereq_id,
                    snapshot_mastery=True,
                )

            result = tx.review_result
            payload = self._build_live_payload(selected_goal=clean_goal_id)
            goal_snap = next((g for g in payload.get("goals", []) if g.get("goal_id") == clean_goal_id), None)
            return {
                "review": {
                    "goal_id": clean_goal_id,
                    "card_id": result.card_id,
                    "node_id": result.node_id,
                    "rating": result.rating,
                    "rating_name": result.rating_name,
                    "previous_state": result.previous_state,
                    "new_state": result.new_state,
                    "stability": result.stability,
                    "difficulty": result.difficulty,
                    "previous_due": result.previous_due,
                    "new_due": result.new_due,
                    "interval_days": result.interval_days,
                    "reps": result.reps,
                    "lapses": result.lapses,
                    "desired_retention": result.desired_retention,
                    "exam_safe": result.exam_safe,
                },
                "fire_summary": tx.fire_summary,
                "daily_plan": goal_snap.get("daily_plan") if isinstance(goal_snap, dict) else None,
                "payload": payload,
            }

    def undo_last_review(self, goal_id: str) -> dict[str, Any]:
        """Undo the latest un-reverted review and all its FIRe effects (append-only review_log.jsonl)."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            today = self._effective_today()
            if self._demo_mode:
                assert self._demo_state is not None
                if clean_goal_id != self._demo_state["goal_id"]:
                    raise ValueError(
                        f"Goal {clean_goal_id!r} is outside the active demo scope ({self._demo_state['goal_id']!r})."
                    )
                demo_log = self._demo_state.setdefault("review_log", [])
                undo_res = undo_last_review_in_memory(
                    self._demo_state["roadmap"],
                    self._demo_state["mastery"],
                    self._demo_state["cards_data"],
                    demo_log,
                    goal_id=clean_goal_id,
                    today=today,
                )
                if undo_res["reverted"] and undo_res.get("revert_event") is not None:
                    demo_log.append(undo_res["revert_event"])
                    self._demo_revision += 1
            else:
                if self._explicit_goal is not None and clean_goal_id != self._explicit_goal:
                    raise ValueError(
                        f"Goal {clean_goal_id!r} is outside the active window scope ({self._explicit_goal!r})."
                    )
                undo_res = run_undo_last_review_transaction(
                    self._paths,
                    clean_goal_id,
                    today=today,
                )
            public_undo = {k: v for k, v in undo_res.items() if k != "revert_event"}
            payload = self._build_live_payload(selected_goal=clean_goal_id)
            return {
                "undo": public_undo,
                "payload": payload,
            }

    def flag_card(self, goal_id: str, card_id: str, flagged: bool = True) -> dict[str, Any]:
        """Flag or unflag a card for tutor review without changing its FSRS schedule."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            if not isinstance(flagged, bool):
                raise ValueError(f"Invalid flagged value {flagged!r}; expected a boolean.")

            cards_data, _desired_retention = self._load_cards_context(clean_goal_id)
            base_cards = None if self._demo_mode else copy.deepcopy(cards_data)
            target_card = self._find_card_record(cards_data, clean_goal_id, card_id)
            clean_card_id = str(target_card["id"])

            target_card["flagged_for_review"] = flagged
            if self._demo_mode:
                self._demo_revision += 1
            else:
                assert base_cards is not None
                save_cards_with_merge(self._paths.cards_path(clean_goal_id), base_cards, cards_data)
            payload = self._build_live_payload(selected_goal=clean_goal_id)
            return {
                "goal_id": clean_goal_id,
                "card_id": clean_card_id,
                "flagged": flagged,
                "payload": payload,
            }

    def update_card(self, goal_id: str, card_id: str, front: str, back: str) -> dict[str, Any]:
        """Update a card's front/back text atomically without changing its FSRS schedule."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            cards_data, _desired_retention = self._load_cards_context(clean_goal_id)
            base_cards = None if self._demo_mode else copy.deepcopy(cards_data)
            result = update_card_record(cards_data, card_id=card_id, front=front, back=back)
            if self._demo_mode:
                self._demo_revision += 1
            else:
                assert base_cards is not None
                save_cards_with_merge(self._paths.cards_path(clean_goal_id), base_cards, cards_data)
            payload = self._build_live_payload(selected_goal=clean_goal_id)
            return {
                "goal_id": clean_goal_id,
                "card_id": result.card_id,
                "node_id": result.node_id,
                "front": result.new_front,
                "back": result.new_back,
                "payload": payload,
            }

    def delete_card(self, goal_id: str, card_id: str) -> dict[str, Any]:
        """Delete a card atomically and return the refreshed dashboard payload."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            cards_data, _desired_retention = self._load_cards_context(clean_goal_id)
            base_cards = None if self._demo_mode else copy.deepcopy(cards_data)
            result = delete_card_record(cards_data, card_id=card_id)
            if self._demo_mode:
                self._demo_revision += 1
            else:
                assert base_cards is not None
                save_cards_with_merge(self._paths.cards_path(clean_goal_id), base_cards, cards_data)
            payload = self._build_live_payload(selected_goal=clean_goal_id)
            return {
                "goal_id": clean_goal_id,
                "card_id": result.card_id,
                "node_id": result.node_id,
                "remaining_cards": result.remaining_cards,
                "payload": payload,
            }

    def update_node_notes(self, goal_id: str, node_id: str, notes: str) -> dict[str, Any]:
        """Save personal node notes into state/goals/<goal_id>/mastery.json atomically."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            if not isinstance(node_id, str) or not node_id.strip():
                raise ValueError(f"Invalid node_id: {node_id!r}")
            if not isinstance(notes, str):
                raise ValueError(f"Field 'notes' must be a string, got {notes!r}.")
            if len(notes) > MAX_NODE_NOTES_LENGTH:
                raise ValueError(
                    f"Notes exceed maximum allowed length ({MAX_NODE_NOTES_LENGTH} characters)."
                )
            mastery = self._load_mastery_context(clean_goal_id)
            base_mastery = None if self._demo_mode else copy.deepcopy(mastery)
            apply_node_update(mastery, node_id=node_id.strip(), notes=notes)
            if self._demo_mode:
                self._demo_revision += 1
            else:
                assert base_mastery is not None
                save_mastery_with_merge(
                    self._paths.mastery_path(clean_goal_id),
                    base_mastery,
                    mastery,
                )
            payload = self._build_live_payload(selected_goal=clean_goal_id)
            return {
                "goal_id": clean_goal_id,
                "node_id": node_id.strip(),
                "notes": notes,
                "payload": payload,
            }

    def update_node_status(self, goal_id: str, node_id: str, status: str) -> dict[str, Any]:
        """Manually update a node's status from the desktop UI (allowing manual 'mastered')."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            if not isinstance(node_id, str) or not node_id.strip():
                raise ValueError(f"Invalid node_id: {node_id!r}")
            if not isinstance(status, str):
                raise ValueError(f"Invalid status: {status!r}")
            mastery = self._load_mastery_context(clean_goal_id)
            base_mastery = None if self._demo_mode else copy.deepcopy(mastery)
            apply_node_update(
                mastery,
                node_id=node_id.strip(),
                status=status.strip(),
                allow_manual_mastered=True,
            )
            node_state = mastery.get("nodes", {}).get(node_id.strip())
            if isinstance(node_state, dict):
                node_state["manual_override_at"] = datetime.now(timezone.utc).isoformat()
                if status.strip() == "mastered":
                    node_state["was_mastered"] = True
            if self._demo_mode:
                self._demo_revision += 1
            else:
                assert base_mastery is not None
                save_mastery_with_merge(
                    self._paths.mastery_path(clean_goal_id),
                    base_mastery,
                    mastery,
                )
            payload = self._build_live_payload(selected_goal=clean_goal_id)
            return {
                "goal_id": clean_goal_id,
                "node_id": node_id.strip(),
                "status": status.strip(),
                "payload": payload,
            }

    def open_source(
        self,
        goal_id: str,
        rel_path: str,
        page: int | str | None = None,
    ) -> dict[str, Any]:
        """Safely validate and open a local study source inside sources/ or goals/<goal_id>/."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            if self._demo_mode:
                return {
                    "ok": False,
                    "demo_mode": True,
                    "path": str(rel_path),
                    "page": page,
                }
            if self._explicit_goal is not None and clean_goal_id != self._explicit_goal:
                raise ValueError(
                    f"Goal {clean_goal_id!r} is outside the active window scope ({self._explicit_goal!r})."
                )
            resolved = resolve_safe_source_path(self._paths, clean_goal_id, rel_path)
            _launch_local_file(resolved)
            return {
                "ok": True,
                "path": resolved.relative_to(self._paths.root.resolve()).as_posix(),
                "page": page,
            }

    def read_local_asset(self, goal_id: str, rel_path: str) -> dict[str, Any]:
        """Return a safe base64 data URI for a local image in sources/ or goals/<goal_id>/."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            if self._demo_mode:
                assert self._demo_state is not None
                inline = self._demo_state.get("inline_assets", {})
                norm = str(rel_path or "").strip().replace("\\", "/")
                data_uri = inline.get(norm)
                if isinstance(data_uri, str) and data_uri.startswith("data:image/"):
                    return {"ok": True, "path": norm, "data_uri": data_uri}
                raise FileNotFoundError(f"Demo asset not found: {rel_path!r}")
            if self._explicit_goal is not None and clean_goal_id != self._explicit_goal:
                raise ValueError(
                    f"Goal {clean_goal_id!r} is outside the active window scope ({self._explicit_goal!r})."
                )
            data_uri = read_safe_image_data_uri(self._paths, clean_goal_id, rel_path)
            return {"ok": True, "path": str(rel_path).replace("\\", "/"), "data_uri": data_uri}

    def enter_demo_mode(self) -> dict[str, Any]:
        """Switch the running window to in-memory demonstration data without writing to disk."""
        with self._lock:
            if not self._demo_mode:
                self._demo_mode = True
                if self._demo_state is None:
                    self._demo_state = build_demo_workspace_state(self._effective_today())
                    self._demo_revision = 0
            return self._build_live_payload()

    def exit_demo_mode(self) -> dict[str, Any]:
        """Return from interactive onboarding demo preview back to the workspace state."""
        with self._lock:
            if self._started_in_demo:
                return self._build_live_payload()
            self._demo_mode = False
            return self._build_live_payload(selected_goal=self._explicit_goal)

    def _is_within_path(self, target: Path, base: Path) -> bool:
        try:
            target.relative_to(base)
            return True
        except ValueError:
            return False

    def _is_allowed_export_path(self, target: Path) -> bool:
        resolved = target.resolve()
        default_root = (self._paths.root / "exports").resolve()
        if self._is_within_path(resolved, default_root):
            return True
        for allowed in self._allowed_export_dirs:
            if self._is_within_path(resolved, allowed.resolve()):
                return True
        if self._demo_export_dir is not None and self._is_within_path(
            resolved, self._demo_export_dir.resolve()
        ):
            return True
        if self._paths.profile_path.is_file():
            try:
                profile = load_profile(self._paths)
                goals_map = profile.get("goals")
                if isinstance(goals_map, dict):
                    for gid in goals_map:
                        saved = _resolve_saved_export_dir(profile, str(gid))
                        if saved is not None:
                            safe_saved = validate_export_dir(self._paths, saved)
                            if self._is_within_path(resolved, safe_saved):
                                return True
            except (OSError, ValueError):
                return False
        return False

    def export_obsidian(
        self,
        goal_id: str,
        out_dir: str | None = None,
        with_graph_config: bool = False,
    ) -> dict[str, Any]:
        """Export the active goal (or demo graph) as an Obsidian Vault folder."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            if self._demo_mode:
                assert self._demo_state is not None
                if clean_goal_id != self._demo_state["goal_id"]:
                    raise ValueError(
                        f"Goal {clean_goal_id!r} is outside the active demo scope ({self._demo_state['goal_id']!r})."
                    )
                if out_dir is not None and str(out_dir).strip():
                    target_dir = validate_export_dir(self._paths, out_dir)
                elif self._demo_export_dir is not None:
                    target_dir = validate_export_dir(self._paths, self._demo_export_dir)
                else:
                    target_dir = default_obsidian_export_dir(
                        self._paths, clean_goal_id, demo_mode=True
                    )
                result = export_goal_data_to_obsidian(
                    goal_id=clean_goal_id,
                    roadmap=self._demo_state["roadmap"],
                    mastery=self._demo_state["mastery"],
                    cards_data=self._demo_state["cards_data"],
                    errors_data=self._demo_state["errors_data"],
                    profile=self._demo_state["profile"],
                    out_dir=target_dir,
                    today=self._effective_today(),
                    paths=self._paths,
                    with_graph_config=bool(with_graph_config),
                )
            else:
                if self._explicit_goal is not None and clean_goal_id != self._explicit_goal:
                    raise ValueError(
                        f"Goal {clean_goal_id!r} is outside the active window scope ({self._explicit_goal!r})."
                    )
                target_override: Path | str | None
                if out_dir is not None and str(out_dir).strip():
                    target_override = out_dir
                else:
                    profile = load_profile(self._paths)
                    target_override = _resolve_saved_export_dir(profile, clean_goal_id)
                result = export_goal_to_obsidian(
                    self._paths,
                    clean_goal_id,
                    out_dir=target_override,
                    today=self._effective_today(),
                    with_graph_config=bool(with_graph_config),
                )

            self._allowed_export_dirs.add(result.output_dir.resolve())
            return {
                "ok": True,
                "goal_id": result.goal_id,
                "output_dir": str(result.output_dir),
                "moc_path": str(result.moc_path),
                "exported_nodes": result.exported_nodes,
                "written_files": result.written_files,
                "removed_stale": result.removed_stale,
                "graph_config_written": result.graph_config_written,
                "demo_mode": self._demo_mode,
            }

    def choose_obsidian_folder(self, goal_id: str) -> dict[str, Any]:
        """Prompt the user for an Obsidian Vault folder via native pywebview dialog."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            if not self._demo_mode and self._explicit_goal is not None and clean_goal_id != self._explicit_goal:
                raise ValueError(
                    f"Goal {clean_goal_id!r} is outside the active window scope ({self._explicit_goal!r})."
                )
            win = self._window
            if win is None or not hasattr(win, "create_file_dialog"):
                return {"ok": False, "cancelled": True, "path": None}
            initial_dir = default_obsidian_export_dir(
                self._paths, clean_goal_id, demo_mode=self._demo_mode
            )
            if not initial_dir.exists():
                initial_dir = self._paths.root.resolve()

        folder_const: Any = 20
        try:
            import webview

            file_dialog = getattr(webview, "FileDialog", None)
            if file_dialog is not None and hasattr(file_dialog, "FOLDER"):
                folder_const = file_dialog.FOLDER
            else:
                folder_const = getattr(webview, "FOLDER_DIALOG", 20)
        except ImportError:
            pass

        selection = win.create_file_dialog(folder_const, directory=str(initial_dir))
        chosen_raw: str | None = None
        if isinstance(selection, str):
            chosen_raw = selection
        elif isinstance(selection, (tuple, list)) and selection:
            chosen_raw = str(selection[0])
        if not chosen_raw or not chosen_raw.strip():
            return {"ok": True, "cancelled": True, "path": None}

        with self._lock:
            resolved = validate_export_dir(self._paths, chosen_raw)
            if self._demo_mode:
                self._demo_export_dir = resolved
            elif self._paths.profile_path.is_file():
                profile = load_profile(self._paths)
                goals_map = profile.setdefault("goals", {})
                if isinstance(goals_map, dict):
                    entry = goals_map.get(clean_goal_id)
                    if not isinstance(entry, dict):
                        entry = {}
                        goals_map[clean_goal_id] = entry
                    entry["obsidian_export_dir"] = str(resolved)
                    save_json_object(self._paths.profile_path, profile)
            self._allowed_export_dirs.add(resolved)
            return {"ok": True, "cancelled": False, "path": str(resolved)}

    def open_export_folder(self, folder_path: str) -> dict[str, Any]:
        """Open a validated Obsidian export directory in the OS file manager."""
        with self._lock:
            if not isinstance(folder_path, str) or not folder_path.strip() or "\x00" in folder_path:
                raise ValueError(f"Invalid export folder path: {folder_path!r}")
            resolved = Path(folder_path.strip()).expanduser().resolve()
            if not resolved.is_dir():
                raise FileNotFoundError(f"Export folder not found: {resolved}")
            if not self._is_allowed_export_path(resolved):
                raise ValueError(f"Opening arbitrary directory is forbidden: {resolved}")
            _launch_local_file(resolved)
            return {"ok": True, "path": str(resolved)}

    def open_in_obsidian(self, target_path: str) -> dict[str, Any]:
        """Open a registered exported Vault/MOC note via obsidian://open?path=..., else open folder."""
        with self._lock:
            if not isinstance(target_path, str) or not target_path.strip() or "\x00" in target_path:
                raise ValueError(f"Invalid Obsidian target path: {target_path!r}")
            resolved = Path(target_path.strip()).expanduser().resolve()
            if not resolved.exists():
                raise FileNotFoundError(f"Obsidian target not found: {resolved}")
            if not self._is_allowed_export_path(resolved):
                raise ValueError(f"Opening arbitrary path in Obsidian is forbidden: {resolved}")

            folder_dir = resolved.parent if resolved.is_file() else resolved
            if not is_registered_obsidian_vault(folder_dir):
                _launch_local_file(folder_dir)
                return {
                    "ok": True,
                    "registered": False,
                    "opened_folder": True,
                    "path": str(folder_dir),
                    "folder": str(folder_dir),
                    "uri": None,
                }

            note_target = resolved
            if resolved.is_dir():
                moc_matches = sorted(
                    item for item in resolved.glob("_MOC_*.md") if item.is_file()
                )
                if moc_matches:
                    note_target = moc_matches[0]
            uri = build_obsidian_open_uri(note_target)
            _launch_obsidian_uri(uri)
            return {
                "ok": True,
                "registered": True,
                "opened_folder": False,
                "path": str(note_target),
                "folder": str(folder_dir),
                "uri": uri,
            }

    def window_close(self) -> dict[str, Any]:
        """Close the native desktop window."""
        with self._lock:
            win = self._window
            if win is None:
                return {"ok": False, "closed": False}
        win.destroy()
        return {"ok": True, "closed": True}

    def window_minimize(self) -> dict[str, Any]:
        """Minimize the native desktop window."""
        with self._lock:
            win = self._window
            if win is None:
                return {"ok": False, "minimized": False}
        win.minimize()
        return {"ok": True, "minimized": True}

    def window_toggle_maximize(self) -> dict[str, Any]:
        """Toggle between maximized (respecting taskbar) and restored window state."""
        with self._lock:
            win = self._window
            if win is None:
                return {"ok": False, "maximized": False}
            currently_maximized = self._detect_maximized(win)

        if currently_maximized:
            self._sync_winforms_max_bounds(win, maximize=False)
            win.restore()
            with self._lock:
                self._is_maximized = False
            enable_windows_dark_titlebar(win, rounded_corners=True)
            return {"ok": True, "maximized": False}

        self._sync_winforms_max_bounds(win, maximize=True)
        win.maximize()
        with self._lock:
            self._is_maximized = True
        enable_windows_dark_titlebar(win, rounded_corners=False)
        return {"ok": True, "maximized": True}

    def window_start_drag(self) -> dict[str, Any]:
        """Initiate native Win32 caption drag from the custom titlebar."""
        with self._lock:
            win = self._window
        if win is None:
            return {"ok": False}
        started = _dispatch_win32_nclbuttondown(win, _HTCAPTION)
        return {"ok": bool(started)}

    def window_start_resize(self, edge: str) -> dict[str, Any]:
        """Initiate native Win32 edge/corner resize for the frameless window."""
        if not isinstance(edge, str) or edge not in _RESIZE_EDGE_HT_CODES:
            raise ValueError(
                f"Invalid resize edge {edge!r}; expected one of {tuple(_RESIZE_EDGE_HT_CODES)}."
            )
        with self._lock:
            win = self._window
            if win is None:
                return {"ok": False, "edge": edge}
            if self._detect_maximized(win):
                return {"ok": False, "edge": edge, "maximized": True}
        started = _dispatch_win32_nclbuttondown(win, _RESIZE_EDGE_HT_CODES[edge])
        return {"ok": bool(started), "edge": edge}


def enable_windows_dark_titlebar(window: Any = None, *, rounded_corners: bool = True) -> bool:
    """Enable immersive dark window chrome and Windows 11 rounded corners safely."""
    if sys.platform != "win32":
        return False
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi

        enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [enum_proc_type, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        dwmapi.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND,
            ctypes.c_uint,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

        current_pid = os.getpid()
        hwnds: list[int] = []

        @enum_proc_type
        def _collect_window(hwnd: int, _lparam: int) -> bool:
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
            if pid.value == current_pid and hwnd not in hwnds:
                hwnds.append(int(hwnd))
            return True

        user32.EnumWindows(_collect_window, 0)

        if window is not None:
            try:
                native_handle = int(window.native.Handle.ToInt64())
                if native_handle and native_handle not in hwnds:
                    hwnds.insert(0, native_handle)
            except Exception:
                pass

        applied = False
        dark_enabled = ctypes.c_int(1)
        corner_pref = ctypes.c_int(_DWMWCP_ROUND if rounded_corners else _DWMWCP_DONOTROUND)
        for hwnd in hwnds:
            handle = wintypes.HWND(hwnd)
            hwnd_updated = False
            for attr in _DWMWA_DARK_MODE_ATTRS:
                hr = dwmapi.DwmSetWindowAttribute(
                    handle,
                    ctypes.c_uint(attr),
                    ctypes.byref(dark_enabled),
                    wintypes.DWORD(ctypes.sizeof(dark_enabled)),
                )
                if hr == 0:
                    hwnd_updated = True
                    break
            corner_hr = dwmapi.DwmSetWindowAttribute(
                handle,
                ctypes.c_uint(_DWMWA_WINDOW_CORNER_PREFERENCE),
                ctypes.byref(corner_pref),
                wintypes.DWORD(ctypes.sizeof(corner_pref)),
            )
            if corner_hr == 0:
                hwnd_updated = True
            if hwnd_updated:
                user32.SetWindowPos(handle, None, 0, 0, 0, 0, _SWP_REFRESH_FRAME)
                applied = True
        return applied
    except Exception as exc:
        logger.debug("Skipping Windows dark titlebar hook: %s", exc)
        return False


def set_windows_app_user_model_id(app_id: str = _WINDOWS_APP_USER_MODEL_ID) -> bool:
    """Set explicit Windows AppUserModelID so the taskbar uses CogniTutor's icon instead of python.exe."""
    if sys.platform != "win32":
        return False
    try:
        shell32 = ctypes.windll.shell32
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.c_wchar_p]
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
        hr = shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        return hr == 0
    except Exception as exc:
        logger.debug("Skipping AppUserModelID setup: %s", exc)
        return False


def launch_desktop_dashboard(
    paths: TrackerPaths,
    *,
    explicit_goal: str | None = None,
    today_override: date | None = None,
    demo_mode: bool = False,
) -> int:
    """Launch CogniTutor in a native pywebview desktop window without opening a browser."""
    try:
        import webview
    except ModuleNotFoundError as exc:
        if exc.name and (exc.name == "webview" or exc.name.startswith("webview.")):
            raise DesktopLaunchError(MISSING_PYWEBVIEW_HINT) from exc
        raise DesktopLaunchError(f"Failed to load pywebview backend: {exc}") from exc
    except (ImportError, OSError, RuntimeError) as exc:
        raise DesktopLaunchError(f"Failed to load pywebview backend: {exc}") from exc

    use_frameless = is_frameless_platform()
    api = DashboardApi(
        paths,
        explicit_goal=explicit_goal,
        today_override=today_override,
        demo_mode=demo_mode,
        frameless=use_frameless,
    )
    # Build and render payload before GUI creation so workspace data errors propagate directly.
    initial_payload = api.get_payload(explicit_goal)
    html_content = render_dashboard_html(initial_payload)

    set_windows_app_user_model_id()

    try:
        window = webview.create_window(
            WINDOW_TITLE,
            html=html_content,
            js_api=api,
            width=WINDOW_WIDTH,
            height=WINDOW_HEIGHT,
            min_size=WINDOW_MIN_SIZE,
            frameless=use_frameless,
            easy_drag=False,
            resizable=True,
            shadow=True,
            background_color=WINDOW_BG_COLOR,
            text_select=True,
        )
        api._attach_window(window)

        if sys.platform == "win32":
            def _on_ready() -> None:
                enable_windows_dark_titlebar(window, rounded_corners=not api._is_maximized)

            window.events.shown += _on_ready
            window.events.loaded += _on_ready

        icon_path = str(APP_ICON_PATH) if APP_ICON_PATH.is_file() else None
        webview.start(debug=False, icon=icon_path)
    except Exception as exc:
        raise DesktopLaunchError(f"Native desktop window failed to start: {exc}") from exc
    return 0
