"""Tests for dashboard.py, setup.py, and flashcards_cli.py."""

from __future__ import annotations

import base64
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from tests.helpers import (
    SCRIPTS_DIR,
    ensure_scripts_on_path,
    make_node_state,
    make_roadmap_node,
    run_script,
    seed_goal,
    write_json,
    write_profile,
)

ensure_scripts_on_path()

import setup as setup_mod  # noqa: E402
from tracking.config import SCHEMA_VERSION, resolve_paths  # noqa: E402
from tracking.queries import validate_roadmap_data  # noqa: E402
from tracking.storage import load_json_object, save_json_object  # noqa: E402
from viz.data_builder import (  # noqa: E402
    build_dashboard_payload,
    build_demo_dashboard_payload,
    build_demo_workspace_state,
)
from viz.desktop import APP_ICON_PATH, DashboardApi, is_registered_obsidian_vault  # noqa: E402


def _extract_embedded_payload(html: str) -> dict[str, object]:
    match = re.search(
        r'<script id="cogni-data" type="application/json">(.*?)</script>',
        html,
        flags=re.DOTALL,
    )
    if match is None:
        raise AssertionError("Embedded cogni-data JSON script tag not found in HTML.")
    return json.loads(match.group(1))


def _make_due_cards(count: int, node_id: str) -> list[dict[str, object]]:
    return [
        {
            "id": f"card-20261221-{index:03d}",
            "node_id": node_id,
            "type": "concept",
            "front": f"Q{index} → ?",
            "back": f"A{index}",
            "fsrs": {
                "stability": None,
                "difficulty": None,
                "due": "2026-12-20",
                "state": "new",
                "reps": 0,
                "lapses": 0,
            },
        }
        for index in range(1, count + 1)
    ]


