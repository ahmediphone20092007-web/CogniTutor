"""Native pywebview desktop window, Windows dark titlebar helper, and JS API bridge."""

from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import sys
import threading
from datetime import date
from pathlib import Path
from typing import Any

from tracking.config import VALID_RATINGS, TrackerPaths, validate_goal_id
from tracking.fsrs_adapter import apply_card_review
from tracking.queries import collect_due_cards
from tracking.storage import get_desired_retention, load_cards, load_profile, save_json_object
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
WINDOW_BG_COLOR = "#0b0d10"
DAILY_CARD_LIMIT = 20
APP_ICON_PATH = Path(__file__).resolve().with_name("cognitutor.ico")
_WINDOWS_APP_USER_MODEL_ID = "CogniTutor.Desktop"
MISSING_PYWEBVIEW_HINT = (
    "Desktop window requires 'pywebview'. Install it with: "
    "pip install -r requirements.txt (or pass --html for static offline HTML)."
)

_GOAL_STATE_FILES = ("mastery.json", "cards.json", "errors.json")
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
        return self._today_override if self._today_override is not None else date.today()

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

    def review_card(self, goal_id: str, card_id: str, rating: int) -> dict[str, Any]:
        """Apply an FSRS rating to a due card, persist in live mode, and return fresh data."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            if isinstance(rating, bool) or not isinstance(rating, int) or rating not in VALID_RATINGS:
                raise ValueError(
                    f"Invalid rating {rating!r}; expected an integer in {tuple(VALID_RATINGS)}."
                )

            today = self._effective_today()
            cards_data, desired_retention = self._load_cards_context(clean_goal_id)
            target_card = self._find_card_record(cards_data, clean_goal_id, card_id)
            clean_card_id = str(target_card["id"])

            due_ids = {str(item.get("id", "")) for item in collect_due_cards(cards_data, today)}
            if clean_card_id not in due_ids:
                raise ValueError(f"Card {clean_card_id!r} is not due on {today.isoformat()}.")

            result = apply_card_review(
                card_record=target_card,
                rating_value=rating,
                today=today,
                desired_retention=desired_retention,
            )
            if self._demo_mode:
                self._demo_revision += 1
            else:
                save_json_object(self._paths.cards_path(clean_goal_id), cards_data)
            payload = self._build_live_payload(selected_goal=clean_goal_id)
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
                },
                "payload": payload,
            }

    def flag_card(self, goal_id: str, card_id: str, flagged: bool = True) -> dict[str, Any]:
        """Flag or unflag a card for tutor review without changing its FSRS schedule."""
        with self._lock:
            clean_goal_id = validate_goal_id(goal_id)
            if not isinstance(flagged, bool):
                raise ValueError(f"Invalid flagged value {flagged!r}; expected a boolean.")

            cards_data, _desired_retention = self._load_cards_context(clean_goal_id)
            target_card = self._find_card_record(cards_data, clean_goal_id, card_id)
            clean_card_id = str(target_card["id"])

            target_card["flagged_for_review"] = flagged
            if self._demo_mode:
                self._demo_revision += 1
            else:
                save_json_object(self._paths.cards_path(clean_goal_id), cards_data)
            payload = self._build_live_payload(selected_goal=clean_goal_id)
            return {
                "goal_id": clean_goal_id,
                "card_id": clean_card_id,
                "flagged": flagged,
                "payload": payload,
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
