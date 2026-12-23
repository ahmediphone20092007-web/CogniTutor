"""Tests for scripts/tracker.py and atomic tracking storage."""

from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

from tests.helpers import (
    ensure_scripts_on_path,
    make_node_state,
    make_roadmap_node,
    run_script,
    seed_goal,
    write_json,
    write_profile,
)

ensure_scripts_on_path()

from tracking.fsrs_adapter import preview_card_intervals  # noqa: E402
from tracking.mutations import (  # noqa: E402
    apply_node_update,
    delete_card_record,
    update_card_record,
)
from tracking.queries import (  # noqa: E402
    collect_due_cards,
    compute_activity_stats,
    compute_anti_stupor_step,
    compute_compass_path,
    compute_fsrs_forecast,
    compute_node_health_metrics,
    is_node_high_weight,
    normalize_source_refs,
    resolve_effective_exam_weight,
    resolve_node_notes,
    validate_roadmap_data,
)


def _due_card(card_id: str, node_id: str, due: str = "2026-12-20") -> dict[str, object]:
    return {
        "id": card_id,
        "node_id": node_id,
        "type": "concept",
        "front": f"Question {card_id}",
        "back": f"Answer {card_id}",
        "fsrs": {
            "stability": None,
            "difficulty": None,
            "due": due,
            "state": "new",
            "reps": 0,
            "lapses": 0,
        },
    }


