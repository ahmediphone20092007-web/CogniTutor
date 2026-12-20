"""Tests for dashboard.py, setup.py, and flashcards_cli.py."""

from __future__ import annotations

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
from viz.data_builder import build_dashboard_payload, build_demo_workspace_state  # noqa: E402
from viz.desktop import APP_ICON_PATH, DashboardApi  # noqa: E402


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
            self.assertIn("line-height: 1.35;", html)
            self.assertIn("window.pywebview.api", html)
            self.assertIn(".macos-titlebar {", html)
            self.assertIn("display: none;", html)
            self.assertIn('html[data-desktop="true"][data-frameless="true"] .macos-titlebar', html)
            self.assertIn("window_start_drag", html)
            self.assertIn("window_start_resize", html)
            self.assertIn(".resize-handle", html)
            self.assertIn("#ff5f57", html)
            self.assertIn("#febc2e", html)
            self.assertIn("#28c840", html)
            self.assertIn("::-webkit-scrollbar", html)
            self.assertIn("scale(0.97)", html)
            self.assertIn("#5b9bd5", html)
            self.assertIn("#3f9b78", html)
            self.assertIn("overflow-x: hidden;", html)
            self.assertIn("overflow-wrap: anywhere;", html)
            self.assertIn("toggle-switch", html)
            self.assertIn("inspector-close", html)
            self.assertIn('ev.key === "Escape"', html)
            self.assertIn("wasClick", html)
            self.assertIn("titlebar-logo", html)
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
            self.assertIn("No learning goals yet", html)
            self.assertIn("Учебных целей пока нет", html)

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
                "lang-switch",
                "flag_card",
                "Flag for tutor",
                "Разобрать с ИИ",
                "color-scheme: light;",
                "color-scheme: dark;",
                "--node-fill-active:",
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


if __name__ == "__main__":
    unittest.main()
