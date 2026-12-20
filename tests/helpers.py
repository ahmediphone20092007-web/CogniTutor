"""Shared helpers for isolated CogniTutor unittest cases."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"


def ensure_scripts_on_path() -> None:
    """Add scripts/ to sys.path once so tests can import local modules directly."""
    scripts_str = str(SCRIPTS_DIR)
    if scripts_str not in sys.path:
        sys.path.insert(0, scripts_str)


def run_script(
    script_name: str,
    args: Sequence[str],
    *,
    stdin_text: str | None = None,
    env_extra: dict[str, str] | None = None,
    timeout: int = 30,
) -> subprocess.CompletedProcess[str]:
    """Execute a CLI script under scripts/ with UTF-8 stdio decoding."""
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script_name), *args],
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
    )


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write a UTF-8 JSON object creating parent directories if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{json.dumps(payload, indent=2, ensure_ascii=False)}\n", encoding="utf-8")


def make_roadmap_node(
    node_id: str,
    title: str,
    *,
    tier: int = 0,
    prerequisites: list[str] | None = None,
    exam_weight: str = "medium",
) -> dict[str, Any]:
    """Build a minimal valid roadmap node dictionary."""
    return {
        "id": node_id,
        "title": title,
        "tier": tier,
        "prerequisites": list(prerequisites or []),
        "exam_weight": exam_weight,
        "target_bloom": "apply",
        "sources_user": [],
        "sources_auto": [],
        "benchmark_refs": [],
    }


def make_node_state(status: str = "available", **overrides: Any) -> dict[str, Any]:
    """Build a minimal valid mastery node record."""
    gate = {
        "delayed_24h": False,
        "serial_3_or_bkt": False,
        "interleaved_transfer": False,
        "solo_depth": False,
        "cbm_c3": False,
        "format_ok": False,
    }
    state: dict[str, Any] = {
        "status": status,
        "level": "novice",
        "bkt_p_mastery": 0.0,
        "attempts_in_window": 0,
        "consecutive_correct": 0,
        "wheel_spinning": False,
        "last_studied": None,
        "next_review": None,
        "gate": gate,
    }
    state.update(overrides)
    return state


def write_profile(
    root: Path,
    *,
    active_goal: str | None,
    goals: dict[str, dict[str, Any]],
    default_desired_retention: float = 0.88,
) -> None:
    """Write state/profile.json inside a temporary workspace root."""
    write_json(
        root / "state" / "profile.json",
        {
            "active_goal": active_goal,
            "default_desired_retention": default_desired_retention,
            "goals": goals,
        },
    )


def seed_goal(
    root: Path,
    goal_id: str,
    *,
    title: str = "Demo Goal",
    domain: str = "stem_math",
    nodes: list[dict[str, Any]],
    mastery_nodes: dict[str, dict[str, Any]],
    cards: list[dict[str, Any]] | None = None,
    errors: list[dict[str, Any]] | None = None,
) -> None:
    """Create isolated roadmap.json and state/goals/<goal_id>/ files inside root."""
    write_json(
        root / "goals" / goal_id / "roadmap.json",
        {
            "goal_id": goal_id,
            "title": title,
            "domain": domain,
            "format_constraints": [],
            "nodes": nodes,
        },
    )
    goal_state = root / "state" / "goals" / goal_id
    write_json(goal_state / "mastery.json", {"goal_id": goal_id, "nodes": mastery_nodes})
    write_json(goal_state / "cards.json", {"cards": list(cards or [])})
    write_json(goal_state / "errors.json", {"errors": list(errors or [])})
