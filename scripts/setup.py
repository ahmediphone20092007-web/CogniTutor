#!/usr/bin/env python3
"""Cross-platform workspace setup and health check for CogniTutor (stdlib only)."""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

MIN_PYTHON = (3, 10)
DEFAULT_REPO_ROOT = Path(__file__).resolve().parent.parent
REQUIRED_DIRS = ("goals", "sources/user", "sources/auto", "state/goals")
REQUIRED_MODULES = ("fitz", "pymupdf4llm", "tabulate", "fsrs", "sympy")
SCHEMA_VERSION = 1
STARTER_PROFILE: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "active_goal": None,
    "default_desired_retention": 0.88,
    "goals": {},
}

logger = logging.getLogger("setup")


def _configure_utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Set up and verify a CogniTutor workspace across Windows, Linux, and macOS.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=DEFAULT_REPO_ROOT,
        help="Workspace root directory (default: repository root).",
    )
    parser.add_argument(
        "--skip-install",
        action="store_true",
        help="Skip pip install; only prepare layout and verify environment.",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Read-only check: verify Python, .venv, packages, profile.json, and tracker.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser.parse_args(argv)


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    serialized = f"{json.dumps(data, indent=2, ensure_ascii=False)}\n"
    temp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(serialized)
        os.replace(temp_path, path)
    except OSError as exc:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise OSError(f"Failed to write {path}: {exc}") from exc


def check_python_version() -> None:
    """Ensure the current Python interpreter satisfies MIN_PYTHON."""
    if sys.version_info < MIN_PYTHON:
        required = ".".join(str(part) for part in MIN_PYTHON)
        current = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        raise RuntimeError(f"Python {required}+ is required, got {current}.")
    logger.debug("Python version OK: %s", sys.version.split()[0])


def get_venv_python(root: Path) -> Path:
    """Return the platform-specific Python executable path inside root/.venv."""
    if os.name == "nt":
        return root / ".venv" / "Scripts" / "python.exe"
    return root / ".venv" / "bin" / "python"


def ensure_venv(root: Path) -> Path:
    """Create root/.venv when absent and return its Python executable path."""
    venv_python = get_venv_python(root)
    if venv_python.is_file():
        logger.debug("Using existing virtual environment: %s", venv_python)
        return venv_python

    venv_dir = root / ".venv"
    logger.info("Creating virtual environment at %s ...", venv_dir)
    subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
    if not venv_python.is_file():
        raise RuntimeError(f"Virtual environment created, but interpreter not found: {venv_python}")
    return venv_python


def install_requirements(venv_python: Path, requirements_path: Path) -> None:
    """Install pinned dependencies from requirements.txt into the virtual environment."""
    if not requirements_path.is_file():
        raise FileNotFoundError(f"requirements.txt not found: {requirements_path}")
    logger.info("Installing dependencies from %s ...", requirements_path)
    subprocess.run(
        [str(venv_python), "-m", "pip", "install", "-r", str(requirements_path)],
        check=True,
    )


def ensure_workspace_layout(root: Path, check_only: bool) -> list[str]:
    """Validate (or create when not check_only) required folders and starter state/profile.json."""
    created_items: list[str] = []

    for rel_dir in REQUIRED_DIRS:
        target = root / rel_dir
        if target.is_dir():
            continue
        if check_only:
            raise FileNotFoundError(f"Required directory missing: {target}")
        target.mkdir(parents=True, exist_ok=True)
        created_items.append(rel_dir)

    profile_path = root / "state" / "profile.json"
    if not profile_path.is_file():
        if check_only:
            raise FileNotFoundError(f"Required profile file missing: {profile_path}")
        _write_json_atomic(profile_path, STARTER_PROFILE)
        created_items.append("state/profile.json")
        return created_items

    # Validate existing profile without ever overwriting user data.
    try:
        parsed = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON in {profile_path}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected a JSON object at top level of {profile_path}.")
    return created_items


def verify_packages(venv_python: Path) -> None:
    """Verify required runtime modules can be imported inside the virtual environment."""
    script = (
        "import importlib, sys\n"
        f"mods = {REQUIRED_MODULES!r}\n"
        "missing = []\n"
        "for name in mods:\n"
        "    try:\n"
        "        importlib.import_module(name)\n"
        "    except Exception as exc:\n"
        "        missing.append(f'{name}: {exc}')\n"
        "if missing:\n"
        "    print('\\n'.join(missing), file=sys.stderr)\n"
        "    sys.exit(1)\n"
    )
    result = subprocess.run(
        [str(venv_python), "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip() or "unknown import error"
        raise RuntimeError(f"Missing or broken Python packages in .venv:\n{details}")
    logger.debug("All required modules imported successfully.")


def verify_tracker(venv_python: Path, root: Path) -> None:
    """Smoke-test tracker.py goals against the target workspace root."""
    tracker_script = DEFAULT_REPO_ROOT / "scripts" / "tracker.py"
    if not tracker_script.is_file():
        raise FileNotFoundError(f"tracker.py not found: {tracker_script}")

    result = subprocess.run(
        [str(venv_python), str(tracker_script), "--root", str(root), "goals"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip() or "tracker exited with non-zero status"
        raise RuntimeError(f"tracker.py goals failed:\n{details}")
    logger.debug("tracker.py output:\n%s", result.stdout.strip())


def print_summary(root: Path, venv_python: Path, created_items: list[str], check_only: bool) -> None:
    """Print concise readiness summary and first-run instructions."""
    mode_label = "Check passed" if check_only else "Setup complete"
    print(f"{mode_label} — workspace: {root}")
    print(f"  Python (.venv): {venv_python}")
    print(f"  Packages OK:    {', '.join(REQUIRED_MODULES)}")
    if created_items:
        print(f"  Created:        {', '.join(created_items)}")
    elif not check_only:
        print("  Created:        nothing (layout and state/profile.json already present)")
    print("\nSupported AI terminals:")
    print("  Antigravity, Codex, OpenCode (AGENTS.md) · Claude Code (CLAUDE.md) · "
          "Gemini CLI (GEMINI.md) · Cursor (.cursor/rules/cogni-tutor.mdc)")
    print("\nFirst message to send in your AI terminal:")
    print('  "Привет, хочу поставить новую учебную цель: <что хочешь выучить>"')


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_streams()
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    try:
        root = args.root.expanduser().resolve()
        if not root.exists():
            raise FileNotFoundError(f"Workspace root not found: {root}")
        if not root.is_dir():
            raise ValueError(f"Workspace root is not a directory: {root}")

        check_python_version()
        created_items = ensure_workspace_layout(root, check_only=bool(args.check_only))

        venv_python = get_venv_python(root)
        if args.check_only:
            if not venv_python.is_file():
                raise FileNotFoundError(f"Virtual environment interpreter not found: {venv_python}")
        else:
            venv_python = ensure_venv(root)
            if not args.skip_install:
                install_requirements(venv_python, root / "requirements.txt")

        verify_packages(venv_python)
        verify_tracker(venv_python, root)
        print_summary(root, venv_python, created_items, check_only=bool(args.check_only))
    except (FileNotFoundError, ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        logger.error("%s", exc)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
