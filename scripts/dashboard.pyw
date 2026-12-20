#!/usr/bin/env python3
"""Console-free launcher for CogniTutor's desktop dashboard on Windows."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _resolve_windows_pythonw(repo_root: Path) -> Path | None:
    """Prefer the project's .venv pythonw.exe, falling back to a sibling of sys.executable."""
    candidates = (
        repo_root / ".venv" / "Scripts" / "pythonw.exe",
        Path(sys.executable).with_name("pythonw.exe"),
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _redirect_missing_streams() -> None:
    """Redirect None stdio streams under pythonw.exe so print/logging cannot fail."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def launch(argv: list[str] | None = None) -> int:
    """Launch scripts/dashboard.py detached via pythonw.exe on Windows, or inline otherwise."""
    args = list(sys.argv[1:] if argv is None else argv)
    scripts_dir = Path(__file__).resolve().parent
    repo_root = scripts_dir.parent
    dashboard_script = scripts_dir / "dashboard.py"

    if sys.platform == "win32":
        target_pythonw = _resolve_windows_pythonw(repo_root)
        if target_pythonw is not None and Path(sys.executable).resolve() != target_pythonw.resolve():
            creationflags = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0)
            )
            subprocess.Popen(
                [str(target_pythonw), str(dashboard_script), *args],
                cwd=str(repo_root),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
                close_fds=True,
            )
            return 0

    _redirect_missing_streams()
    scripts_str = str(scripts_dir)
    if scripts_str not in sys.path:
        sys.path.insert(0, scripts_str)
    import dashboard

    return int(dashboard.main(args))


if __name__ == "__main__":
    sys.exit(launch())
