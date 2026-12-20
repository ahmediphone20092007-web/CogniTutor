#!/usr/bin/env python3
"""Launch CogniTutor's native desktop dashboard or generate an offline HTML snapshot."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
import webbrowser
from datetime import date
from pathlib import Path
from typing import Any

from tracking.config import TrackerPaths, configure_utf8_streams, parse_iso_date, resolve_paths
from viz.data_builder import build_dashboard_payload, build_demo_dashboard_payload
from viz.renderer import render_dashboard_html, write_html_atomic

logger = logging.getLogger("dashboard")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Open the CogniTutor dashboard in a native pywebview window (default), "
            "or generate a self-contained offline HTML snapshot with --html / -o."
        ),
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Optional CogniTutor workspace root (default: repository root).",
    )
    parser.add_argument(
        "--goal",
        type=str,
        default=None,
        metavar="GOAL_ID",
        help="Include only this goal_id in the dashboard.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output HTML path (implies static HTML mode; default: <root>/state/dashboard.html).",
    )
    parser.add_argument(
        "--today",
        type=str,
        default=None,
        metavar="YYYY-MM-DD",
        help="Override current date for due and deadline calculations.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Launch with in-memory demonstration data without reading or modifying goals/ or state/.",
    )
    parser.add_argument(
        "--html",
        action="store_true",
        help="Generate static offline HTML instead of launching the desktop window.",
    )
    parser.add_argument(
        "--no-open",
        dest="no_open",
        action="store_true",
        help="Generate static offline HTML without opening the window or browser.",
    )
    parser.add_argument(
        "--open",
        dest="open_browser",
        action="store_true",
        help="Generate static HTML and open it in the default web browser.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON summary instead of human-readable text (static HTML mode).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser.parse_args(argv)


def _format_summary(output_path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "output": str(output_path),
        "generated_at": payload["generated_at"],
        "selected_goal": payload["selected_goal"],
        "goals_count": len(payload["goals"]),
        "goals": [
            {
                "goal_id": item["goal_id"],
                "nodes": item["status_counts"]["total"],
                "mastered": item["status_counts"]["mastered"],
                "due_total": (
                    len(item["due"]["errors"])
                    + len(item["due"]["nodes"])
                    + len(item["due"]["cards"])
                ),
            }
            for item in payload["goals"]
        ],
    }


def _resolve_static_output_path(
    paths: TrackerPaths,
    output_arg: Path | None,
    *,
    demo_mode: bool,
) -> Path:
    if output_arg is not None:
        return output_arg.expanduser().resolve()
    if demo_mode:
        # Keep demo snapshots out of state/ so personal workspace files stay untouched.
        return (Path(tempfile.gettempdir()) / "cognitutor-demo-dashboard.html").resolve()
    return (paths.state_dir / "dashboard.html").resolve()


def _run_static_html_mode(
    *,
    paths: TrackerPaths,
    today: date,
    explicit_goal: str | None,
    output_arg: Path | None,
    demo_mode: bool,
    open_browser: bool,
    no_open: bool,
    as_json: bool,
) -> int:
    output_path = _resolve_static_output_path(paths, output_arg, demo_mode=demo_mode)
    if output_path.exists() and output_path.is_dir():
        raise ValueError(f"Output path is a directory, expected a file: {output_path}")

    payload = (
        build_demo_dashboard_payload(today)
        if demo_mode
        else build_dashboard_payload(paths, today=today, explicit_goal=explicit_goal)
    )
    html_content = render_dashboard_html(payload)
    write_html_atomic(output_path, html_content)

    if open_browser and not no_open:
        webbrowser.open(output_path.as_uri())

    summary = _format_summary(output_path, payload)
    if as_json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(f"Dashboard generated: {summary['output']}")
        print(f"  Goals: {summary['goals_count']} (selected: {summary['selected_goal'] or '-'})")
        for item in summary["goals"]:
            print(
                f"  - {item['goal_id']}: {item['mastered']}/{item['nodes']} mastered, "
                f"due today: {item['due_total']}"
            )
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_utf8_streams()
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    try:
        paths = resolve_paths(args.root)
        today_override = parse_iso_date(args.today, "--today") if args.today is not None else None
        today = today_override if today_override is not None else date.today()
        demo_mode = bool(args.demo)
        explicit_goal = None if demo_mode else args.goal
        static_mode = bool(args.html or args.no_open or args.output is not None or args.open_browser)

        if not static_mode:
            from viz.desktop import DesktopLaunchError, launch_desktop_dashboard

            try:
                return launch_desktop_dashboard(
                    paths,
                    explicit_goal=explicit_goal,
                    today_override=today_override,
                    demo_mode=demo_mode,
                )
            except DesktopLaunchError as exc:
                print(
                    f"Desktop window unavailable: {exc}\n"
                    "Falling back to offline HTML dashboard...",
                    file=sys.stderr,
                )
                return _run_static_html_mode(
                    paths=paths,
                    today=today,
                    explicit_goal=explicit_goal,
                    output_arg=args.output,
                    demo_mode=demo_mode,
                    open_browser=True,
                    no_open=False,
                    as_json=bool(args.json),
                )

        return _run_static_html_mode(
            paths=paths,
            today=today,
            explicit_goal=explicit_goal,
            output_arg=args.output,
            demo_mode=demo_mode,
            open_browser=bool(args.open_browser),
            no_open=bool(args.no_open),
            as_json=bool(args.json),
        )
    except (FileNotFoundError, ValueError, RuntimeError, OSError) as exc:
        logger.error("%s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