class DashboardSetupAndFlashcardsTests(unittest.TestCase):
    def test_dashboard_offline_html_csp_no_innerhtml_and_xss_escape(self) -> None:
        xss_payload = "</script><img src=x onerror=alert(1)>"
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="xss-goal",
                goals={"xss-goal": {"deadline": None, "desired_retention": 0.88, "why": xss_payload}},
            )
            seed_goal(
                tmp,
                "xss-goal",
                title=xss_payload,
                nodes=[make_roadmap_node("topic_one", "Topic One")],
                mastery_nodes={"topic_one": make_node_state("available")},
                cards=[
                    {
                        "id": "card-20261221-001",
                        "node_id": "topic_one",
                        "type": "concept",
                        "front": "Question?",
                        "back": xss_payload,
                        "fsrs": {
                            "stability": None,
                            "difficulty": None,
                            "due": "2026-12-20",
                            "state": "new",
                            "reps": 0,
                            "lapses": 0,
                        },
                    }
                ],
            )

            out_html = tmp / "dash.html"
            res = run_script("dashboard.py", ["--root", str(tmp), "--html", "-o", str(out_html)])
            self.assertEqual(res.returncode, 0, res.stderr)
            html = out_html.read_text(encoding="utf-8")
            self.assertIn("Content-Security-Policy", html)
            self.assertNotIn("innerHTML", html)
            self.assertNotIn("</script><img", html)
            html_without_svg_ns = html.replace("http://www.w3.org/2000/svg", "")
            self.assertNotIn("http://", html_without_svg_ns)
            self.assertNotIn("https://", html_without_svg_ns)
            self.assertIn(r"\u003c/script\u003e", html)
            self.assertIn("Карточки", html)
            self.assertIn("line-height: 1.5;", html)
            self.assertIn("window.pywebview.api", html)
            self.assertIn(".topbar {", html)
            self.assertIn(".statusbar {", html)
            self.assertIn(".traffic-lights {", html)
            self.assertIn("display: none;", html)
            self.assertIn('html[data-desktop="true"][data-frameless="true"] .traffic-lights', html)
            self.assertIn("window_start_drag", html)
            self.assertIn("window_start_resize", html)
            self.assertIn(".resize-handle", html)
            self.assertIn("#ff5f57", html)
            self.assertIn("#febc2e", html)
            self.assertIn("#28c840", html)
            self.assertIn("::-webkit-scrollbar", html)
            self.assertIn("scale(0.985)", html)
            self.assertIn("--bg-canvas: #0e1013;", html)
            self.assertIn("--bg-canvas: #f5f2eb;", html)
            self.assertIn("--accent: #42b893;", html)
            self.assertIn("--accent: #1f7a5c;", html)
            self.assertIn("--font-serif:", html)
            self.assertIn("--font-mono:", html)
            self.assertIn("overflow-x: hidden;", html)
            self.assertIn("overflow-wrap: anywhere;", html)
            self.assertIn("floating-toast", html)
            self.assertIn("popover-menu", html)
            self.assertIn("exam-sheet", html)
            self.assertIn("rating-deck", html)
            self.assertIn("inspector-close", html)
            self.assertIn('ev.key === "Escape"', html)
            self.assertIn("wasClick", html)
            self.assertNotIn('svgEl("title"', html)
            self.assertNotIn("pywebview-drag-region", html)
            head_before_style = html.split("<style", 1)[0]
            self.assertNotIn("data-desktop", head_before_style)
            self.assertNotIn("data-frameless", head_before_style)

    def test_app_icon_ico_is_valid_multires(self) -> None:
        self.assertTrue(APP_ICON_PATH.is_file(), f"Missing app icon: {APP_ICON_PATH}")
        data = APP_ICON_PATH.read_bytes()
        self.assertGreater(len(data), 100)
        self.assertEqual(data[:4], b"\x00\x00\x01\x00")
        frame_count = int.from_bytes(data[4:6], "little")
        self.assertGreaterEqual(frame_count, 4)

    def test_dashboard_static_flags_and_missing_pywebview_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="demo",
                goals={"demo": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "demo",
                title="Demo",
                nodes=[make_roadmap_node("topic_one", "Topic One")],
                mastery_nodes={"topic_one": make_node_state("available")},
                cards=_make_due_cards(2, "topic_one"),
            )

            default_html = tmp / "state" / "dashboard.html"
            no_open_res = run_script("dashboard.py", ["--root", str(tmp), "--no-open"])
            self.assertEqual(no_open_res.returncode, 0, no_open_res.stderr)
            self.assertTrue(default_html.is_file())

            out_html = tmp / "explicit.html"
            code = f"""
import importlib.abc, sys, types, webbrowser
sys.path.insert(0, {str(SCRIPTS_DIR)!r})

opened = []
webbrowser.open = lambda uri: opened.append(uri) or True

class BlockWebview(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname == "webview" or fullname.startswith("webview."):
            raise ModuleNotFoundError("No module named 'webview'", name="webview")
        return None

finder = BlockWebview()
sys.meta_path.insert(0, finder)
import dashboard
rc_missing = dashboard.main(["--root", {str(tmp)!r}])

# Simulate Linux WebKit2GTK backend failure inside webview.start.
sys.meta_path.remove(finder)
fake_webview = types.ModuleType("webview")
class _FakeEvents:
    def __init__(self):
        self.shown = _Event()
        self.loaded = _Event()
        self.maximized = _Event()
        self.restored = _Event()
class _Event:
    def __iadd__(self, fn):
        return self
class _FakeWindow:
    def __init__(self):
        self.events = _FakeEvents()
fake_webview.create_window = lambda *a, **kw: _FakeWindow()
def _boom(*a, **kw):
    raise RuntimeError("WebKit2GTK missing")
fake_webview.start = _boom
sys.modules["webview"] = fake_webview

rc_crash = dashboard.main(["--root", {str(tmp)!r}, "-o", {str(out_html)!r}])
rc_crash_desktop = dashboard.main(["--root", {str(tmp)!r}])
print(f"RCS={{rc_missing}},{{rc_crash}},{{rc_crash_desktop}}|OPENED={{len(opened)}}")
"""
            res = subprocess.run(
                [sys.executable, "-c", code],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("RCS=0,0,0|OPENED=2", res.stdout)
            self.assertIn("pywebview", res.stderr.lower())
            self.assertIn("webkit2gtk", res.stderr.lower())
            self.assertNotIn("Traceback", res.stderr)
            self.assertTrue(out_html.is_file())

    def test_demo_mode_in_memory_no_disk_writes_and_card_actions(self) -> None:
        today = date(2026, 12, 21)
        demo_state = build_demo_workspace_state(today)
        validation = validate_roadmap_data(demo_state["roadmap"], expected_goal_id=demo_state["goal_id"])
        self.assertTrue(validation["valid"], validation)

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            res = run_script(
                "dashboard.py",
                ["--root", str(tmp), "--demo", "--html", "--no-open", "--today", today.isoformat(), "--json"],
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(list(tmp.rglob("*")), [])

            summary = json.loads(res.stdout)
            output_path = Path(summary["output"])
            try:
                self.assertTrue(output_path.is_file())
                self.assertEqual(output_path.parent.resolve(), Path(tempfile.gettempdir()).resolve())
                html = output_path.read_text(encoding="utf-8")
                payload = _extract_embedded_payload(html)
                self.assertIs(payload["demo_mode"], True)
                self.assertIs(payload["profile_missing"], False)
                self.assertEqual(len(payload["goals"]), 1)
                goal = payload["goals"][0]
                self.assertGreaterEqual(len(goal["nodes"]), 10)
                self.assertLessEqual(len(goal["nodes"]), 12)
                statuses = {node["status"] for node in goal["nodes"]}
                self.assertTrue({"mastered", "in_progress", "available", "locked"}.issubset(statuses))
                self.assertEqual(len(goal["errors"]), 2)
                self.assertEqual(len(goal["due"]["cards"]), 3)
            finally:
                if output_path.is_file():
                    output_path.unlink()

            paths = resolve_paths(tmp)
            api = DashboardApi(paths, demo_mode=True, today_override=today, frameless=False)
            initial = api.get_payload()
            self.assertIs(initial["demo_mode"], True)
            self.assertIs(initial["frameless"], False)
            stamp_0 = api.get_state_stamp()["stamp"]
            goal_id = initial["selected_goal"]

            flagged_res = api.flag_card(goal_id, "card-demo-001", True)
            self.assertIs(flagged_res["flagged"], True)
            stamp_1 = api.get_state_stamp()["stamp"]
            self.assertNotEqual(stamp_1, stamp_0)
            card_001 = next(c for c in flagged_res["payload"]["goals"][0]["cards"] if c["id"] == "card-demo-001")
            self.assertIs(card_001["flagged_for_review"], True)
            self.assertEqual(card_001["reps"], 0)

            review_res = api.review_card(goal_id, "card-demo-001", 3)
            self.assertEqual(review_res["review"]["card_id"], "card-demo-001")
            self.assertEqual(len(review_res["payload"]["goals"][0]["due"]["cards"]), 2)
            self.assertEqual(list(tmp.rglob("*")), [])

    def test_empty_state_without_profile_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            out_html = tmp / "empty.html"
            res = run_script(
                "dashboard.py",
                ["--root", str(tmp), "--html", "-o", str(out_html), "--json"],
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            summary = json.loads(res.stdout)
            self.assertEqual(summary["goals_count"], 0)
            self.assertIsNone(summary["selected_goal"])

            html = out_html.read_text(encoding="utf-8")
            payload = _extract_embedded_payload(html)
            self.assertEqual(payload["goals"], [])
            self.assertIs(payload["profile_missing"], True)
            self.assertIn("emptyState", html)
            self.assertIn("empty-journal", html)
            self.assertIn("state/profile.json does not exist yet", html)
            self.assertIn("state/profile.json ещё не создан", html)

    def test_i18n_frameless_flag_and_card_flag_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="flag-goal",
                goals={"flag-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "flag-goal",
                title="Flag Goal",
                nodes=[make_roadmap_node("topic_one", "Topic One")],
                mastery_nodes={"topic_one": make_node_state("available")},
                cards=_make_due_cards(1, "topic_one"),
            )
            paths = resolve_paths(tmp)
            api_native = DashboardApi(paths, today_override=date(2026, 12, 21), frameless=False)
            api_frameless = DashboardApi(paths, today_override=date(2026, 12, 21), frameless=True)
            self.assertIs(api_native.get_payload()["frameless"], False)
            self.assertIs(api_frameless.get_payload()["frameless"], True)

            out_html = tmp / "ui.html"
            res = run_script("dashboard.py", ["--root", str(tmp), "--html", "-o", str(out_html)])
            self.assertEqual(res.returncode, 0, res.stderr)
            html = out_html.read_text(encoding="utf-8")
            for marker in (
                "const I18N",
                "ru: {",
                "en: {",
                "localStorage",
                "cognitutor_lang",
                "lang-toggle-btn",
                "theme-toggle-btn",
                "flag_card",
                "Flag for tutor",
                "Разобрать с ИИ",
                "color-scheme: light;",
                "color-scheme: dark;",
                "--bg-canvas: #0e1013;",
                "--bg-canvas: #f5f2eb;",
            ):
                self.assertIn(marker, html)

            before_cards = json.loads(paths.cards_path("flag-goal").read_text(encoding="utf-8"))
            fsrs_before = dict(before_cards["cards"][0]["fsrs"])

            with self.assertRaises(ValueError):
                api_native.flag_card("../escape", "card-20261221-001", True)
            with self.assertRaises(ValueError):
                api_native.flag_card("flag-goal", "card-20261221-001", "yes")  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                api_native.flag_card("flag-goal", "missing-card", True)

            flag_res = api_native.flag_card("flag-goal", "card-20261221-001", True)
            self.assertIs(flag_res["flagged"], True)
            after_cards = json.loads(paths.cards_path("flag-goal").read_text(encoding="utf-8"))
            self.assertIs(after_cards["cards"][0]["flagged_for_review"], True)
            self.assertEqual(after_cards["cards"][0]["fsrs"], fsrs_before)

            rebuilt = build_dashboard_payload(paths, today=date(2026, 12, 21))
            self.assertIs(rebuilt["goals"][0]["cards"][0]["flagged_for_review"], True)

    def test_schema_version_on_new_files_and_legacy_compatibility(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            setup_mod.ensure_workspace_layout(tmp, check_only=False)
            profile = json.loads((tmp / "state" / "profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile["schema_version"], SCHEMA_VERSION)

            new_path = tmp / "state" / "new_state.json"
            caller_data = {"cards": []}
            save_json_object(new_path, caller_data)
            self.assertNotIn("schema_version", caller_data)
            written = json.loads(new_path.read_text(encoding="utf-8"))
            self.assertEqual(written["schema_version"], SCHEMA_VERSION)

            legacy_path = tmp / "state" / "legacy.json"
            write_json(legacy_path, {"cards": []})
            loaded_legacy = load_json_object(legacy_path, "legacy")
            self.assertNotIn("schema_version", loaded_legacy)
            save_json_object(legacy_path, loaded_legacy)
            updated_legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
            self.assertEqual(updated_legacy, {"cards": []})

            for bad_version in (0, -1, True, "1"):
                bad_path = tmp / "state" / "bad.json"
                write_json(bad_path, {"schema_version": bad_version})
                with self.assertRaises(ValueError):
                    load_json_object(bad_path, "bad")

    def test_dashboard_pyw_launcher_forwards_args(self) -> None:
        pyw_path = SCRIPTS_DIR / "dashboard.pyw"
        self.assertTrue(pyw_path.is_file(), f"Missing launcher: {pyw_path}")
        loader = importlib.machinery.SourceFileLoader("dashboard_pyw_mod", str(pyw_path))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        launcher = importlib.util.module_from_spec(spec)
        loader.exec_module(launcher)

        fake_pythonw = SCRIPTS_DIR.parent / ".venv" / "Scripts" / "pythonw.exe"
        forwarded = ["--demo", "--goal", "demo-goal"]
        with (
            patch.object(launcher.sys, "platform", "win32"),
            patch.object(launcher, "_resolve_windows_pythonw", return_value=fake_pythonw),
            patch.object(launcher.sys, "executable", str(SCRIPTS_DIR / "python.exe")),
            patch.object(launcher.subprocess, "Popen") as mock_popen,
        ):
            rc = launcher.launch(forwarded)
        self.assertEqual(rc, 0)
        mock_popen.assert_called_once()
        cmd = mock_popen.call_args.args[0]
        self.assertEqual(cmd, [str(fake_pythonw), str(SCRIPTS_DIR / "dashboard.py"), *forwarded])

        import dashboard as dashboard_mod  # noqa: E402

        with (
            patch.object(launcher.sys, "platform", "linux"),
            patch.object(dashboard_mod, "main", return_value=0) as mock_main,
        ):
            rc_inline = launcher.launch(forwarded)
        self.assertEqual(rc_inline, 0)
        mock_main.assert_called_once_with(forwarded)

    def test_desktop_api_payload_stamp_and_review_card(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="api-goal",
                goals={
                    "api-goal": {"deadline": None, "desired_retention": 0.88, "why": "practice"},
                    "other-goal": {"deadline": None, "desired_retention": 0.90, "why": None},
                },
            )
            seed_goal(
                tmp,
                "api-goal",
                title="API Goal",
                nodes=[make_roadmap_node("topic_one", "Topic One")],
                mastery_nodes={"topic_one": make_node_state("available")},
                cards=_make_due_cards(2, "topic_one"),
            )
            seed_goal(
                tmp,
                "other-goal",
                title="Other Goal",
                nodes=[make_roadmap_node("topic_two", "Topic Two")],
                mastery_nodes={"topic_two": make_node_state("available")},
            )

            paths = resolve_paths(tmp)
            api = DashboardApi(paths, today_override=date(2026, 12, 21))

            payload = api.get_payload()
            self.assertTrue(payload["desktop_mode"])
            self.assertEqual(payload["selected_goal"], "api-goal")
            self.assertIsInstance(payload["state_stamp"], str)
            goal = payload["goals"][0]
            self.assertEqual(len(goal["due"]["cards"]), 2)
            self.assertEqual(goal["due"]["cards"][0]["back"], "A1")
            self.assertEqual(len(goal["cards"]), 2)

            switched = api.get_payload("other-goal")
            self.assertEqual(switched["selected_goal"], "other-goal")
            self.assertEqual(len(switched["goals"]), 2)

            stamp_initial = api.get_state_stamp()["stamp"]

            # Modify state/mastery.json and bump mtime explicitly to avoid FS granularity flakes.
            mastery_path = paths.mastery_path("api-goal")
            mastery_data = json.loads(mastery_path.read_text(encoding="utf-8"))
            mastery_data["nodes"]["topic_one"]["status"] = "in_progress"
            prev_mtime = mastery_path.stat().st_mtime_ns
            write_json(mastery_path, mastery_data)
            bumped_ns = prev_mtime + 2_000_000_000
            os.utime(mastery_path, ns=(bumped_ns, bumped_ns))

            stamp_after_state = api.get_state_stamp()["stamp"]
            self.assertNotEqual(stamp_after_state, stamp_initial)

            # Modify goals/roadmap.json and verify mtime detection covers goals/.
            roadmap_path = paths.roadmap_path("api-goal")
            roadmap_data = json.loads(roadmap_path.read_text(encoding="utf-8"))
            roadmap_data["title"] = "API Goal Updated"
            prev_roadmap_mtime = roadmap_path.stat().st_mtime_ns
            write_json(roadmap_path, roadmap_data)
            bumped_roadmap_ns = prev_roadmap_mtime + 2_000_000_000
            os.utime(roadmap_path, ns=(bumped_roadmap_ns, bumped_roadmap_ns))

            stamp_after_goal = api.get_state_stamp()["stamp"]
            self.assertNotEqual(stamp_after_goal, stamp_after_state)

            # Invalid inputs must be rejected without mutating cards.json.
            with self.assertRaises(ValueError):
                api.review_card("../escape", "card-20261221-001", 3)
            with self.assertRaises(ValueError):
                api.review_card("api-goal", "card-20261221-001", True)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                api.review_card("api-goal", "card-20261221-001", 5)
            with self.assertRaises(ValueError):
                api.review_card("api-goal", "missing-card", 3)

            review_res = api.review_card("api-goal", "card-20261221-001", 3)
            self.assertEqual(review_res["review"]["card_id"], "card-20261221-001")
            self.assertEqual(review_res["review"]["reps"], 1)
            self.assertGreater(review_res["review"]["interval_days"], 0)
            self.assertEqual(len(review_res["payload"]["goals"][0]["due"]["cards"]), 1)
            self.assertTrue(paths.cards_path("api-goal").with_name("cards.json.bak").is_file())

            persisted = json.loads(paths.cards_path("api-goal").read_text(encoding="utf-8"))
            reviewed_card = next(c for c in persisted["cards"] if c["id"] == "card-20261221-001")
            self.assertEqual(reviewed_card["fsrs"]["reps"], 1)
            self.assertNotEqual(reviewed_card["fsrs"]["state"], "new")

            # Already-reviewed card is no longer due today and must be rejected.
            with self.assertRaises(ValueError):
                api.review_card("api-goal", "card-20261221-001", 3)

    def test_desktop_api_window_controls(self) -> None:
        class FakeWindow:
            def __init__(self) -> None:
                self.calls: list[str] = []

            def minimize(self) -> None:
                self.calls.append("minimize")

            def maximize(self) -> None:
                self.calls.append("maximize")

            def restore(self) -> None:
                self.calls.append("restore")

            def destroy(self) -> None:
                self.calls.append("destroy")

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="win-goal",
                goals={"win-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "win-goal",
                nodes=[make_roadmap_node("topic_one", "Topic One")],
                mastery_nodes={"topic_one": make_node_state("available")},
            )
            api = DashboardApi(resolve_paths(tmp), today_override=date(2026, 12, 21))

            self.assertEqual(api.window_close(), {"ok": False, "closed": False})
            self.assertEqual(api.window_minimize(), {"ok": False, "minimized": False})
            self.assertEqual(api.window_toggle_maximize(), {"ok": False, "maximized": False})
            self.assertEqual(api.window_start_drag(), {"ok": False})
            self.assertEqual(api.window_start_resize("right"), {"ok": False, "edge": "right"})

            fake = FakeWindow()
            api._attach_window(fake)

            with patch("viz.desktop._dispatch_win32_nclbuttondown", return_value=True) as mock_dispatch:
                self.assertEqual(api.window_start_drag(), {"ok": True})
                mock_dispatch.assert_called_with(fake, 2)

                expected_ht = {
                    "left": 10,
                    "right": 11,
                    "top": 12,
                    "top-left": 13,
                    "top-right": 14,
                    "bottom": 15,
                    "bottom-left": 16,
                    "bottom-right": 17,
                }
                for edge, ht_code in expected_ht.items():
                    self.assertEqual(api.window_start_resize(edge), {"ok": True, "edge": edge})
                    mock_dispatch.assert_called_with(fake, ht_code)

                with self.assertRaises(ValueError):
                    api.window_start_resize("middle")

            self.assertEqual(api.window_minimize(), {"ok": True, "minimized": True})
            self.assertEqual(api.window_toggle_maximize(), {"ok": True, "maximized": True})
            self.assertEqual(api.window_toggle_maximize(), {"ok": True, "maximized": False})
            self.assertEqual(api.window_close(), {"ok": True, "closed": True})
            self.assertEqual(fake.calls, ["minimize", "maximize", "restore", "destroy"])

    def test_dashboard_rejects_directory_output_and_handles_cyclic_graph(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="cyclic",
                goals={"cyclic": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "cyclic",
                title="Cyclic",
                nodes=[
                    make_roadmap_node("node_a", "A", prerequisites=["node_b"]),
                    make_roadmap_node("node_b", "B", tier=1, prerequisites=["node_a"]),
                    make_roadmap_node("node_self", "Self", prerequisites=["node_self"]),
                ],
                mastery_nodes={
                    "node_a": make_node_state("available"),
                    "node_b": make_node_state("locked"),
                    "node_self": make_node_state("locked"),
                },
            )

            dir_res = run_script("dashboard.py", ["--root", str(tmp), "-o", str(tmp)])
            self.assertEqual(dir_res.returncode, 1)

            out_html = tmp / "cyclic.html"
            ok_res = run_script(
                "dashboard.py",
                ["--root", str(tmp), "--goal", "cyclic", "-o", str(out_html)],
                timeout=15,
            )
            self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
            self.assertTrue(out_html.is_file())
            self.assertIn("while (stack.length > 0)", out_html.read_text(encoding="utf-8"))

    def test_setup_initializes_empty_dir_and_protects_existing_profile(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            with self.assertRaises(FileNotFoundError):
                setup_mod.ensure_workspace_layout(tmp, check_only=True)

            created = setup_mod.ensure_workspace_layout(tmp, check_only=False)
            self.assertIn("state/profile.json", created)
            for rel_dir in setup_mod.REQUIRED_DIRS:
                self.assertTrue((tmp / rel_dir).is_dir(), rel_dir)

            profile_path = tmp / "state" / "profile.json"
            custom_profile = {
                "active_goal": "my-custom-goal",
                "default_desired_retention": 0.91,
                "goals": {"my-custom-goal": {"deadline": "2027-06-01", "desired_retention": 0.91, "why": "keep"}},
            }
            custom_text = json.dumps(custom_profile, indent=2)
            profile_path.write_text(custom_text, encoding="utf-8")

            second_run = setup_mod.ensure_workspace_layout(tmp, check_only=False)
            self.assertEqual(second_run, [])
            self.assertEqual(profile_path.read_text(encoding="utf-8"), custom_text)

    def test_flashcards_cli_default_daily_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="cards-goal",
                goals={"cards-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "cards-goal",
                nodes=[make_roadmap_node("topic_one", "Topic One")],
                mastery_nodes={"topic_one": make_node_state("available")},
                cards=_make_due_cards(25, "topic_one"),
            )

            res = run_script(
                "flashcards_cli.py",
                ["--root", str(tmp), "--today", "2026-12-21"],
                stdin_text="q\n",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Due: 20 / 25 (daily cap; use --limit 0 for all)", res.stdout)

    def test_flashcards_cli_limit_zero_unlimited(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="cards-goal",
                goals={"cards-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "cards-goal",
                nodes=[make_roadmap_node("topic_one", "Topic One")],
                mastery_nodes={"topic_one": make_node_state("available")},
                cards=_make_due_cards(25, "topic_one"),
            )

            res = run_script(
                "flashcards_cli.py",
                ["--root", str(tmp), "--today", "2026-12-21", "--limit", "0"],
                stdin_text="q\n",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Due: 25 / 25", res.stdout)
            self.assertNotIn("daily cap", res.stdout)

    def test_dashboard_payload_includes_phase1_fields_and_legacy_compat(self) -> None:
        today = date(2026, 12, 21)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="p1-goal",
                goals={"p1-goal": {"deadline": None, "desired_retention": 0.88, "why": "upgrade"}},
            )
            legacy_base = make_roadmap_node("base_topic", "Base Topic", exam_weight="high")
            rich_next = make_roadmap_node("next_topic", "Next Topic", tier=1, prerequisites=["base_topic"])
            rich_next.update(
                {
                    "why": "Builds on base",
                    "notes": "Roadmap fallback note",
                    "high_weight": True,
                    "tags": ["exam"],
                    "source_ref": {"file": "sources/user/ch1.pdf", "page": 4, "label": "Ch 1"},
                }
            )
            seed_goal(
                tmp,
                "p1-goal",
                title="Phase 1 Goal",
                nodes=[legacy_base, rich_next],
                mastery_nodes={
                    "base_topic": make_node_state("available", last_studied="2026-12-20"),
                    "next_topic": make_node_state(
                        "locked",
                        mental_model=["Key anchor from Feynman check"],
                        misconceptions=["Confused necessary and sufficient conditions"],
                    ),
                },
                cards=[
                    {
                        "id": "card-1",
                        "node_id": "base_topic",
                        "type": "concept",
                        "front": "Q1",
                        "back": "A1",
                        "flagged_for_review": True,
                        "fsrs": {
                            "stability": 3.5,
                            "difficulty": 5.1,
                            "due": "2026-12-21",
                            "state": "review",
                            "reps": 3,
                            "lapses": 0,
                            "last_review": "2026-12-18",
                        },
                    },
                    {
                        "id": "card-2",
                        "node_id": "next_topic",
                        "type": "concept",
                        "front": "Q2",
                        "back": "A2",
                        "fsrs": {
                            "stability": 1.2,
                            "difficulty": 6.0,
                            "due": "2026-12-24",
                            "state": "review",
                            "reps": 4,
                            "lapses": 2,
                            "last_review": "2026-12-19",
                        },
                    },
                ],
            )
            payload = build_dashboard_payload(resolve_paths(tmp), today=today)
            goal = payload["goals"][0]
            self.assertEqual(goal["flagged_cards_total"], 1)
            self.assertEqual(goal["red_flag_nodes_total"], 1)
            self.assertEqual(goal["fsrs_forecast"]["due_today"], 1)
            self.assertEqual([d["count"] for d in goal["fsrs_forecast"]["days"]], [1, 0, 0, 1, 0, 0, 0])
            self.assertEqual(goal["activity_stats"]["last_7d"]["cards_reviewed"], 2)
            self.assertIsNotNone(goal["anti_stupor"])
            self.assertEqual(goal["anti_stupor"]["node_id"], "base_topic")

            nodes_by_id = {n["id"]: n for n in goal["nodes"]}
            base_node = nodes_by_id["base_topic"]
            self.assertIsNone(base_node["why"])
            self.assertEqual(base_node["notes"], "")
            self.assertEqual(base_node["mental_model"], [])
            self.assertEqual(base_node["misconceptions"], [])
            self.assertEqual(base_node["source_ref"], [])
            self.assertIs(base_node["high_weight"], True)
            self.assertIs(base_node["has_flagged_cards"], True)
            self.assertIs(base_node["red_flag"], False)
            self.assertEqual(base_node["avg_card_stability"], 3.5)

            next_node = nodes_by_id["next_topic"]
            self.assertEqual(next_node["why"], "Builds on base")
            self.assertEqual(next_node["notes"], "Roadmap fallback note")
            self.assertEqual(next_node["mental_model"], ["Key anchor from Feynman check"])
            self.assertEqual(next_node["misconceptions"], ["Confused necessary and sufficient conditions"])
            self.assertEqual(next_node["unmastered_prerequisites"], ["base_topic"])
            self.assertEqual(next_node["compass_steps"], ["base_topic", "next_topic"])
            self.assertIs(next_node["red_flag"], True)
            self.assertIn("card_repeated_lapses", next_node["red_flag_reasons"])

            cards_by_id = {c["id"]: c for c in goal["cards"]}
            self.assertEqual(cards_by_id["card-1"]["stability"], 3.5)
            self.assertEqual(cards_by_id["card-1"]["difficulty"], 5.1)
            self.assertEqual(cards_by_id["card-1"]["last_review"], "2026-12-18")

    def test_roadmap_compass_anti_stupor_soft_inspector_and_no_canvas(self) -> None:
        canvas_asset = SCRIPTS_DIR / "viz" / "assets" / "graph_canvas.js"
        self.assertFalse(canvas_asset.exists(), f"Removed canvas asset must not exist: {canvas_asset}")

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="p2-goal",
                goals={"p2-goal": {"deadline": None, "desired_retention": 0.88, "why": "roadmap test"}},
            )
            base_node = make_roadmap_node("base_one", "Base One", tier=0, exam_weight="high")
            target_node = make_roadmap_node("target_two", "Target Two", tier=1, prerequisites=["base_one"])
            target_node.update(
                {
                    "why": "Core concept for exam",
                    "notes": "Remember edge case",
                    "high_weight": True,
                    "source_ref": {"file": "sources/user/guide.pdf", "page": 7, "label": "Guide"},
                }
            )
            seed_goal(
                tmp,
                "p2-goal",
                title="Phase 2 Goal",
                nodes=[base_node, target_node],
                mastery_nodes={
                    "base_one": make_node_state("available"),
                    "target_two": make_node_state("needs_review"),
                },
            )
            out_html = tmp / "phase2.html"
            res = run_script("dashboard.py", ["--root", str(tmp), "--html", "-o", str(out_html)])
            self.assertEqual(res.returncode, 0, res.stderr)
            html = out_html.read_text(encoding="utf-8")

            self.assertNotIn("innerHTML", html)
            self.assertNotIn("window.confirm", html)
            self.assertNotIn("window.prompt", html)
            html_without_svg_ns = html.replace("http://www.w3.org/2000/svg", "")
            self.assertNotIn("http://", html_without_svg_ns)
            self.assertNotIn("https://", html_without_svg_ns)

            for removed in (
                "/*__GRAPH_CANVAS_JS__*/",
                "createCanvasGraphController",
                "cognitutor_view_mode",
                "cognitutor_graph_style",
                "graph-style-popover",
                "cosmic-mode",
                "<canvas",
                "obsidian://",
            ):
                self.assertNotIn(removed, html, f"Removed Canvas/URI marker still present: {removed}")

            for marker in (
                "С чего начать",
                "Where to start",
                "triggerAntiStupor",
                "Компас",
                "Compass",
                "compassTargetId",
                "Зачем это нужно",
                "Рекомендуемая база",
                "Мои заметки",
                "Красный флаг",
                "Не начато",
                "Not started",
                "obsidian-export-btn",
                "obsidian-toast",
                "export_obsidian",
                "choose_obsidian_folder",
                "open_export_folder",
                "open_in_obsidian",
            ):
                self.assertIn(marker, html, f"Missing marker: {marker}")

    def test_desktop_api_card_node_edits_and_atomic_persistence(self) -> None:
        today = date(2026, 12, 21)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="edit-goal",
                goals={"edit-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            node = make_roadmap_node("topic_one", "Topic One")
            node["notes"] = "Roadmap initial note"
            seed_goal(
                tmp,
                "edit-goal",
                title="Edit Goal",
                nodes=[node],
                mastery_nodes={"topic_one": make_node_state("available")},
                cards=_make_due_cards(2, "topic_one"),
            )
            paths = resolve_paths(tmp)
            api = DashboardApi(paths, today_override=today, frameless=False)
            roadmap_before = paths.roadmap_path("edit-goal").read_text(encoding="utf-8")

            # Edit card front/back preserving FSRS schedule.
            edit_res = api.update_card("edit-goal", "card-20261221-001", "Edited Q", "Edited A")
            self.assertEqual(edit_res["front"], "Edited Q")
            self.assertEqual(edit_res["back"], "Edited A")
            self.assertTrue(paths.cards_path("edit-goal").with_name("cards.json.bak").is_file())
            self.assertEqual(list(paths.cards_path("edit-goal").parent.glob("*.tmp")), [])
            edited_card = next(
                c for c in edit_res["payload"]["goals"][0]["cards"] if c["id"] == "card-20261221-001"
            )
            self.assertEqual(edited_card["front"], "Edited Q")
            self.assertEqual(edited_card["state"], "new")

            with self.assertRaises(ValueError):
                api.update_card("edit-goal", "card-20261221-001", "   ", "A")
            with self.assertRaises(ValueError):
                api.update_card("../escape", "card-20261221-001", "Q", "A")

            # Delete card atomically.
            del_res = api.delete_card("edit-goal", "card-20261221-002")
            self.assertEqual(del_res["remaining_cards"], 1)
            self.assertEqual(len(del_res["payload"]["goals"][0]["cards"]), 1)
            with self.assertRaises(ValueError):
                api.delete_card("edit-goal", "card-20261221-002")

            # Save notes into mastery.json (never roadmap.json), including empty string clearing.
            note_res = api.update_node_notes("edit-goal", "topic_one", "Personal UI note")
            self.assertEqual(note_res["payload"]["goals"][0]["nodes"][0]["notes"], "Personal UI note")
            self.assertEqual(paths.roadmap_path("edit-goal").read_text(encoding="utf-8"), roadmap_before)
            self.assertTrue(paths.mastery_path("edit-goal").with_name("mastery.json.bak").is_file())

            clear_res = api.update_node_notes("edit-goal", "topic_one", "")
            self.assertEqual(clear_res["payload"]["goals"][0]["nodes"][0]["notes"], "")
            with self.assertRaises(ValueError):
                api.update_node_notes("edit-goal", "topic_one", 123)  # type: ignore[arg-type]

            # Manual status switch to mastered succeeds in desktop UI even without 6 gate flags.
            st_res = api.update_node_status("edit-goal", "topic_one", "mastered")
            self.assertEqual(st_res["payload"]["goals"][0]["nodes"][0]["status"], "mastered")
            with self.assertRaises(ValueError):
                api.update_node_status("edit-goal", "topic_one", "bogus_status")

        # Demo mode edits stay strictly in memory without touching disk.
        with tempfile.TemporaryDirectory() as demo_td:
            demo_root = Path(demo_td)
            demo_api = DashboardApi(resolve_paths(demo_root), demo_mode=True, today_override=today)
            demo_goal_id = demo_api.get_payload()["selected_goal"]
            demo_api.update_card(demo_goal_id, "card-demo-001", "Demo Q", "Demo A")
            demo_api.update_node_notes(demo_goal_id, "fastapi_routing", "In-memory note")
            demo_api.update_node_status(demo_goal_id, "pytest_fixtures", "mastered")
            demo_api.delete_card(demo_goal_id, "card-demo-002")
            self.assertEqual(list(demo_root.rglob("*")), [])

    def test_desktop_api_open_source_security_and_path_traversal(self) -> None:
        today = date(2026, 12, 21)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="src-goal",
                goals={
                    "src-goal": {"deadline": None, "desired_retention": 0.88, "why": None},
                    "other-goal": {"deadline": None, "desired_retention": 0.88, "why": None},
                },
            )
            seed_goal(
                tmp,
                "src-goal",
                nodes=[make_roadmap_node("topic_one", "Topic One")],
                mastery_nodes={"topic_one": make_node_state("available")},
            )
            seed_goal(
                tmp,
                "other-goal",
                nodes=[make_roadmap_node("topic_two", "Topic Two")],
                mastery_nodes={"topic_two": make_node_state("available")},
            )

            user_pdf = tmp / "sources" / "user" / "guide.pdf"
            user_pdf.parent.mkdir(parents=True, exist_ok=True)
            user_pdf.write_bytes(b"%PDF-1.4 demo")

            auto_md = tmp / "sources" / "auto" / "summary.md"
            auto_md.parent.mkdir(parents=True, exist_ok=True)
            auto_md.write_text("# Summary", encoding="utf-8")

            goal_doc = tmp / "goals" / "src-goal" / "notes.md"
            goal_doc.write_text("# Goal Notes", encoding="utf-8")

            other_doc = tmp / "goals" / "other-goal" / "secret.md"
            other_doc.write_text("# Other", encoding="utf-8")

            env_file = tmp / ".env"
            env_file.write_text("SECRET=1", encoding="utf-8")

            evil_exe = tmp / "sources" / "user" / "evil.bat"
            evil_exe.write_text("echo nope", encoding="utf-8")

            outside_file = tmp.parent / f"{tmp.name}_outside.pdf"
            outside_file.write_bytes(b"%PDF-1.4 outside")
            try:
                api = DashboardApi(resolve_paths(tmp), today_override=today)
                with patch("viz.desktop._launch_local_file") as mock_launch:
                    ok_user = api.open_source("src-goal", "sources/user/guide.pdf", 5)
                    self.assertIs(ok_user["ok"], True)
                    self.assertEqual(ok_user["page"], 5)
                    mock_launch.assert_called_with(user_pdf.resolve())

                    ok_short = api.open_source("src-goal", "guide.pdf")
                    self.assertIs(ok_short["ok"], True)
                    mock_launch.assert_called_with(user_pdf.resolve())

                    ok_auto = api.open_source("src-goal", "sources/auto/summary.md")
                    self.assertIs(ok_auto["ok"], True)
                    mock_launch.assert_called_with(auto_md.resolve())

                    ok_goal = api.open_source("src-goal", "goals/src-goal/notes.md")
                    self.assertIs(ok_goal["ok"], True)
                    mock_launch.assert_called_with(goal_doc.resolve())

                    blocked_paths = (
                        "../escape.pdf",
                        "sources/user/../../.env",
                        "state/profile.json",
                        ".env",
                        "goals/other-goal/secret.md",
                        "sources/user/evil.bat",
                        "C:\\Windows\\System32\\cmd.exe",
                        "/etc/passwd",
                        "sources/user/bad\x00.pdf",
                    )
                    for bad_path in blocked_paths:
                        with self.subTest(bad_path=bad_path):
                            with self.assertRaises((ValueError, FileNotFoundError)):
                                api.open_source("src-goal", bad_path)

                    # Symlink escape check (skipped if OS forbids creating symlinks without privilege).
                    link_path = tmp / "sources" / "user" / "escape_link.pdf"
                    symlink_created = False
                    try:
                        link_path.symlink_to(outside_file)
                        symlink_created = True
                    except OSError:
                        pass
                    if symlink_created:
                        with self.assertRaises(ValueError):
                            api.open_source("src-goal", "sources/user/escape_link.pdf")

                    # Demo mode never launches OS viewer.
                    demo_api = DashboardApi(resolve_paths(tmp), demo_mode=True, today_override=today)
                    demo_goal = demo_api.get_payload()["selected_goal"]
                    demo_res = demo_api.open_source(demo_goal, "sources/user/guide.pdf", 2)
                    self.assertIs(demo_res["ok"], False)
                    self.assertIs(demo_res["demo_mode"], True)
            finally:
                if outside_file.exists():
                    outside_file.unlink()

    def test_phase3_command_palette_filters_and_static_html_readonly(self) -> None:
        palette_asset = SCRIPTS_DIR / "viz" / "assets" / "command_palette.js"
        self.assertTrue(palette_asset.is_file(), f"Missing palette asset: {palette_asset}")

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="p3-goal",
                goals={"p3-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "p3-goal",
                title="Phase 3 Goal",
                nodes=[make_roadmap_node("topic_a", "Topic A")],
                mastery_nodes={"topic_a": make_node_state("available")},
                cards=_make_due_cards(1, "topic_a"),
            )
            out_html = tmp / "phase3.html"
            res = run_script("dashboard.py", ["--root", str(tmp), "--html", "-o", str(out_html)])
            self.assertEqual(res.returncode, 0, res.stderr)
            html = out_html.read_text(encoding="utf-8")

            self.assertNotIn("innerHTML", html)
            self.assertNotIn("window.confirm", html)
            self.assertNotIn("window.prompt", html)
            self.assertNotIn("/*__COMMAND_PALETTE_JS__*/", html)
            html_without_svg_ns = html.replace("http://www.w3.org/2000/svg", "")
            self.assertNotIn("http://", html_without_svg_ns)
            self.assertNotIn("https://", html_without_svg_ns)

            for marker in (
                "createCommandPalette",
                "buildPaletteActions",
                "sectionActions",
                "cmdk-open-btn",
                "Ctrl+K",
                "filter-red-flag-btn",
                "filter-flagged-btn",
                "filter-stale-btn",
                "hasActiveFilters",
                "isEditableTarget",
                "update_card",
                "delete_card",
                "update_node_notes",
                "update_node_status",
                "open_source",
                "inspector-status-select",
                "node-notes-input",
                "confirmDelete",
                "/*__DASHBOARD_CSS__*/",
                "/*__DASHBOARD_JS__*/",
            ):
                if marker.startswith("/*__"):
                    self.assertNotIn(marker, html, f"Unreplaced placeholder: {marker}")
                else:
                    self.assertIn(marker, html, f"Missing Phase 3 marker: {marker}")

    def test_phase4_katex_rich_content_forecast_onboarding_and_demo(self) -> None:
        assets_dir = SCRIPTS_DIR / "viz" / "assets"
        katex_dir = assets_dir / "katex"
        self.assertTrue((assets_dir / "rich_content.js").is_file())
        self.assertTrue((katex_dir / "katex.min.js").is_file())
        self.assertTrue((katex_dir / "katex.min.css").is_file())
        self.assertTrue((katex_dir / "LICENSE").is_file())
        self.assertEqual(len(list((katex_dir / "fonts").glob("*.woff2"))), 11)

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            demo_html = tmp / "demo_phase4.html"
            demo_res = run_script(
                "dashboard.py",
                ["--demo", "--html", "--no-open", "--today", "2026-12-21", "-o", str(demo_html), "--json"],
            )
            self.assertEqual(demo_res.returncode, 0, demo_res.stderr)
            demo_meta = json.loads(demo_res.stdout)
            self.assertEqual(demo_meta["selected_goal"], "demo-python-backend")
            html = demo_html.read_text(encoding="utf-8")
            self.assertIs(_extract_embedded_payload(html)["demo_mode"], True)

            self.assertIn("font-src 'self' data:;", html)
            self.assertIn("img-src 'self' data: blob: file:;", html)
            self.assertIn("data:font/woff2;base64,", html)
            for placeholder in ("/*__KATEX_CSS__*/", "/*__KATEX_JS__*/", "/*__RICH_CONTENT_JS__*/"):
                self.assertNotIn(placeholder, html)
            self.assertNotIn("innerHTML", html)
            html_without_svg_ns = html.replace("http://www.w3.org/2000/svg", "")
            self.assertNotIn("http://", html_without_svg_ns)
            self.assertNotIn("https://", html_without_svg_ns)

            for marker in (
                "renderRichContent",
                "cards-stats-widget",
                "forecast-svg",
                "empty-steps",
                "open-demo-btn",
                "exit-demo-btn",
                "Ментальная модель",
                "Mental model",
                "Выявленные ловушки и заблуждения",
                "Known pitfalls & misconceptions",
                "inspector-reasoning-list",
                "rating_intervals",
            ):
                self.assertIn(marker, html, f"Missing Phase 4 marker: {marker}")

            demo_payload = build_demo_dashboard_payload(date(2026, 12, 21))
            goal = demo_payload["goals"][0]
            self.assertEqual(len(goal["cards"]), 10)
            self.assertEqual(len(goal["due"]["cards"]), 3)
            self.assertEqual(goal["flagged_cards_total"], 1)
            self.assertEqual(goal["fsrs_forecast"]["due_today"], 3)
            self.assertEqual(goal["fsrs_forecast"]["overdue"], 2)
            self.assertEqual(goal["fsrs_forecast"]["total_7d"], 8)
            self.assertEqual([d["count"] for d in goal["fsrs_forecast"]["days"]], [3, 1, 2, 0, 1, 0, 1])
            self.assertTrue(goal["calibration"]["sufficient_data"])
            self.assertEqual(goal["calibration"]["total_samples"], 10)
            self.assertIn("assets/btree_lookup.svg", goal["inline_assets"])
            self.assertTrue(goal["inline_assets"]["assets/btree_lookup.svg"].startswith("data:image/svg+xml;base64,"))

            nodes_by_id = {n["id"]: n for n in goal["nodes"]}
            self.assertIs(nodes_by_id["git_workflows"]["stale_14d"], True)
            self.assertIs(nodes_by_id["fastapi_routing"]["red_flag"], True)
            self.assertIs(nodes_by_id["sqlalchemy_transactions"]["red_flag"], True)
            self.assertTrue(bool(nodes_by_id["sql_joins_indexes"]["why"]))
            self.assertTrue(bool(nodes_by_id["sql_joins_indexes"]["mental_model"]))
            self.assertTrue(bool(nodes_by_id["fastapi_routing"]["notes"]))
            self.assertTrue(bool(nodes_by_id["fastapi_routing"]["misconceptions"]))
            self.assertEqual(nodes_by_id["git_workflows"]["mental_model"], [])
            self.assertEqual(nodes_by_id["git_workflows"]["misconceptions"], [])
            self.assertTrue(bool(nodes_by_id["http_rest_basics"]["source_ref"]))
            self.assertIs(nodes_by_id["http_rest_basics"]["high_weight"], True)

            # Empty state onboarding check.
            empty_root = tmp / "empty_ws"
            empty_root.mkdir()
            empty_html = tmp / "empty_phase4.html"
            empty_res = run_script(
                "dashboard.py",
                ["--root", str(empty_root), "--html", "--no-open", "-o", str(empty_html)],
            )
            self.assertEqual(empty_res.returncode, 0, empty_res.stderr)
            empty_content = empty_html.read_text(encoding="utf-8")
            for marker in ("empty-steps", "Открыть Demo", "Open Demo"):
                self.assertIn(marker, empty_content, f"Missing Empty State marker: {marker}")

    def test_desktop_api_demo_switch_and_local_image_resolver(self) -> None:
        today = date(2026, 12, 21)
        tiny_png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="img-goal",
                goals={"img-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "img-goal",
                title="Image Goal",
                nodes=[make_roadmap_node("topic_img", "Topic Img")],
                mastery_nodes={"topic_img": make_node_state("available")},
                cards=[
                    {
                        "id": "card-img-1",
                        "node_id": "topic_img",
                        "type": "concept",
                        "front": "See ![diagram](sources/user/diag.png)",
                        "back": "Local SVG ![vec](sources/user/vec.svg)",
                        "fsrs": {
                            "stability": 2.0,
                            "difficulty": 5.0,
                            "due": today.isoformat(),
                            "state": "review",
                            "reps": 1,
                            "lapses": 0,
                        },
                    }
                ],
            )
            user_dir = tmp / "sources" / "user"
            user_dir.mkdir(parents=True, exist_ok=True)
            (user_dir / "diag.png").write_bytes(tiny_png)
            svg_ns = "http" + "://www.w3.org/2000/svg"
            (user_dir / "vec.svg").write_text(
                f'<svg xmlns="{svg_ns}" width="10" height="10"></svg>',
                encoding="utf-8",
            )
            (user_dir / "script.py").write_text("print(1)", encoding="utf-8")
            (user_dir / "huge.png").write_bytes(b"\x89PNG" + b"0" * (5 * 1024 * 1024 + 10))
            (tmp / ".env").write_text("SECRET=1", encoding="utf-8")

            paths = resolve_paths(tmp)
            live_payload = build_dashboard_payload(paths, today=today)
            inline = live_payload["goals"][0]["inline_assets"]
            self.assertIn("sources/user/diag.png", inline)
            self.assertIn("sources/user/vec.svg", inline)
            self.assertTrue(inline["sources/user/diag.png"].startswith("data:image/png;base64,"))
            self.assertTrue(inline["sources/user/vec.svg"].startswith("data:image/svg+xml;base64,"))

            api = DashboardApi(paths, today_override=today, demo_mode=False)
            ok_img = api.read_local_asset("img-goal", "sources/user/diag.png")
            self.assertIs(ok_img["ok"], True)
            self.assertTrue(ok_img["data_uri"].startswith("data:image/png;base64,"))

            for bad_path in (
                "../escape.png",
                "sources/user/../../.env",
                ".env",
                "state/profile.json",
                "sources/user/script.py",
                "sources/user/huge.png",
            ):
                with self.subTest(bad_path=bad_path):
                    with self.assertRaises((ValueError, FileNotFoundError)):
                        api.read_local_asset("img-goal", bad_path)

            # Live -> interactive demo preview -> back to live.
            self.assertIs(api.get_payload()["can_exit_demo"], False)
            entered = api.enter_demo_mode()
            self.assertIs(entered["demo_mode"], True)
            self.assertIs(entered["can_exit_demo"], True)
            demo_gid = entered["selected_goal"]
            demo_asset = api.read_local_asset(demo_gid, "assets/btree_lookup.svg")
            self.assertIs(demo_asset["ok"], True)
            self.assertTrue(demo_asset["data_uri"].startswith("data:image/svg+xml;base64,"))
            with self.assertRaises(FileNotFoundError):
                api.read_local_asset(demo_gid, "assets/missing.svg")
            exited = api.exit_demo_mode()
            self.assertIs(exited["demo_mode"], False)
            self.assertIs(exited["can_exit_demo"], False)
            self.assertEqual(exited["selected_goal"], "img-goal")

            # Started directly with --demo: can_exit_demo stays False.
            direct_demo = DashboardApi(paths, today_override=today, demo_mode=True)
            self.assertIs(direct_demo.get_payload()["can_exit_demo"], False)
            self.assertIs(direct_demo.exit_demo_mode()["demo_mode"], True)

    def test_desktop_api_obsidian_export_and_folder_security(self) -> None:
        today = date(2026, 12, 21)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            external_vault = tmp.parent / f"{tmp.name}_vault"
            outside_forbidden = tmp.parent / f"{tmp.name}_random_dir"
            external_vault.mkdir(parents=True, exist_ok=True)
            outside_forbidden.mkdir(parents=True, exist_ok=True)
            try:
                write_profile(
                    tmp,
                    active_goal="obs-goal",
                    goals={"obs-goal": {"deadline": None, "desired_retention": 0.88, "why": "vault"}},
                )
                seed_goal(
                    tmp,
                    "obs-goal",
                    title="Obsidian Goal",
                    nodes=[
                        make_roadmap_node("base_one", "Base One", tier=0),
                        make_roadmap_node("next_two", "Next Two", tier=1, prerequisites=["base_one"]),
                    ],
                    mastery_nodes={
                        "base_one": make_node_state("mastered"),
                        "next_two": make_node_state("available"),
                    },
                )
                paths = resolve_paths(tmp)
                api = DashboardApi(paths, today_override=today, demo_mode=False)

                # Default export goes inside exports/obsidian/<goal_id>/.
                res_default = api.export_obsidian("obs-goal")
                self.assertIs(res_default["ok"], True)
                self.assertEqual(res_default["exported_nodes"], 2)
                default_out = Path(res_default["output_dir"])
                self.assertEqual(default_out, (tmp / "exports" / "obsidian" / "obs-goal").resolve())
                self.assertTrue((default_out / "_MOC_obs-goal.md").is_file())
                self.assertTrue((default_out / ".obsidian" / "graph.json").is_file())

                # Mock native folder picker saving preference into profile.json.
                class FakeDialogWindow:
                    def create_file_dialog(self, _dialog_type: object, directory: str = "") -> tuple[str, ...]:
                        return (str(external_vault),)

                api._attach_window(FakeDialogWindow())
                chosen = api.choose_obsidian_folder("obs-goal")
                self.assertIs(chosen["ok"], True)
                self.assertIs(chosen["cancelled"], False)
                self.assertEqual(Path(chosen["path"]), external_vault.resolve())
                saved_profile = load_json_object(paths.profile_path, "profile")
                self.assertEqual(
                    saved_profile["goals"]["obs-goal"]["obsidian_export_dir"],
                    str(external_vault.resolve()),
                )

                res_vault = api.export_obsidian("obs-goal")
                self.assertEqual(Path(res_vault["output_dir"]), external_vault.resolve())

                mock_cfg = tmp / "obsidian.json"
                mock_cfg.write_text(
                    json.dumps({"vaults": {"v1": {"path": str(external_vault.resolve())}}}),
                    encoding="utf-8",
                )
                with patch("viz.desktop._get_obsidian_config_path", return_value=mock_cfg), patch(
                    "viz.desktop._launch_local_file"
                ) as mock_open_dir, patch(
                    "viz.desktop._launch_obsidian_uri"
                ) as mock_open_uri:
                    open_res = api.open_export_folder(str(external_vault))
                    self.assertIs(open_res["ok"], True)
                    mock_open_dir.assert_called_with(external_vault.resolve())

                    uri_res = api.open_in_obsidian(str(external_vault))
                    self.assertIs(uri_res["ok"], True)
                    self.assertIs(uri_res["registered"], True)
                    self.assertIs(uri_res["opened_folder"], False)
                    self.assertTrue(uri_res["uri"].startswith("obsidian://open?path="))
                    self.assertFalse(uri_res["uri"].startswith("obsidian://open/"))
                    self.assertTrue(uri_res["uri"].endswith("_MOC_obs-goal.md"))
                    mock_open_uri.assert_called_with(uri_res["uri"])

                    with self.assertRaises(ValueError):
                        api.open_export_folder(str(outside_forbidden))
                    with self.assertRaises(ValueError):
                        api.open_in_obsidian(str(outside_forbidden))

                # Demo export writes strictly under exports/obsidian/demo/, never touching goals/ or state/.
                demo_root = tmp / "demo_ws"
                demo_root.mkdir()
                demo_api = DashboardApi(resolve_paths(demo_root), today_override=today, demo_mode=True)
                demo_gid = demo_api.get_payload()["selected_goal"]
                demo_exp = demo_api.export_obsidian(demo_gid)
                self.assertIs(demo_exp["demo_mode"], True)
                self.assertEqual(
                    Path(demo_exp["output_dir"]),
                    (demo_root / "exports" / "obsidian" / "demo").resolve(),
                )
                self.assertFalse((demo_root / "goals").exists())
                self.assertFalse((demo_root / "state").exists())
            finally:
                import shutil

                shutil.rmtree(external_vault, ignore_errors=True)
                shutil.rmtree(outside_forbidden, ignore_errors=True)

    def test_obsidian_vault_registry_detection_and_unregistered_fallback(self) -> None:
        today = date(2026, 12, 21)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            vault_root = tmp / "my_vault"
            nested_export = vault_root / "CogniTutor" / "reg-goal"
            sibling_vault = tmp / "my_vault2"
            unregistered_dir = tmp / "exports" / "obsidian" / "unreg-goal"
            vault_root.mkdir(parents=True)
            sibling_vault.mkdir(parents=True)

            mock_cfg = tmp / "obsidian.json"
            mock_cfg.write_text(
                json.dumps({"vaults": {"abc123": {"path": str(vault_root.resolve())}}}),
                encoding="utf-8",
            )
            self.assertIs(is_registered_obsidian_vault(vault_root, mock_cfg), True)
            self.assertIs(is_registered_obsidian_vault(nested_export, mock_cfg), True)
            self.assertIs(is_registered_obsidian_vault(sibling_vault, mock_cfg), False)
            self.assertIs(is_registered_obsidian_vault(unregistered_dir, mock_cfg), False)
            self.assertIs(is_registered_obsidian_vault(vault_root, tmp / "missing.json"), False)

            corrupt_cfg = tmp / "corrupt.json"
            corrupt_cfg.write_text("{not-json", encoding="utf-8")
            self.assertIs(is_registered_obsidian_vault(vault_root, corrupt_cfg), False)

            write_profile(
                tmp,
                active_goal="reg-goal",
                goals={
                    "reg-goal": {"deadline": None, "desired_retention": 0.88, "why": None},
                    "unreg-goal": {"deadline": None, "desired_retention": 0.88, "why": None},
                },
            )
            seed_goal(
                tmp,
                "reg-goal",
                title="Registered Goal",
                nodes=[make_roadmap_node("t1", "Topic One")],
                mastery_nodes={"t1": make_node_state("available")},
            )
            seed_goal(
                tmp,
                "unreg-goal",
                title="Unregistered Goal",
                nodes=[make_roadmap_node("t2", "Topic Two")],
                mastery_nodes={"t2": make_node_state("available")},
            )

            api = DashboardApi(resolve_paths(tmp), today_override=today, demo_mode=False)
            unreg_exp = api.export_obsidian("unreg-goal")
            reg_exp = api.export_obsidian("reg-goal", out_dir=str(nested_export))

            with patch("viz.desktop._get_obsidian_config_path", return_value=mock_cfg), patch(
                "viz.desktop._launch_local_file"
            ) as mock_open_dir, patch(
                "viz.desktop._launch_obsidian_uri"
            ) as mock_open_uri:
                # Unregistered folder: never invokes obsidian://, opens folder in file manager.
                fb = api.open_in_obsidian(unreg_exp["moc_path"])
                self.assertIs(fb["ok"], True)
                self.assertIs(fb["registered"], False)
                self.assertIs(fb["opened_folder"], True)
                self.assertIsNone(fb["uri"])
                mock_open_uri.assert_not_called()
                mock_open_dir.assert_called_once_with(Path(unreg_exp["output_dir"]).resolve())

                # Nested folder inside registered vault: opens _MOC_reg-goal.md via obsidian://open?path=...
                mock_open_dir.reset_mock()
                ok_reg = api.open_in_obsidian(reg_exp["output_dir"])
                self.assertIs(ok_reg["ok"], True)
                self.assertIs(ok_reg["registered"], True)
                self.assertIs(ok_reg["opened_folder"], False)
                self.assertTrue(ok_reg["uri"].startswith("obsidian://open?path="))
                self.assertFalse(ok_reg["uri"].startswith("obsidian://open/"))
                self.assertTrue(ok_reg["uri"].endswith("_MOC_reg-goal.md"))
                mock_open_dir.assert_not_called()
                mock_open_uri.assert_called_once_with(ok_reg["uri"])

            out_html = tmp / "obs_hint.html"
            res = run_script("dashboard.py", ["--root", str(tmp), "--html", "-o", str(out_html)])
            self.assertEqual(res.returncode, 0, res.stderr)
            html = out_html.read_text(encoding="utf-8")
            self.assertIn("obsidian.notRegistered", html)
            self.assertNotIn("obsidian://", html)

    def test_renderer_xss_csp_nonce_and_asset_sanitization(self) -> None:
        from viz.renderer import escape_html, render_dashboard_html

        xss_img = "<img src=x onerror=alert(1)>"
        xss_script = "<script>window.pywebview</script>"
        xss_svg = "<svg onload=alert(1)>"
        xss_js_uri = "javascript:alert(1)"
        xss_md_img = "![x](javascript:alert(1))"

        self.assertEqual(
            escape_html(xss_img),
            "&lt;img src=x onerror=alert(1)&gt;",
        )

        safe_png = (
            "data:image/png;base64,"
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        payload = {
            "generated_at": "2026-12-23",
            "active_goal": "sec-goal",
            "selected_goal": "sec-goal",
            "profile_missing": False,
            "goals": [
                {
                    "goal_id": "sec-goal",
                    "title": f"Sec {xss_script}",
                    "domain": "universal",
                    "deadline": None,
                    "days_left": None,
                    "desired_retention": 0.88,
                    "why": xss_svg,
                    "format_constraints": [],
                    "status_counts": {
                        "mastered": 0,
                        "provisional": 0,
                        "in_progress": 0,
                        "available": 1,
                        "needs_review": 0,
                        "locked": 0,
                        "total": 1,
                    },
                    "error_summary": {
                        "total": 0,
                        "open": 0,
                        "resolved": 0,
                        "hypercorrection_open": 0,
                        "by_type": {"slip": 0, "lapse": 0, "rule": 0, "knowledge": 0},
                    },
                    "due": {"date": "2026-12-23", "goal_id": "sec-goal", "errors": [], "nodes": [], "cards": []},
                    "nodes": [
                        {
                            "id": "n1",
                            "title": xss_img,
                            "tier": 0,
                            "exam_weight": "high",
                            "high_weight": True,
                            "why": f"{xss_img} {xss_js_uri}",
                            "notes": f"{xss_script} {xss_md_img}",
                            "mental_model": [xss_svg],
                            "misconceptions": [xss_img],
                            "source_ref": [],
                            "tags": [],
                            "target_bloom": "apply",
                            "prerequisites": [],
                            "unmastered_prerequisites": [],
                            "compass_steps": ["n1"],
                            "dependents": [],
                            "sources_user": [],
                            "sources_auto": [],
                            "benchmark_refs": [],
                            "status": "available",
                            "level": "novice",
                            "bkt_p_mastery": 0.0,
                            "attempts_in_window": 0,
                            "consecutive_correct": 0,
                            "wheel_spinning": False,
                            "red_flag": False,
                            "red_flag_reasons": [],
                            "has_flagged_cards": False,
                            "flagged_cards_count": 0,
                            "due_cards_count": 0,
                            "open_errors_count": 0,
                            "avg_card_stability": None,
                            "days_since_activity": None,
                            "stale_14d": False,
                            "last_studied": None,
                            "next_review": None,
                            "in_outer_fringe": True,
                            "gate": {
                                "delayed_24h": False,
                                "serial_3_or_bkt": False,
                                "interleaved_transfer": False,
                                "solo_depth": False,
                                "cbm_c3": False,
                                "format_ok": False,
                            },
                        }
                    ],
                    "edges": [],
                    "errors": [],
                    "cards": [
                        {
                            "id": "c1",
                            "node_id": "n1",
                            "type": "concept",
                            "front": f"{xss_img} {xss_script}",
                            "back": f"{xss_svg} {xss_md_img}",
                            "state": "new",
                            "due": "2026-12-23",
                            "reps": 0,
                            "lapses": 0,
                            "stability": None,
                            "difficulty": None,
                            "last_review": None,
                            "is_due": False,
                            "flagged_for_review": False,
                        }
                    ],
                    "cards_total": 1,
                    "flagged_cards_total": 0,
                    "red_flag_nodes_total": 0,
                    "anti_stupor": None,
                    "fsrs_forecast": {"due_today": 0, "overdue": 0, "days": [], "max_day_count": 0, "total_7d": 0},
                    "activity_stats": {"last_7d": {}, "last_14d": {}},
                    "inline_assets": {
                        "sources/user/ok.png": safe_png,
                        "sources/user/bad.html": "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
                        "sources/user/evil.png": "https" + "://evil.example/a.png",
                        "../escape.png": safe_png,
                    },
                }
            ],
        }

        html1 = render_dashboard_html(payload)
        html2 = render_dashboard_html(payload)

        # Executable XSS tags must never appear unescaped in HTML.
        self.assertNotIn(xss_img, html1)
        self.assertNotIn(xss_script, html1)
        self.assertNotIn(xss_svg, html1)

        # Inline assets sanitizer must keep only validated relative local image data URIs.
        embedded = _extract_embedded_payload(html1)
        inlined = embedded["goals"][0]["inline_assets"]
        self.assertEqual(list(inlined.keys()), ["sources/user/ok.png"])

        # Strict CSP with unique per-render script nonce and no unsafe-eval / script unsafe-inline.
        csp_match1 = re.search(
            r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">',
            html1,
        )
        csp_match2 = re.search(
            r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">',
            html2,
        )
        self.assertIsNotNone(csp_match1)
        self.assertIsNotNone(csp_match2)
        csp1 = csp_match1.group(1)
        csp2 = csp_match2.group(1)
        for directive in (
            "default-src 'none'",
            "object-src 'none'",
            "base-uri 'none'",
            "connect-src 'none'",
            "font-src 'self' data:",
            "img-src 'self' data: blob: file:",
            "style-src 'unsafe-inline'",
        ):
            self.assertIn(directive, csp1)
        self.assertNotIn("unsafe-eval", csp1)
        self.assertNotIn("script-src 'unsafe-inline'", csp1)

        nonce_match1 = re.search(r"script-src 'nonce-([^']+)'", csp1)
        nonce_match2 = re.search(r"script-src 'nonce-([^']+)'", csp2)
        self.assertIsNotNone(nonce_match1)
        self.assertIsNotNone(nonce_match2)
        nonce1 = nonce_match1.group(1)
        nonce2 = nonce_match2.group(1)
        self.assertNotEqual(nonce1, nonce2)
        self.assertEqual(html1.count(f'<script nonce="{nonce1}">'), 4)
        self.assertIn("isSafeImageDataUri", html1)
        self.assertIn("escapeHtml", html1)
        self.assertIn("notesDirty", html1)

    def test_light_theme_accent_contrast_wcag_aa(self) -> None:
        def _rel_lum(hex_color: str) -> float:
            raw = hex_color.lstrip("#")
            channels = [int(raw[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
            linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

        def _contrast(fg: str, bg: str) -> float:
            l1, l2 = sorted((_rel_lum(fg), _rel_lum(bg)), reverse=True)
            return (l1 + 0.05) / (l2 + 0.05)

        css = (SCRIPTS_DIR / "viz" / "assets" / "dashboard.css").read_text(encoding="utf-8")
        match = re.search(r'\[data-theme="light"\]\s*\{([^}]+)\}', css)
        self.assertIsNotNone(match)
        light_block = match.group(1)
        self.assertNotIn("#42b893", light_block.lower())

        accent_match = re.search(r"--accent:\s*(#[0-9a-fA-F]{6})", light_block)
        self.assertIsNotNone(accent_match)
        accent = accent_match.group(1).lower()
        self.assertEqual(accent, "#1f7a5c")
        self.assertGreaterEqual(_contrast(accent, "#f5f2eb"), 4.5)
        self.assertGreaterEqual(_contrast(accent, "#fbf9f4"), 4.5)

    def test_desktop_api_merges_external_mastery_edits(self) -> None:
        today = date(2026, 12, 21)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="merge-goal",
                goals={"merge-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "merge-goal",
                nodes=[
                    make_roadmap_node("node_a", "Node A"),
                    make_roadmap_node("node_b", "Node B"),
                ],
                mastery_nodes={
                    "node_a": make_node_state("available"),
                    "node_b": make_node_state("available"),
                },
            )
            paths = resolve_paths(tmp)
            api = DashboardApi(paths, today_override=today, demo_mode=False)

            # Simulate UI loading mastery before an agent updates another node and a different field on node_a.
            stale_mastery = json.loads(paths.mastery_path("merge-goal").read_text(encoding="utf-8"))
            disk_mastery = json.loads(paths.mastery_path("merge-goal").read_text(encoding="utf-8"))
            disk_mastery["revision"] = 1
            disk_mastery["nodes"]["node_a"]["bkt_p_mastery"] = 0.65
            disk_mastery["nodes"]["node_b"]["status"] = "in_progress"
            write_json(paths.mastery_path("merge-goal"), disk_mastery)

            with patch.object(api, "_load_mastery_context", return_value=stale_mastery):
                api.update_node_notes("merge-goal", "node_a", "My fresh note")

            saved = json.loads(paths.mastery_path("merge-goal").read_text(encoding="utf-8"))
            self.assertEqual(saved["revision"], 2)
            self.assertEqual(saved["nodes"]["node_a"]["notes"], "My fresh note")
            self.assertEqual(saved["nodes"]["node_a"]["bkt_p_mastery"], 0.65)
            self.assertEqual(saved["nodes"]["node_b"]["status"], "in_progress")


if __name__ == "__main__":
    unittest.main()
