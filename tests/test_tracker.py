"""Tests for scripts/tracker.py and atomic tracking storage."""

from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.helpers import (
    make_node_state,
    make_roadmap_node,
    run_script,
    seed_goal,
    write_json,
    write_profile,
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


if __name__ == "__main__":
    unittest.main()