class TrackerTests(unittest.TestCase):
    def test_cold_start_brief_without_profile(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            res = run_script("tracker.py", ["--root", str(tmp), "brief"])
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("NO_PROFILE: run scripts/setup.py or goal-init", res.stdout)
            self.assertNotIn("Traceback", res.stdout + res.stderr)

            res_json = run_script("tracker.py", ["--root", str(tmp), "brief", "--json"])
            self.assertEqual(res_json.returncode, 0, res_json.stderr)
            self.assertEqual(json.loads(res_json.stdout)["status"], "no_profile")

    def test_multigoal_and_path_traversal_protection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="math-goal",
                goals={
                    "math-goal": {"deadline": None, "desired_retention": 0.88, "why": "exam"},
                    "code-goal": {"deadline": None, "desired_retention": 0.90, "why": "backend"},
                },
            )
            seed_goal(
                tmp,
                "math-goal",
                title="Math",
                domain="stem_math",
                nodes=[make_roadmap_node("arith_fractions", "Fractions", exam_weight="high")],
                mastery_nodes={"arith_fractions": make_node_state("available")},
                cards=[_due_card("card-20261221-001", "arith_fractions")],
            )
            seed_goal(
                tmp,
                "code-goal",
                title="Code",
                domain="programming",
                nodes=[make_roadmap_node("py_dicts", "Dicts")],
                mastery_nodes={"py_dicts": make_node_state("provisional", last_studied="2026-12-19")},
                cards=[_due_card("card-20261221-002", "py_dicts")],
            )

            goals_res = run_script("tracker.py", ["--root", str(tmp), "goals", "--json"])
            self.assertEqual(goals_res.returncode, 0, goals_res.stderr)
            goals_payload = json.loads(goals_res.stdout)
            self.assertEqual(goals_payload["active_goal"], "math-goal")
            self.assertEqual(goals_payload["count"], 2)

            due_one = run_script(
                "tracker.py",
                ["--root", str(tmp), "due", "--goal", "code-goal", "--today", "2026-12-21", "--json"],
            )
            self.assertEqual(due_one.returncode, 0, due_one.stderr)
            one_payload = json.loads(due_one.stdout)
            self.assertEqual(one_payload["goal_id"], "code-goal")
            self.assertEqual(len(one_payload["cards"]), 1)
            self.assertEqual(len(one_payload["nodes"]), 1)

            due_all = run_script(
                "tracker.py",
                ["--root", str(tmp), "due", "--all-goals", "--today", "2026-12-21", "--json"],
            )
            self.assertEqual(due_all.returncode, 0, due_all.stderr)
            all_payload = json.loads(due_all.stdout)
            self.assertEqual(all_payload["totals"]["cards"], 2)
            self.assertEqual(all_payload["totals"]["nodes"], 1)

            switch_res = run_script("tracker.py", ["--root", str(tmp), "switch-goal", "code-goal", "--json"])
            self.assertEqual(switch_res.returncode, 0, switch_res.stderr)
            self.assertEqual(json.loads(switch_res.stdout)["active_goal"], "code-goal")
            profile_on_disk = json.loads((tmp / "state" / "profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile_on_disk["active_goal"], "code-goal")

            for bad_goal in ("../escape", "foo/bar"):
                res_switch = run_script("tracker.py", ["--root", str(tmp), "switch-goal", bad_goal])
                self.assertEqual(res_switch.returncode, 1, bad_goal)
                res_due = run_script("tracker.py", ["--root", str(tmp), "due", "--goal", bad_goal])
                self.assertEqual(res_due.returncode, 1, bad_goal)

    def test_context_record_step_and_add_card(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="math-goal",
                goals={"math-goal": {"deadline": None, "desired_retention": 0.88, "why": "prep"}},
            )
            seed_goal(
                tmp,
                "math-goal",
                nodes=[
                    make_roadmap_node("arith_fractions", "Fractions"),
                    make_roadmap_node("alg_linear", "Linear", tier=1, prerequisites=["arith_fractions"]),
                ],
                mastery_nodes={
                    "arith_fractions": make_node_state("available"),
                    "alg_linear": make_node_state("locked"),
                },
            )

            ctx_res = run_script("tracker.py", ["--root", str(tmp), "context", "arith_fractions", "--json"])
            self.assertEqual(ctx_res.returncode, 0, ctx_res.stderr)
            self.assertEqual(json.loads(ctx_res.stdout)["id"], "arith_fractions")

            step_res = run_script(
                "tracker.py",
                [
                    "--root",
                    str(tmp),
                    "record-step",
                    "arith_fractions",
                    "--correct",
                    "false",
                    "--cbm",
                    "3",
                    "--status",
                    "in_progress",
                    "--gate-true",
                    "format_ok",
                    "--error-type",
                    "rule",
                    "--what",
                    "Added denominators",
                    "--cause",
                    "Confused addition with multiplication",
                    "--fix",
                    "Find common denominator first",
                    "--today",
                    "2026-12-21",
                    "--json",
                ],
            )
            self.assertEqual(step_res.returncode, 0, step_res.stderr)
            step_payload = json.loads(step_res.stdout)
            self.assertEqual(step_payload["bkt"]["result"], "wrong")
            self.assertEqual(step_payload["node_changes"]["status"]["new"], "in_progress")
            self.assertIs(step_payload["node_changes"]["gate.format_ok"]["new"], True)
            self.assertEqual(step_payload["error"]["cbm_confidence"], 3)
            self.assertEqual(step_payload["error"]["hypercorrection_due"], "2026-12-28")

            card_res = run_script(
                "tracker.py",
                [
                    "--root",
                    str(tmp),
                    "add-card",
                    "arith_fractions",
                    "--front",
                    "1/2 + 1/3 = ?",
                    "--back",
                    "5/6",
                    "--type",
                    "contrast",
                    "--today",
                    "2026-12-21",
                    "--json",
                ],
            )
            self.assertEqual(card_res.returncode, 0, card_res.stderr)
            cards_on_disk = json.loads(
                (tmp / "state" / "goals" / "math-goal" / "cards.json").read_text(encoding="utf-8")
            )
            self.assertEqual(len(cards_on_disk["cards"]), 1)
            self.assertEqual(cards_on_disk["cards"][0]["type"], "contrast")

    def test_unknown_node_id_close_match_hint(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="math-goal",
                goals={"math-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "math-goal",
                nodes=[
                    make_roadmap_node("arith_fractions", "Fractions"),
                    make_roadmap_node("alg_linear", "Linear", tier=1, prerequisites=["arith_fractions"]),
                ],
                mastery_nodes={
                    "arith_fractions": make_node_state("available"),
                    "alg_linear": make_node_state("locked"),
                },
            )

            cases = (
                (["--root", str(tmp), "context", "arith_fraction"], "arith_fractions"),
                (["--root", str(tmp), "record-step", "alg_linar", "--correct", "true"], "alg_linear"),
            )
            for args, expected_suggestion in cases:
                res = run_script("tracker.py", args)
                self.assertEqual(res.returncode, 1, args)
                lines = [line for line in res.stderr.splitlines() if line.strip()]
                self.assertEqual(len(lines), 1, res.stderr)
                self.assertIn("Did you mean:", lines[0])
                self.assertIn(expected_suggestion, lines[0])

    def test_atomic_json_write_creates_bak_without_tmp(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="math-goal",
                goals={"math-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "math-goal",
                nodes=[make_roadmap_node("arith_fractions", "Fractions")],
                mastery_nodes={"arith_fractions": make_node_state("available")},
            )

            res = run_script(
                "tracker.py",
                ["--root", str(tmp), "update-bkt", "arith_fractions", "--correct", "--today", "2026-12-21"],
            )
            self.assertEqual(res.returncode, 0, res.stderr)

            mastery_path = tmp / "state" / "goals" / "math-goal" / "mastery.json"
            bak_path = mastery_path.with_name("mastery.json.bak")
            self.assertTrue(bak_path.is_file())
            old_data = json.loads(bak_path.read_text(encoding="utf-8"))
            new_data = json.loads(mastery_path.read_text(encoding="utf-8"))
            self.assertEqual(old_data["nodes"]["arith_fractions"]["bkt_p_mastery"], 0.0)
            self.assertGreater(new_data["nodes"]["arith_fractions"]["bkt_p_mastery"], 0.0)
            self.assertEqual(list(mastery_path.parent.glob("*.tmp")), [])

    def test_validate_roadmap_valid_and_invalid_graphs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="valid-goal",
                goals={
                    "valid-goal": {"deadline": None, "desired_retention": 0.88, "why": None},
                    "broken-goal": {"deadline": None, "desired_retention": 0.88, "why": None},
                },
            )
            seed_goal(
                tmp,
                "valid-goal",
                nodes=[
                    make_roadmap_node("arith_fractions", "Fractions"),
                    make_roadmap_node("alg_linear", "Linear", tier=1, prerequisites=["arith_fractions"]),
                ],
                mastery_nodes={
                    "arith_fractions": make_node_state("available"),
                    "alg_linear": make_node_state("locked"),
                },
            )

            valid_res = run_script("tracker.py", ["--root", str(tmp), "validate-roadmap", "--json"])
            self.assertEqual(valid_res.returncode, 0, valid_res.stderr)
            self.assertIs(json.loads(valid_res.stdout)["valid"], True)

            # Write raw roadmap directly so duplicate IDs are preserved for validation.
            write_json(
                tmp / "goals" / "broken-goal" / "roadmap.json",
                {
                    "goal_id": "broken-goal",
                    "title": "Broken",
                    "domain": "universal",
                    "format_constraints": [],
                    "nodes": [
                        make_roadmap_node("node_a", "A", prerequisites=["node_b"]),
                        make_roadmap_node("node_b", "B", tier=1, prerequisites=["node_a", "node_missing"]),
                        make_roadmap_node("node_a", "A duplicate"),
                        make_roadmap_node("node_self", "Self loop", prerequisites=["node_self"]),
                    ],
                },
            )
            bad_res = run_script(
                "tracker.py",
                ["--root", str(tmp), "validate-roadmap", "--goal", "broken-goal", "--json"],
            )
            self.assertEqual(bad_res.returncode, 1, bad_res.stdout + bad_res.stderr)
            report = json.loads(bad_res.stdout)
            self.assertIs(report["valid"], False)
            self.assertEqual(report["duplicate_ids"], ["node_a"])
            self.assertTrue(
                any(item["prereq_id"] == "node_missing" for item in report["missing_prerequisites"])
            )
            self.assertIn(["node_a", "node_b", "node_a"], report["cycles"])
            self.assertIn(["node_self", "node_self"], report["cycles"])

    def test_backup_and_restore_roundtrip_and_zip_slip_protection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src = base / "src"
            write_profile(
                src,
                active_goal="alpha-goal",
                goals={
                    "alpha-goal": {"deadline": "2027-01-15", "desired_retention": 0.88, "why": "exam"},
                    "beta-goal": {"deadline": None, "desired_retention": 0.90, "why": None},
                },
            )
            seed_goal(
                src,
                "alpha-goal",
                title="Alpha",
                nodes=[make_roadmap_node("topic_a", "Topic A")],
                mastery_nodes={"topic_a": make_node_state("available")},
                cards=[_due_card("card-20261221-001", "topic_a")],
            )
            seed_goal(
                src,
                "beta-goal",
                title="Beta",
                nodes=[make_roadmap_node("topic_b", "Topic B")],
                mastery_nodes={"topic_b": make_node_state("locked")},
            )
            # Add transient files that backup must exclude.
            (src / "state" / "goals" / "alpha-goal" / "cards.json.bak").write_text("bak", encoding="utf-8")
            (src / "state" / ".profile.json.tmp").write_text("tmp", encoding="utf-8")
            (src / "state" / "dashboard.html").write_text("<html></html>", encoding="utf-8")
            (src / "state" / ".gitkeep").write_text("", encoding="utf-8")

            explicit_zip = base / "manual-backup.zip"
            backup_res = run_script("tracker.py", ["--root", str(src), "backup", "-o", str(explicit_zip), "--json"])
            self.assertEqual(backup_res.returncode, 0, backup_res.stderr)
            backup_info = json.loads(backup_res.stdout)
            self.assertTrue(explicit_zip.is_file())
            self.assertIn("state/profile.json", backup_info["files"])
            self.assertIn("goals/alpha-goal/roadmap.json", backup_info["files"])
            self.assertIn("state/goals/beta-goal/mastery.json", backup_info["files"])
            for rel_name in backup_info["files"]:
                self.assertFalse(rel_name.endswith(".bak"), rel_name)
                self.assertFalse(rel_name.endswith(".tmp"), rel_name)
                self.assertFalse(rel_name.endswith(".html"), rel_name)
                self.assertFalse(rel_name.endswith(".gitkeep"), rel_name)

            # Default archive name in workspace root matches cognitutor-backup-*.zip.
            default_res = run_script("tracker.py", ["--root", str(src), "backup", "--json"])
            self.assertEqual(default_res.returncode, 0, default_res.stderr)
            default_zip = Path(json.loads(default_res.stdout)["archive"])
            self.assertTrue(default_zip.is_file())
            self.assertEqual(default_zip.parent.resolve(), src.resolve())
            self.assertTrue(default_zip.name.startswith("cognitutor-backup-"))
            self.assertTrue(default_zip.name.endswith(".zip"))

            # Restoring into an empty workspace succeeds without --force.
            empty_dst = base / "empty_dst"
            empty_dst.mkdir()
            restore_empty = run_script(
                "tracker.py",
                ["--root", str(empty_dst), "restore", str(explicit_zip), "--json"],
            )
            self.assertEqual(restore_empty.returncode, 0, restore_empty.stderr)
            empty_restore_info = json.loads(restore_empty.stdout)
            self.assertIsNone(empty_restore_info["pre_restore_backup"])
            self.assertEqual(
                json.loads((empty_dst / "state" / "profile.json").read_text(encoding="utf-8"))["active_goal"],
                "alpha-goal",
            )
            self.assertTrue((empty_dst / "goals" / "beta-goal" / "roadmap.json").is_file())

            # Modify destination data: restore without --force must fail cleanly without overwriting.
            profile_path = empty_dst / "state" / "profile.json"
            tampered = json.loads(profile_path.read_text(encoding="utf-8"))
            tampered["active_goal"] = "beta-goal"
            write_json(profile_path, tampered)

            refused = run_script("tracker.py", ["--root", str(empty_dst), "restore", str(explicit_zip)])
            self.assertEqual(refused.returncode, 1)
            self.assertIn("--force", refused.stderr)
            self.assertEqual(
                json.loads(profile_path.read_text(encoding="utf-8"))["active_goal"],
                "beta-goal",
            )

            # With --force, a pre-restore backup is created and original data is restored.
            forced = run_script(
                "tracker.py",
                ["--root", str(empty_dst), "restore", str(explicit_zip), "--force", "--json"],
            )
            self.assertEqual(forced.returncode, 0, forced.stderr)
            forced_info = json.loads(forced.stdout)
            self.assertIsNotNone(forced_info["pre_restore_backup"])
            self.assertTrue(Path(forced_info["pre_restore_backup"]).is_file())
            self.assertEqual(
                json.loads(profile_path.read_text(encoding="utf-8"))["active_goal"],
                "alpha-goal",
            )

            # Reject zip-slip, absolute paths, outside roots, backslash traversal, and symlinks.
            bad_cases = (
                ("dotdot", "../escape.txt", False),
                ("nested_dotdot", "state/../../escape.txt", False),
                ("abs_posix", "/etc/passwd", False),
                ("outside_root", "other/evil.txt", False),
                ("backslash_traversal", r"state\..\..\win.txt", False),
                ("symlink_entry", "state/evil_link", True),
            )
            for case_name, arc_name, is_symlink in bad_cases:
                with self.subTest(case=case_name):
                    evil_zip = base / f"evil_{case_name}.zip"
                    with zipfile.ZipFile(evil_zip, "w") as zf:
                        if is_symlink:
                            info = zipfile.ZipInfo(arc_name)
                            info.create_system = 3
                            info.external_attr = (0o120777 << 16)
                            zf.writestr(info, "/etc/passwd")
                        else:
                            zf.writestr(arc_name, "pwned")
                    target_dir = base / f"target_{case_name}"
                    target_dir.mkdir()
                    res = run_script("tracker.py", ["--root", str(target_dir), "restore", str(evil_zip)])
                    self.assertEqual(res.returncode, 1, f"{case_name}: {res.stdout} {res.stderr}")
                    self.assertEqual(list(target_dir.rglob("*")), [])
                    self.assertFalse((base / "escape.txt").exists())
                    self.assertFalse((base / "win.txt").exists())

    def test_delete_goal_dry_run_confirmation_and_active_goal_switching(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="alpha-goal",
                goals={
                    "alpha-goal": {"deadline": None, "desired_retention": 0.88, "why": "first"},
                    "beta-goal": {"deadline": None, "desired_retention": 0.90, "why": "second"},
                },
            )
            seed_goal(
                tmp,
                "alpha-goal",
                title="Alpha",
                nodes=[make_roadmap_node("topic_a", "A")],
                mastery_nodes={"topic_a": make_node_state("available")},
            )
            seed_goal(
                tmp,
                "beta-goal",
                title="Beta",
                nodes=[make_roadmap_node("topic_b", "B")],
                mastery_nodes={"topic_b": make_node_state("available")},
            )

            # Dry-run without --yes leaves everything intact.
            dry_res = run_script("tracker.py", ["--root", str(tmp), "delete-goal", "alpha-goal", "--json"])
            self.assertEqual(dry_res.returncode, 0, dry_res.stderr)
            dry_payload = json.loads(dry_res.stdout)
            self.assertIs(dry_payload["dry_run"], True)
            self.assertIs(dry_payload["deleted"], False)
            self.assertIs(dry_payload["was_active"], True)
            self.assertEqual(dry_payload["next_active_goal"], "beta-goal")
            self.assertTrue((tmp / "goals" / "alpha-goal").is_dir())
            self.assertTrue((tmp / "state" / "goals" / "alpha-goal").is_dir())
            profile_after_dry = json.loads((tmp / "state" / "profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile_after_dry["active_goal"], "alpha-goal")
            self.assertIn("alpha-goal", profile_after_dry["goals"])

            # Delete active goal with --yes switches active_goal to beta-goal.
            del_alpha = run_script(
                "tracker.py",
                ["--root", str(tmp), "delete-goal", "alpha-goal", "--yes", "--json"],
            )
            self.assertEqual(del_alpha.returncode, 0, del_alpha.stderr)
            del_alpha_payload = json.loads(del_alpha.stdout)
            self.assertIs(del_alpha_payload["deleted"], True)
            self.assertEqual(del_alpha_payload["next_active_goal"], "beta-goal")
            self.assertFalse((tmp / "goals" / "alpha-goal").exists())
            self.assertFalse((tmp / "state" / "goals" / "alpha-goal").exists())
            profile_mid = json.loads((tmp / "state" / "profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile_mid["active_goal"], "beta-goal")
            self.assertNotIn("alpha-goal", profile_mid["goals"])
            self.assertIn("beta-goal", profile_mid["goals"])

            # Deleting the final goal sets active_goal to null.
            del_beta = run_script(
                "tracker.py",
                ["--root", str(tmp), "delete-goal", "beta-goal", "--yes", "--json"],
            )
            self.assertEqual(del_beta.returncode, 0, del_beta.stderr)
            self.assertIsNone(json.loads(del_beta.stdout)["next_active_goal"])
            self.assertFalse((tmp / "goals" / "beta-goal").exists())
            self.assertFalse((tmp / "state" / "goals" / "beta-goal").exists())
            profile_end = json.loads((tmp / "state" / "profile.json").read_text(encoding="utf-8"))
            self.assertIsNone(profile_end["active_goal"])
            self.assertEqual(profile_end["goals"], {})

            # Path traversal and unknown goal IDs must be rejected.
            for bad_id in ("../escape", "foo/bar", "missing-goal"):
                res = run_script("tracker.py", ["--root", str(tmp), "delete-goal", bad_id, "--yes"])
                self.assertEqual(res.returncode, 1, bad_id)

    def test_schema_v1_backward_compat_notes_and_source_ref_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="compat-goal",
                goals={"compat-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            legacy_node = make_roadmap_node("legacy_node", "Legacy Node", exam_weight="high")
            rich_node = make_roadmap_node("rich_node", "Rich Node", exam_weight="low")
            rich_node.update(
                {
                    "why": "  Needed for exams  ",
                    "notes": "Roadmap default note",
                    "high_weight": True,
                    "tags": [" core ", "", "algebra"],
                    "source_ref": {"file": r"sources\user\guide.pdf", "page": 12, "label": " Ch 2 "},
                }
            )
            multi_ref_node = make_roadmap_node("multi_ref_node", "Multi Ref", exam_weight="low")
            multi_ref_node["source_ref"] = [
                {"file": "sources/auto/notes.md", "page": "section-3"},
                {"file": "docs/spec.md"},
            ]

            seed_goal(
                tmp,
                "compat-goal",
                nodes=[legacy_node, rich_node, multi_ref_node],
                mastery_nodes={
                    "legacy_node": make_node_state("available"),
                    "rich_node": make_node_state("available", notes="User override note"),
                    "multi_ref_node": make_node_state("available"),
                },
            )

            ctx_legacy = run_script(
                "tracker.py", ["--root", str(tmp), "context", "legacy_node", "--json"]
            )
            self.assertEqual(ctx_legacy.returncode, 0, ctx_legacy.stderr)
            legacy_data = json.loads(ctx_legacy.stdout)
            self.assertIsNone(legacy_data["why"])
            self.assertEqual(legacy_data["notes"], "")
            self.assertEqual(legacy_data["source_ref"], [])
            self.assertEqual(legacy_data["tags"], [])
            self.assertIs(legacy_data["high_weight"], True)
            self.assertIs(legacy_data["red_flag"], False)

            ctx_rich = run_script(
                "tracker.py", ["--root", str(tmp), "context", "rich_node", "--json"]
            )
            self.assertEqual(ctx_rich.returncode, 0, ctx_rich.stderr)
            rich_data = json.loads(ctx_rich.stdout)
            self.assertEqual(rich_data["why"], "Needed for exams")
            self.assertEqual(rich_data["notes"], "User override note")
            self.assertIs(rich_data["high_weight"], True)
            self.assertEqual(rich_data["tags"], ["core", "algebra"])
            self.assertEqual(
                rich_data["source_ref"],
                [{"file": "sources/user/guide.pdf", "page": 12, "label": "Ch 2"}],
            )

            ctx_rich_text = run_script("tracker.py", ["--root", str(tmp), "context", "rich_node"])
            self.assertEqual(ctx_rich_text.returncode, 0, ctx_rich_text.stderr)
            self.assertIn("Why: Needed for exams", ctx_rich_text.stdout)
            self.assertIn("Notes: User override note", ctx_rich_text.stdout)
            self.assertIn("Source refs: Ch 2 (sources/user/guide.pdf#12)", ctx_rich_text.stdout)

        # Notes fallback rules: missing or None -> roadmap, empty string "" -> wins over roadmap.
        meta_with_note = {"id": "n1", "notes": "From roadmap"}
        self.assertEqual(resolve_node_notes(meta_with_note, {}), "From roadmap")
        self.assertEqual(resolve_node_notes(meta_with_note, {"notes": None}), "From roadmap")
        self.assertEqual(resolve_node_notes(meta_with_note, {"notes": ""}), "")
        self.assertEqual(resolve_node_notes(meta_with_note, {"notes": "Custom"}), "Custom")

        # high_weight & exam_weight derivation.
        self.assertIs(is_node_high_weight({"id": "n", "high_weight": False, "exam_weight": "high"}), False)
        self.assertEqual(resolve_effective_exam_weight({"id": "n", "high_weight": True}), "high")
        self.assertEqual(resolve_effective_exam_weight({"id": "n", "high_weight": False}), "low")

        # source_ref normalization and validation rejections.
        self.assertEqual(
            normalize_source_refs(multi_ref_node),
            [
                {"file": "sources/auto/notes.md", "page": "section-3", "label": ""},
                {"file": "docs/spec.md", "page": None, "label": ""},
            ],
        )
        bad_refs = (
            {"source_ref": "not-a-dict"},
            {"source_ref": [{"file": ""}]},
            {"source_ref": [{"file": "a.pdf", "page": 0}]},
            {"source_ref": [{"file": "a.pdf", "page": True}]},
            {"source_ref": [{"file": "a.pdf", "label": 123}]},
            {"source_ref": ["bad-item"]},
        )
        for bad_node in bad_refs:
            with self.subTest(bad_node=bad_node):
                with self.assertRaises(ValueError):
                    normalize_source_refs({"id": "bad", **bad_node})

        bad_roadmap = {
            "goal_id": "g",
            "nodes": [
                {
                    "id": "bad_fields",
                    "why": 42,
                    "high_weight": "yes",
                    "tags": [1],
                    "source_ref": {"file": "x.pdf", "page": -2},
                }
            ],
        }
        report = validate_roadmap_data(bad_roadmap, expected_goal_id="g")
        self.assertIs(report["valid"], False)
        self.assertGreaterEqual(len(report["errors"]), 4)

    def test_compass_path_and_cycle_safety(self) -> None:
        roadmap = {
            "goal_id": "g",
            "nodes": [
                make_roadmap_node("root_done", "Root Done", tier=0),
                make_roadmap_node("mid_mastered", "Mid Mastered", tier=1, prerequisites=["root_done"]),
                make_roadmap_node("base_open", "Base Open", tier=0, exam_weight="high"),
                make_roadmap_node("mid_open", "Mid Open", tier=1, prerequisites=["base_open", "mid_mastered"]),
                make_roadmap_node("side_open", "Side Open", tier=1, prerequisites=["mid_mastered"]),
                make_roadmap_node("goal_node", "Goal Node", tier=2, prerequisites=["mid_open", "side_open"]),
            ],
        }
        mastery = {
            "goal_id": "g",
            "nodes": {
                "root_done": make_node_state("available"),  # must NOT be traversed past mid_mastered
                "mid_mastered": make_node_state("mastered"),
                "base_open": make_node_state("available"),
                "mid_open": make_node_state("in_progress"),
                "side_open": make_node_state("available"),
                "goal_node": make_node_state("locked"),
            },
        }
        compass = compute_compass_path(roadmap, mastery, "goal_node")
        self.assertNotIn("root_done", compass["unmastered_prereqs"])
        self.assertNotIn("mid_mastered", compass["unmastered_prereqs"])
        self.assertEqual(compass["unmastered_prereqs"], ["base_open", "mid_open", "side_open"])
        self.assertEqual(compass["ordered_steps"], ["base_open", "mid_open", "side_open", "goal_node"])
        self.assertEqual(compass["total_steps"], 4)
        self.assertIn({"from": "base_open", "to": "mid_open"}, compass["path_edges"])
        self.assertIn({"from": "mid_open", "to": "goal_node"}, compass["path_edges"])
        self.assertIn({"from": "side_open", "to": "goal_node"}, compass["path_edges"])

        already_done = compute_compass_path(roadmap, mastery, "mid_mastered")
        self.assertEqual(already_done["ordered_steps"], [])
        self.assertEqual(already_done["total_steps"], 0)

        with self.assertRaises(ValueError) as ctx:
            compute_compass_path(roadmap, mastery, "goal_nod")
        self.assertIn("Did you mean: goal_node", str(ctx.exception))

        cyclic_roadmap = {
            "goal_id": "cyc",
            "nodes": [
                make_roadmap_node("node_a", "A", prerequisites=["node_b"]),
                make_roadmap_node("node_b", "B", tier=1, prerequisites=["node_a"]),
                make_roadmap_node("node_self", "Self", prerequisites=["node_self"]),
            ],
        }
        cyclic_mastery = {
            "goal_id": "cyc",
            "nodes": {
                "node_a": make_node_state("available"),
                "node_b": make_node_state("locked"),
                "node_self": make_node_state("locked"),
            },
        }
        cyc_compass = compute_compass_path(cyclic_roadmap, cyclic_mastery, "node_a")
        self.assertEqual(cyc_compass["unmastered_prereqs"], ["node_b"])
        self.assertEqual(cyc_compass["ordered_steps"], ["node_b", "node_a"])
        self_compass = compute_compass_path(cyclic_roadmap, cyclic_mastery, "node_self")
        self.assertEqual(self_compass["unmastered_prereqs"], [])
        self.assertEqual(self_compass["ordered_steps"], ["node_self"])

    def test_anti_stupor_priority_buckets(self) -> None:
        today = date(2026, 12, 21)
        roadmap = {
            "goal_id": "g",
            "nodes": [
                make_roadmap_node("n_blocked", "Blocked", tier=2, prerequisites=["n_low"], exam_weight="high"),
                make_roadmap_node("n_low", "Ready Low", tier=0, exam_weight="low"),
                make_roadmap_node("n_high", "Ready High", tier=0, exam_weight="high"),
                make_roadmap_node("n_prog", "In Progress", tier=1, exam_weight="medium"),
                make_roadmap_node("n_card", "Due Card Node", tier=0, exam_weight="low"),
                make_roadmap_node("n_prov", "Provisional 24h", tier=0, exam_weight="low"),
            ],
        }

        def _base_mastery() -> dict[str, object]:
            return {
                "goal_id": "g",
                "nodes": {
                    "n_blocked": make_node_state("locked"),
                    "n_low": make_node_state("available"),
                    "n_high": make_node_state("available"),
                    "n_prog": make_node_state("in_progress", bkt_p_mastery=0.5),
                    "n_card": make_node_state("mastered"),
                    "n_prov": make_node_state("provisional", last_studied="2026-12-19"),
                },
            }

        empty_cards = {"cards": []}
        empty_errors = {"errors": []}

        # Bucket 0: provisional > 24h wins first.
        pick0 = compute_anti_stupor_step(roadmap, _base_mastery(), empty_cards, empty_errors, today)
        assert pick0 is not None
        self.assertEqual(pick0["node_id"], "n_prov")
        self.assertEqual(pick0["reason_code"], "due_review")

        # Bucket 0: overdue hypercorrection error beats provisional > 24h.
        hc_errors = {
            "errors": [
                {
                    "id": "err-1",
                    "node_id": "n_low",
                    "type": "rule",
                    "cbm_confidence": 3,
                    "hypercorrection_due": "2026-12-20",
                    "resolved": False,
                }
            ]
        }
        pick_hc = compute_anti_stupor_step(roadmap, _base_mastery(), empty_cards, hc_errors, today)
        assert pick_hc is not None
        self.assertEqual(pick_hc["node_id"], "n_low")

        # Bucket 1: due cards win when bucket 0 is clear.
        m1 = _base_mastery()
        m1["nodes"]["n_prov"] = make_node_state("mastered")  # type: ignore[index]
        due_cards = {
            "cards": [
                {
                    "id": "c1",
                    "node_id": "n_card",
                    "type": "concept",
                    "front": "Q",
                    "back": "A",
                    "fsrs": {"due": "2026-12-21", "state": "review", "reps": 2, "lapses": 0},
                }
            ]
        }
        pick1 = compute_anti_stupor_step(roadmap, m1, due_cards, empty_errors, today)
        assert pick1 is not None
        self.assertEqual(pick1["node_id"], "n_card")
        self.assertEqual(pick1["reason_code"], "due_cards")

        # Bucket 2: in_progress wins when no due items remain.
        pick2 = compute_anti_stupor_step(roadmap, m1, empty_cards, empty_errors, today)
        assert pick2 is not None
        self.assertEqual(pick2["node_id"], "n_prog")
        self.assertEqual(pick2["reason_code"], "in_progress")

        # Bucket 3: ready high_weight wins over ready low_weight.
        m3 = _base_mastery()
        m3["nodes"]["n_prov"] = make_node_state("mastered")  # type: ignore[index]
        m3["nodes"]["n_prog"] = make_node_state("mastered")  # type: ignore[index]
        pick3 = compute_anti_stupor_step(roadmap, m3, empty_cards, empty_errors, today)
        assert pick3 is not None
        self.assertEqual(pick3["node_id"], "n_high")
        self.assertEqual(pick3["reason_code"], "ready_high_weight")

        # Bucket 4: least blocked remaining node when only blocked nodes remain.
        m4 = _base_mastery()
        for key in ("n_prov", "n_prog", "n_high", "n_card"):
            m4["nodes"][key] = make_node_state("mastered")  # type: ignore[index]
        m4["nodes"]["n_low"] = make_node_state("locked")  # type: ignore[index]
        pick4 = compute_anti_stupor_step(roadmap, m4, empty_cards, empty_errors, today)
        assert pick4 is not None
        self.assertEqual(pick4["node_id"], "n_low")

        # All mastered and no due items -> None.
        m_done = {
            "goal_id": "g",
            "nodes": {node["id"]: make_node_state("mastered") for node in roadmap["nodes"]},
        }
        self.assertIsNone(compute_anti_stupor_step(roadmap, m_done, empty_cards, empty_errors, today))
        self.assertIsNone(compute_anti_stupor_step({"goal_id": "g", "nodes": []}, {"goal_id": "g", "nodes": {}}, empty_cards, empty_errors, today))

    def test_red_flag_per_card_lapses_and_stale_14d(self) -> None:
        today = date(2026, 12, 21)
        roadmap = {
            "goal_id": "g",
            "nodes": [
                make_roadmap_node("two_single_lapses", "No False Positive"),
                make_roadmap_node("single_card_2_lapses", "Repeat Lapse"),
                make_roadmap_node("high_lapse_rate", "High Lapse Rate"),
                make_roadmap_node("wheel_node", "Wheel"),
                make_roadmap_node("needs_rev_node", "Needs Review"),
                make_roadmap_node("two_errors_node", "Two Errors"),
                make_roadmap_node("one_c2_error_node", "One C2 Error"),
                make_roadmap_node("one_c3_error_node", "One C3 Error"),
                make_roadmap_node("border_14d", "14 Days"),
                make_roadmap_node("stale_15d", "15 Days"),
                make_roadmap_node("fresh_card_saves", "Fresh Card Saves"),
            ],
        }
        mastery = {
            "goal_id": "g",
            "nodes": {
                "two_single_lapses": make_node_state("in_progress"),
                "single_card_2_lapses": make_node_state("in_progress"),
                "high_lapse_rate": make_node_state("in_progress"),
                "wheel_node": make_node_state("in_progress", wheel_spinning=True),
                "needs_rev_node": make_node_state("needs_review"),
                "two_errors_node": make_node_state("in_progress"),
                "one_c2_error_node": make_node_state("in_progress"),
                "one_c3_error_node": make_node_state("in_progress"),
                "border_14d": make_node_state("mastered", last_studied="2026-12-07"),
                "stale_15d": make_node_state("mastered", last_studied="2026-12-06"),
                "fresh_card_saves": make_node_state("mastered", last_studied="2026-12-01"),
            },
        }
        cards_data = {
            "cards": [
                # Two distinct cards each with lapses=1, reps=4 (rate 0.25) -> MUST NOT red-flag.
                {
                    "id": "c-ok-1",
                    "node_id": "two_single_lapses",
                    "fsrs": {"due": "2026-12-25", "state": "review", "reps": 4, "lapses": 1, "stability": 4.0},
                },
                {
                    "id": "c-ok-2",
                    "node_id": "two_single_lapses",
                    "fsrs": {"due": "2026-12-26", "state": "review", "reps": 4, "lapses": 1, "stability": 6.0},
                },
                # Single card with lapses=2 -> MUST trigger card_repeated_lapses.
                {
                    "id": "c-bad-lapses",
                    "node_id": "single_card_2_lapses",
                    "fsrs": {"due": "2026-12-25", "state": "review", "reps": 10, "lapses": 2, "stability": 2.0},
                },
                # Single card with lapses=1, reps=2 (total node reps=4, lapses=2 -> 0.50 >= 0.35).
                {
                    "id": "c-rate-1",
                    "node_id": "high_lapse_rate",
                    "fsrs": {"due": "2026-12-25", "state": "review", "reps": 2, "lapses": 1},
                },
                {
                    "id": "c-rate-2",
                    "node_id": "high_lapse_rate",
                    "fsrs": {"due": "2026-12-25", "state": "review", "reps": 2, "lapses": 1},
                },
                # Fresh card review keeps node non-stale even if last_studied is > 14d ago.
                {
                    "id": "c-fresh",
                    "node_id": "fresh_card_saves",
                    "fsrs": {"due": "2026-12-30", "state": "review", "reps": 3, "lapses": 0, "last_review": "2026-12-18"},
                },
            ]
        }
        errors_data = {
            "errors": [
                {"id": "e1", "node_id": "two_errors_node", "cbm_confidence": 1, "resolved": False},
                {"id": "e2", "node_id": "two_errors_node", "cbm_confidence": 2, "resolved": False},
                {"id": "e3", "node_id": "one_c2_error_node", "cbm_confidence": 2, "resolved": False},
                {"id": "e4", "node_id": "one_c3_error_node", "cbm_confidence": 3, "resolved": False},
            ]
        }
        health = compute_node_health_metrics(roadmap, mastery, cards_data, errors_data, today)

        self.assertIs(health["two_single_lapses"]["red_flag"], False)
        self.assertEqual(health["two_single_lapses"]["red_flag_reasons"], [])
        self.assertEqual(health["two_single_lapses"]["avg_card_stability"], 5.0)
        self.assertEqual(health["two_single_lapses"]["card_max_lapses"], 1)

        self.assertIs(health["single_card_2_lapses"]["red_flag"], True)
        self.assertIn("card_repeated_lapses", health["single_card_2_lapses"]["red_flag_reasons"])
        self.assertNotIn("card_high_lapse_rate", health["single_card_2_lapses"]["red_flag_reasons"])

        self.assertIs(health["high_lapse_rate"]["red_flag"], True)
        self.assertIn("card_high_lapse_rate", health["high_lapse_rate"]["red_flag_reasons"])
        self.assertNotIn("card_repeated_lapses", health["high_lapse_rate"]["red_flag_reasons"])

        self.assertIn("wheel_spinning", health["wheel_node"]["red_flag_reasons"])
        self.assertIn("needs_review", health["needs_rev_node"]["red_flag_reasons"])
        self.assertIn("open_errors", health["two_errors_node"]["red_flag_reasons"])
        self.assertIs(health["one_c2_error_node"]["red_flag"], False)
        self.assertIn("high_confidence_error", health["one_c3_error_node"]["red_flag_reasons"])

        self.assertEqual(health["border_14d"]["days_since_activity"], 14)
        self.assertIs(health["border_14d"]["stale_14d"], False)
        self.assertEqual(health["stale_15d"]["days_since_activity"], 15)
        self.assertIs(health["stale_15d"]["stale_14d"], True)
        self.assertEqual(health["fresh_card_saves"]["days_since_activity"], 3)
        self.assertIs(health["fresh_card_saves"]["stale_14d"], False)

    def test_fsrs_forecast_and_activity_stats(self) -> None:
        today = date(2026, 12, 21)
        cards_data = {
            "cards": [
                {"id": "c_overdue", "node_id": "n1", "fsrs": {"due": "2026-12-19", "state": "review", "last_review": "2026-12-18"}},
                {"id": "c_new_null", "node_id": "n1", "fsrs": {"due": None, "state": "new"}},
                {"id": "c_today", "node_id": "n1", "fsrs": {"due": "2026-12-21", "state": "learning", "last_review": "2026-12-21"}},
                {"id": "c_plus1", "node_id": "n1", "fsrs": {"due": "2026-12-22", "state": "review", "last_review": "2026-12-10"}},
                {"id": "c_plus6", "node_id": "n1", "fsrs": {"due": "2026-12-27", "state": "review", "last_review": "2026-12-01"}},
                {"id": "c_plus8", "node_id": "n1", "fsrs": {"due": "2026-12-29", "state": "review"}},
            ]
        }
        forecast = compute_fsrs_forecast(cards_data, today, days=7)
        self.assertEqual(forecast["due_today"], len(collect_due_cards(cards_data, today)))
        self.assertEqual(forecast["due_today"], 3)
        self.assertEqual(forecast["overdue"], 1)
        self.assertEqual([d["count"] for d in forecast["days"]], [3, 1, 0, 0, 0, 0, 1])
        self.assertEqual(forecast["max_day_count"], 3)
        self.assertEqual(forecast["total_7d"], 5)

        mastery = {
            "goal_id": "g",
            "nodes": {
                "n1": make_node_state("mastered", last_studied="2026-12-19"),
                "n2": make_node_state("in_progress", last_studied="2026-12-10"),
                "n3": make_node_state("mastered", last_studied="2026-12-01"),
            },
        }
        activity = compute_activity_stats(mastery, cards_data, today)
        self.assertEqual(activity["last_7d"], {"cards_reviewed": 2, "nodes_studied": 1, "nodes_mastered": 1})
        self.assertEqual(activity["last_14d"], {"cards_reviewed": 3, "nodes_studied": 2, "nodes_mastered": 1})

    def test_node_notes_manual_mastered_and_card_edit_delete(self) -> None:
        mastery = {"goal_id": "g", "nodes": {"n1": make_node_state("available")}}
        with self.assertRaises(ValueError):
            apply_node_update(mastery, node_id="n1", status="mastered")

        res_manual = apply_node_update(
            mastery,
            node_id="n1",
            status="mastered",
            notes="My personal note",
            allow_manual_mastered=True,
        )
        self.assertEqual(res_manual.changes["status"], ("available", "mastered"))
        self.assertEqual(res_manual.changes["notes"], (None, "My personal note"))
        self.assertEqual(mastery["nodes"]["n1"]["notes"], "My personal note")

        apply_node_update(mastery, node_id="n1", notes="")
        self.assertEqual(mastery["nodes"]["n1"]["notes"], "")

        # CLI update-node must keep strict mastery gate enforcement for AI agents.
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="gate-goal",
                goals={"gate-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "gate-goal",
                nodes=[make_roadmap_node("topic_a", "Topic A")],
                mastery_nodes={"topic_a": make_node_state("available")},
            )
            cli_res = run_script("tracker.py", ["--root", str(tmp), "update-node", "topic_a", "--status", "mastered"])
            self.assertEqual(cli_res.returncode, 1)
            self.assertIn("incomplete gate flags", cli_res.stderr)

        fsrs_snapshot = {"due": "2026-12-25", "state": "review", "reps": 3, "lapses": 0, "stability": 5.2}
        cards_data = {
            "cards": [
                {
                    "id": "c1",
                    "node_id": "n1",
                    "type": "concept",
                    "front": "Old Q",
                    "back": "Old A",
                    "flagged_for_review": True,
                    "fsrs": dict(fsrs_snapshot),
                },
                {
                    "id": "c2",
                    "node_id": "n1",
                    "type": "cloze",
                    "front": "Q2",
                    "back": "A2",
                    "fsrs": {"due": "2026-12-26", "state": "new", "reps": 0, "lapses": 0},
                },
            ]
        }
        edit_res = update_card_record(cards_data, card_id="c1", front="  New Q  ", back="New A")
        self.assertEqual(edit_res.old_front, "Old Q")
        self.assertEqual(edit_res.new_front, "New Q")
        self.assertEqual(cards_data["cards"][0]["fsrs"], fsrs_snapshot)
        self.assertIs(cards_data["cards"][0]["flagged_for_review"], True)
        with self.assertRaises(ValueError):
            update_card_record(cards_data, card_id="c1", front="   ", back="A")
        with self.assertRaises(ValueError):
            update_card_record(cards_data, card_id="missing", front="Q", back="A")

        del_res = delete_card_record(cards_data, card_id="c2")
        self.assertEqual(del_res.card_id, "c2")
        self.assertEqual(del_res.remaining_cards, 1)
        with self.assertRaises(ValueError):
            delete_card_record(cards_data, card_id="c2")

        # Duplicate card ids must be rejected safely.
        cards_data["cards"].append(dict(cards_data["cards"][0]))
        with self.assertRaises(ValueError):
            update_card_record(cards_data, card_id="c1", front="Q", back="A")
        with self.assertRaises(ValueError):
            delete_card_record(cards_data, card_id="c1")

    def test_mental_model_and_misconceptions_limits_fifo_dedupe_and_resolve(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="reason-goal",
                goals={"reason-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "reason-goal",
                nodes=[make_roadmap_node("topic_a", "Topic A")],
                mastery_nodes={"topic_a": make_node_state("available")},
            )

            # Backward compatibility: legacy node without fields returns [] and omits empty text sections.
            ctx_init = run_script("tracker.py", ["--root", str(tmp), "context", "topic_a", "--json"])
            self.assertEqual(ctx_init.returncode, 0, ctx_init.stderr)
            init_data = json.loads(ctx_init.stdout)
            self.assertEqual(init_data["mental_model"], [])
            self.assertEqual(init_data["misconceptions"], [])

            ctx_init_txt = run_script("tracker.py", ["--root", str(tmp), "context", "topic_a"])
            self.assertEqual(ctx_init_txt.returncode, 0, ctx_init_txt.stderr)
            self.assertNotIn("Mental model:", ctx_init_txt.stdout)
            self.assertNotIn("Misconceptions:", ctx_init_txt.stdout)

            # --claim is a synonym for --mental-model; whitespace collapses and long notes softly truncate <= 140.
            long_note = (
                "Always   check the domain before dividing both sides by an expression containing the variable "
                "because roots where the divisor vanishes would silently disappear from the solution set"
            )
            step1 = run_script(
                "tracker.py",
                [
                    "--root", str(tmp),
                    "record-step", "topic_a",
                    "--claim", "Model one",
                    "--mental-model", "Model two",
                    "--claim", "model   one",  # case-insensitive duplicate: must NOT evict anything
                    "--claim", long_note,
                    "--today", "2026-12-21",
                    "--json",
                ],
            )
            self.assertEqual(step1.returncode, 0, step1.stderr)
            mm_after_3 = json.loads(step1.stdout)["node_changes"]["mental_model"]["new"]
            self.assertEqual(len(mm_after_3), 3)
            self.assertEqual(mm_after_3[0], "Model one")
            self.assertEqual(mm_after_3[1], "Model two")
            self.assertTrue(mm_after_3[2].endswith("…"))
            self.assertLessEqual(len(mm_after_3[2]), 140)
            self.assertNotIn("  ", mm_after_3[2])

            # Adding a 4th unique entry evicts the oldest (FIFO).
            step2 = run_script(
                "tracker.py",
                [
                    "--root", str(tmp),
                    "update-node", "topic_a",
                    "--mental-model", "Model four",
                    "--json",
                ],
            )
            self.assertEqual(step2.returncode, 0, step2.stderr)
            mm_after_4 = json.loads(step2.stdout)["changes"]["mental_model"]["new"]
            self.assertEqual(len(mm_after_4), 3)
            self.assertEqual(mm_after_4[0], "Model two")
            self.assertEqual(mm_after_4[2], "Model four")

            # Misconceptions: FIFO limit 3 + dedupe + case-insensitive resolve + replace in one call.
            mc_step = run_script(
                "tracker.py",
                [
                    "--root", str(tmp),
                    "record-step", "topic_a",
                    "--misconception", "Assumed (a+b)^2 = a^2 + b^2",
                    "--misconception", "Dropped sign when moving term",
                    "--misconception", "dropped   sign when moving term",
                    "--misconception", "Forgot domain check for log",
                    "--misconception", "Divided by zero parameter",
                    "--today", "2026-12-21",
                    "--json",
                ],
            )
            self.assertEqual(mc_step.returncode, 0, mc_step.stderr)
            mc_list = json.loads(mc_step.stdout)["node_changes"]["misconceptions"]["new"]
            self.assertEqual(
                mc_list,
                [
                    "Dropped sign when moving term",
                    "Forgot domain check for log",
                    "Divided by zero parameter",
                ],
            )

            # Non-matching resolve is a safe no-op (exit 0, mastery.json untouched, no .bak churn).
            mastery_path = tmp / "state" / "goals" / "reason-goal" / "mastery.json"
            bak_path = mastery_path.with_name("mastery.json.bak")
            bak_before = bak_path.read_bytes()
            noop_res = run_script(
                "tracker.py",
                [
                    "--root", str(tmp),
                    "update-node", "topic_a",
                    "--resolve-misconception", "definitely-absent",
                    "--json",
                ],
            )
            self.assertEqual(noop_res.returncode, 0, noop_res.stderr)
            self.assertEqual(json.loads(noop_res.stdout)["changes"], {})
            self.assertEqual(bak_path.read_bytes(), bak_before)

            noop_text = run_script(
                "tracker.py",
                ["--root", str(tmp), "update-node", "topic_a", "--resolve-misconception", "absent"],
            )
            self.assertEqual(noop_text.returncode, 0, noop_text.stderr)
            self.assertIn("(no changes)", noop_text.stdout)

            # Resolve + add in a single record-step runs resolve first, then add.
            replace_res = run_script(
                "tracker.py",
                [
                    "--root", str(tmp),
                    "record-step", "topic_a",
                    "--resolve-misconception", "DROPPED SIGN",
                    "--misconception", "Confused domain with range",
                    "--today", "2026-12-21",
                    "--json",
                ],
            )
            self.assertEqual(replace_res.returncode, 0, replace_res.stderr)
            mc_replaced = json.loads(replace_res.stdout)["node_changes"]["misconceptions"]["new"]
            self.assertEqual(
                mc_replaced,
                [
                    "Forgot domain check for log",
                    "Divided by zero parameter",
                    "Confused domain with range",
                ],
            )

            # Resolve "all" clears remaining misconceptions.
            clear_res = run_script(
                "tracker.py",
                ["--root", str(tmp), "update-node", "topic_a", "--resolve-misconception", "ALL", "--json"],
            )
            self.assertEqual(clear_res.returncode, 0, clear_res.stderr)
            self.assertEqual(json.loads(clear_res.stdout)["changes"]["misconceptions"]["new"], [])

            # Empty/whitespace values must fail with exit code 1 and leave mastery.json intact.
            mastery_snapshot = mastery_path.read_text(encoding="utf-8")
            for bad_args in (
                ["--claim", "   "],
                ["--misconception", ""],
                ["--resolve-misconception", "   "],
            ):
                with self.subTest(bad_args=bad_args):
                    bad_res = run_script(
                        "tracker.py",
                        ["--root", str(tmp), "record-step", "topic_a", *bad_args],
                    )
                    self.assertEqual(bad_res.returncode, 1)
                    self.assertEqual(mastery_path.read_text(encoding="utf-8"), mastery_snapshot)

    def test_context_includes_node_and_direct_prereq_reasoning_memory(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="ctx-goal",
                goals={"ctx-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "ctx-goal",
                nodes=[
                    make_roadmap_node("grandparent", "Grandparent", tier=0),
                    make_roadmap_node("parent", "Parent", tier=1, prerequisites=["grandparent"]),
                    make_roadmap_node("child", "Child", tier=2, prerequisites=["parent"]),
                ],
                mastery_nodes={
                    "grandparent": make_node_state(
                        "mastered",
                        mental_model=["GP model"],
                        misconceptions=["GP trap"],
                    ),
                    "parent": make_node_state(
                        "provisional",
                        mental_model=["Parent model"],
                        misconceptions=["Parent trap"],
                    ),
                    "child": make_node_state(
                        "in_progress",
                        mental_model=["Child model"],
                        misconceptions=["Child trap"],
                    ),
                },
            )

            ctx_json_res = run_script("tracker.py", ["--root", str(tmp), "context", "child", "--json"])
            self.assertEqual(ctx_json_res.returncode, 0, ctx_json_res.stderr)
            ctx = json.loads(ctx_json_res.stdout)
            self.assertEqual(ctx["mental_model"], ["Child model"])
            self.assertEqual(ctx["misconceptions"], ["Child trap"])
            self.assertEqual(
                ctx["prerequisites"],
                [
                    {
                        "id": "parent",
                        "status": "provisional",
                        "mental_model": ["Parent model"],
                        "misconceptions": ["Parent trap"],
                    }
                ],
            )
            raw_json = ctx_json_res.stdout
            self.assertNotIn("GP model", raw_json)
            self.assertNotIn("GP trap", raw_json)

            ctx_txt_res = run_script("tracker.py", ["--root", str(tmp), "context", "child"])
            self.assertEqual(ctx_txt_res.returncode, 0, ctx_txt_res.stderr)
            self.assertIn("Mental model:\n  - Child model", ctx_txt_res.stdout)
            self.assertIn("Misconceptions:\n  - Child trap", ctx_txt_res.stdout)
            self.assertIn("Prereq context:", ctx_txt_res.stdout)
            self.assertIn("parent mental_model: Parent model", ctx_txt_res.stdout)
            self.assertIn("parent misconceptions: Parent trap", ctx_txt_res.stdout)
            self.assertNotIn("GP model", ctx_txt_res.stdout)

    def test_red_flag_additional_boundaries(self) -> None:
        today = date(2026, 12, 21)
        roadmap = {
            "goal_id": "g",
            "nodes": [
                make_roadmap_node("resolved_c3", "Resolved C3"),
                make_roadmap_node("low_reps_1_of_2", "1/2 reps<3"),
                make_roadmap_node("below_rate_1_of_3", "1/3 < 0.35"),
                make_roadmap_node("below_rate_2_of_6", "2/6 < 0.35"),
                make_roadmap_node("at_rate_2_of_5", "2/5 >= 0.35"),
            ],
        }
        mastery = {
            "goal_id": "g",
            "nodes": {node["id"]: make_node_state("in_progress") for node in roadmap["nodes"]},
        }
        cards_data = {
            "cards": [
                {"id": "c_r2_l1", "node_id": "low_reps_1_of_2", "fsrs": {"due": "2026-12-25", "state": "review", "reps": 2, "lapses": 1}},
                {"id": "c_r3_l1", "node_id": "below_rate_1_of_3", "fsrs": {"due": "2026-12-25", "state": "review", "reps": 3, "lapses": 1}},
                {"id": "c_6a", "node_id": "below_rate_2_of_6", "fsrs": {"due": "2026-12-25", "state": "review", "reps": 3, "lapses": 1}},
                {"id": "c_6b", "node_id": "below_rate_2_of_6", "fsrs": {"due": "2026-12-25", "state": "review", "reps": 3, "lapses": 1}},
                {"id": "c_5a", "node_id": "at_rate_2_of_5", "fsrs": {"due": "2026-12-25", "state": "review", "reps": 2, "lapses": 1}},
                {"id": "c_5b", "node_id": "at_rate_2_of_5", "fsrs": {"due": "2026-12-25", "state": "review", "reps": 3, "lapses": 1}},
            ]
        }
        errors_data = {
            "errors": [
                {"id": "e_res", "node_id": "resolved_c3", "cbm_confidence": 3, "resolved": True},
            ]
        }
        health = compute_node_health_metrics(roadmap, mastery, cards_data, errors_data, today)
        self.assertIs(health["resolved_c3"]["red_flag"], False)
        self.assertIs(health["low_reps_1_of_2"]["red_flag"], False)
        self.assertIs(health["below_rate_1_of_3"]["red_flag"], False)
        self.assertIs(health["below_rate_2_of_6"]["red_flag"], False)
        self.assertIs(health["at_rate_2_of_5"]["red_flag"], True)
        self.assertIn("card_high_lapse_rate", health["at_rate_2_of_5"]["red_flag_reasons"])

    def test_preview_card_intervals_non_mutating(self) -> None:
        today = date(2026, 12, 21)
        new_card = _due_card("c_new", "topic_a", due="2026-12-20")
        new_snapshot = json.dumps(new_card, sort_keys=True)
        new_intervals = preview_card_intervals(new_card, today, desired_retention=0.88)
        self.assertEqual(set(new_intervals.keys()), {"1", "2", "3", "4"})
        for key, days in new_intervals.items():
            self.assertIsInstance(days, int, key)
            self.assertGreaterEqual(days, 0, key)
        self.assertLessEqual(new_intervals["1"], new_intervals["3"])
        self.assertLessEqual(new_intervals["3"], new_intervals["4"])
        self.assertEqual(json.dumps(new_card, sort_keys=True), new_snapshot)

        review_card = {
            "id": "c_rev",
            "node_id": "topic_a",
            "fsrs": {
                "stability": 6.0,
                "difficulty": 5.0,
                "due": "2026-12-21",
                "last_review": "2026-12-15",
                "state": "review",
                "reps": 4,
                "lapses": 0,
            },
        }
        review_snapshot = json.dumps(review_card, sort_keys=True)
        review_intervals = preview_card_intervals(review_card, today, desired_retention=0.90)
        self.assertEqual(set(review_intervals.keys()), {"1", "2", "3", "4"})
        for key, days in review_intervals.items():
            self.assertIsInstance(days, int, key)
            self.assertGreaterEqual(days, 0, key)
        self.assertLessEqual(review_intervals["1"], review_intervals["2"])
        self.assertLessEqual(review_intervals["2"], review_intervals["3"])
        self.assertLessEqual(review_intervals["3"], review_intervals["4"])
        self.assertEqual(json.dumps(review_card, sort_keys=True), review_snapshot)

    def test_optimistic_concurrency_merge_conflict_lock_and_permission_retry(self) -> None:
        import copy
        import os
        import time
        from unittest.mock import patch

        from tracking.config import resolve_paths
        from tracking.storage import (
            ConcurrentModificationError,
            atomic_replace_with_retry,
            file_lock,
            save_cards_with_merge,
            save_mastery_with_merge,
        )

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="conc-goal",
                goals={"conc-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "conc-goal",
                nodes=[
                    make_roadmap_node("node_a", "Node A"),
                    make_roadmap_node("node_b", "Node B"),
                ],
                mastery_nodes={
                    "node_a": make_node_state("available"),
                    "node_b": make_node_state("available"),
                },
                cards=[_due_card("c1", "node_a"), _due_card("c2", "node_b")],
            )
            paths = resolve_paths(tmp)
            m_path = paths.mastery_path("conc-goal")
            c_path = paths.cards_path("conc-goal")

            # Legacy mastery without revision starts at revision 0 and increments on write.
            base_m = json.loads(m_path.read_text(encoding="utf-8"))
            self.assertNotIn("revision", base_m)
            upd_a = copy.deepcopy(base_m)
            upd_a["nodes"]["node_a"]["status"] = "in_progress"
            save_mastery_with_merge(m_path, base_m, upd_a)
            self.assertEqual(upd_a["revision"], 1)

            # Concurrent non-overlapping update on node_b merges cleanly onto rev 1 -> rev 2.
            upd_b = copy.deepcopy(base_m)
            upd_b["nodes"]["node_b"]["notes"] = "Note on B"
            save_mastery_with_merge(m_path, base_m, upd_b)
            merged_m = json.loads(m_path.read_text(encoding="utf-8"))
            self.assertEqual(merged_m["revision"], 2)
            self.assertEqual(merged_m["nodes"]["node_a"]["status"], "in_progress")
            self.assertEqual(merged_m["nodes"]["node_b"]["notes"], "Note on B")

            # Same node, different fields merge cleanly.
            upd_a_note = copy.deepcopy(base_m)
            upd_a_note["nodes"]["node_a"]["notes"] = "Note on A"
            save_mastery_with_merge(m_path, base_m, upd_a_note)
            merged_m2 = json.loads(m_path.read_text(encoding="utf-8"))
            self.assertEqual(merged_m2["revision"], 3)
            self.assertEqual(merged_m2["nodes"]["node_a"]["status"], "in_progress")
            self.assertEqual(merged_m2["nodes"]["node_a"]["notes"], "Note on A")

            # Same node, same field raises ConcurrentModificationError.
            conflict_a = copy.deepcopy(base_m)
            conflict_a["nodes"]["node_a"]["status"] = "provisional"
            with self.assertRaises(ConcurrentModificationError):
                save_mastery_with_merge(m_path, base_m, conflict_a)

            # Concurrent per-card edits merge cleanly; same-card conflict raises.
            base_c = json.loads(c_path.read_text(encoding="utf-8"))
            upd_c1 = copy.deepcopy(base_c)
            upd_c1["cards"][0]["front"] = "Updated C1"
            save_cards_with_merge(c_path, base_c, upd_c1)
            upd_c2 = copy.deepcopy(base_c)
            upd_c2["cards"][1]["front"] = "Updated C2"
            save_cards_with_merge(c_path, base_c, upd_c2)
            merged_c = json.loads(c_path.read_text(encoding="utf-8"))
            self.assertEqual(merged_c["revision"], 2)
            self.assertEqual(merged_c["cards"][0]["front"], "Updated C1")
            self.assertEqual(merged_c["cards"][1]["front"], "Updated C2")

            conflict_c1 = copy.deepcopy(base_c)
            conflict_c1["cards"][0]["back"] = "Conflicting edit"
            with self.assertRaises(ConcurrentModificationError):
                save_cards_with_merge(c_path, base_c, conflict_c1)

            # Stale lockfile recovery.
            lock_file = m_path.with_name(f"{m_path.name}.lock")
            lock_file.write_text("stale", encoding="utf-8")
            old_ts = time.time() - 60.0
            os.utime(lock_file, (old_ts, old_ts))
            with file_lock(m_path, timeout_s=1.0, stale_after_s=10.0):
                self.assertTrue(lock_file.exists())
            self.assertFalse(lock_file.exists())

            # PermissionError retry succeeds on transient Windows lock.
            src = tmp / "src.tmp"
            dst = tmp / "dst.json"
            src.write_text("ok", encoding="utf-8")
            real_replace = os.replace
            attempts = {"n": 0}

            def flaky_replace(a: object, b: object) -> None:
                attempts["n"] += 1
                if attempts["n"] < 3:
                    raise PermissionError("temporarily locked")
                real_replace(a, b)  # type: ignore[arg-type]

            with patch("tracking.storage.os.replace", side_effect=flaky_replace), patch(
                "tracking.storage.time.sleep"
            ):
                atomic_replace_with_retry(src, dst)
            self.assertEqual(attempts["n"], 3)
            self.assertEqual(dst.read_text(encoding="utf-8"), "ok")

    def test_rotating_backups_and_undo_command(self) -> None:
        from tracking.config import MASTERY_BACKUP_RETENTION, resolve_paths

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="undo-goal",
                goals={"undo-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "undo-goal",
                nodes=[make_roadmap_node("topic_a", "Topic A")],
                mastery_nodes={"topic_a": make_node_state("available")},
            )
            paths = resolve_paths(tmp)
            # Perform 12 mutations to verify backup rotation caps at MASTERY_BACKUP_RETENTION (10).
            for idx in range(1, 13):
                res = run_script(
                    "tracker.py",
                    [
                        "--root", str(tmp),
                        "update-node", "topic_a",
                        "--mental-model", f"Step {idx}",
                        "--today", "2026-12-23",
                        "--json",
                    ],
                )
                self.assertEqual(res.returncode, 0, res.stderr)

            backups = sorted(paths.backups_dir("undo-goal").glob("mastery-*.json"))
            self.assertEqual(len(backups), MASTERY_BACKUP_RETENTION)

            # Undo 1 step restores state before Step 12.
            undo1 = run_script("tracker.py", ["--root", str(tmp), "undo", "undo-goal", "--json"])
            self.assertEqual(undo1.returncode, 0, undo1.stderr)
            undo1_data = json.loads(undo1.stdout)
            self.assertIsNotNone(undo1_data["safety_snapshot"])
            m_after_undo1 = json.loads(paths.mastery_path("undo-goal").read_text(encoding="utf-8"))
            self.assertEqual(m_after_undo1["nodes"]["topic_a"]["mental_model"], ["Step 9", "Step 10", "Step 11"])
            self.assertGreater(m_after_undo1["revision"], undo1_data["previous_revision"])

            # Out-of-range --steps fails cleanly without modifying state.
            too_far = run_script("tracker.py", ["--root", str(tmp), "undo", "undo-goal", "--steps", "99"])
            self.assertEqual(too_far.returncode, 1)

    def test_reasoning_archive_on_eviction_and_resolve_and_context_excludes_archive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="arch-goal",
                goals={"arch-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "arch-goal",
                nodes=[make_roadmap_node("topic_a", "Topic A")],
                mastery_nodes={"topic_a": make_node_state("available")},
            )
            # Add schema_version: 1 legacy mastery without revision or archived_*.
            m_path = tmp / "state" / "goals" / "arch-goal" / "mastery.json"
            legacy_m = json.loads(m_path.read_text(encoding="utf-8"))
            legacy_m["schema_version"] = 1
            write_json(m_path, legacy_m)

            # Add 4 mental_model entries -> 1st evicted to archived_mental_model.
            res_mm = run_script(
                "tracker.py",
                [
                    "--root", str(tmp),
                    "record-step", "topic_a",
                    "--claim", "MM1",
                    "--claim", "MM2",
                    "--claim", "MM3",
                    "--claim", "MM4",
                    "--today", "2026-12-23",
                    "--json",
                ],
            )
            self.assertEqual(res_mm.returncode, 0, res_mm.stderr)

            # Add 4 misconceptions -> 1st evicted; then resolve one -> moved with 'resolved'.
            res_mc = run_script(
                "tracker.py",
                [
                    "--root", str(tmp),
                    "record-step", "topic_a",
                    "--misconception", "MC1",
                    "--misconception", "MC2",
                    "--misconception", "MC3",
                    "--misconception", "MC4",
                    "--today", "2026-12-23",
                    "--json",
                ],
            )
            self.assertEqual(res_mc.returncode, 0, res_mc.stderr)
            res_resolve = run_script(
                "tracker.py",
                [
                    "--root", str(tmp),
                    "update-node", "topic_a",
                    "--resolve-misconception", "MC2",
                    "--today", "2026-12-23",
                    "--json",
                ],
            )
            self.assertEqual(res_resolve.returncode, 0, res_resolve.stderr)

            saved = json.loads(m_path.read_text(encoding="utf-8"))
            node = saved["nodes"]["topic_a"]
            self.assertEqual(node["mental_model"], ["MM2", "MM3", "MM4"])
            self.assertEqual(node["archived_mental_model"], ["[2026-12-23 evicted] MM1"])
            self.assertEqual(node["misconceptions"], ["MC3", "MC4"])
            self.assertEqual(
                node["archived_misconceptions"],
                ["[2026-12-23 evicted] MC1", "[2026-12-23 resolved] MC2"],
            )

            # Compact context must return ONLY active entries, never archived_*.
            ctx_res = run_script("tracker.py", ["--root", str(tmp), "context", "topic_a", "--json"])
            self.assertEqual(ctx_res.returncode, 0, ctx_res.stderr)
            ctx_data = json.loads(ctx_res.stdout)
            self.assertEqual(ctx_data["mental_model"], ["MM2", "MM3", "MM4"])
            self.assertEqual(ctx_data["misconceptions"], ["MC3", "MC4"])
            self.assertNotIn("archived_mental_model", ctx_data)
            self.assertNotIn("archived_misconceptions", ctx_data)
            self.assertNotIn("MM1", ctx_res.stdout)
            self.assertNotIn("MC1", ctx_res.stdout)
            self.assertNotIn("MC2", ctx_res.stdout)


if __name__ == "__main__":
    unittest.main()
