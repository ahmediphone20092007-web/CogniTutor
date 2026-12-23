"""Unit, CLI, UI, compatibility, and performance tests for CogniTutor v1.2b FIRe engine."""

from __future__ import annotations

import json
import math
import re
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from tests.helpers import (
    ensure_scripts_on_path,
    make_node_state,
    make_roadmap_node,
    run_script,
    seed_goal,
    write_profile,
)

ensure_scripts_on_path()

from fire_engine import (  # noqa: E402
    build_encompassings_graph,
    build_fire_preview,
    compute_confidence_calibration,
    compute_max_path_weights,
    execute_card_review_with_fire,
    make_confidence_check_event,
    propagate_fire,
    run_card_review_transaction,
    run_undo_last_review_transaction,
)
from fsrs_exam import resolve_elapsed_days, retrievability  # noqa: E402
from tracking.config import resolve_paths  # noqa: E402
from tracking.storage import read_review_log_events  # noqa: E402
from viz.desktop import DashboardApi  # noqa: E402


def _make_card(
    card_id: str,
    node_id: str,
    *,
    stability: float | None = 20.0,
    difficulty: float | None = 5.0,
    due: str = "2026-12-23",
    last_review: str | None = "2026-12-03",
    virtual_last_review: str | None = None,
    imp_streak: int = 0,
    reps: int = 3,
    lapses: int = 0,
    state: str = "review",
) -> dict[str, object]:
    fsrs: dict[str, object] = {
        "stability": stability,
        "difficulty": difficulty,
        "due": due,
        "state": state,
        "reps": reps,
        "lapses": lapses,
    }
    if last_review is not None:
        fsrs["last_review"] = last_review
    if virtual_last_review is not None:
        fsrs["virtual_last_review"] = virtual_last_review
    if imp_streak:
        fsrs["imp_streak"] = imp_streak
    return {
        "id": card_id,
        "node_id": node_id,
        "type": "concept",
        "front": f"Q {card_id}",
        "back": f"A {card_id}",
        "fsrs": fsrs,
    }


def _enc_node(
    node_id: str,
    *,
    tier: int = 0,
    prerequisites: list[str] | None = None,
    encompassings: dict[str, float] | None = None,
    exam_weight: str = "medium",
) -> dict[str, object]:
    node = make_roadmap_node(node_id, node_id.upper(), tier=tier, prerequisites=prerequisites, exam_weight=exam_weight)
    if encompassings is not None:
        node["encompassings"] = encompassings
    return node


class FireEngineTests(unittest.TestCase):
    def test_max_path_diamond_dag_cutoffs_cycles_and_layer_separation(self) -> None:
        # 3-branch Diamond DAG: Top -> M1, M2, M3 (0.6) -> Base (0.6) MUST yield 0.36, never 1.08 or 1.0.
        diamond_roadmap = {
            "goal_id": "diamond",
            "nodes": [
                _enc_node("top", tier=2, encompassings={"m1": 0.6, "m2": 0.6, "m3": 0.6}),
                _enc_node("m1", tier=1, encompassings={"base": 0.6}),
                _enc_node("m2", tier=1, encompassings={"base": 0.6}),
                _enc_node("m3", tier=1, encompassings={"base": 0.6}),
                _enc_node("base", tier=0),
            ],
        }
        g_diamond = build_encompassings_graph(diamond_roadmap)
        credits = compute_max_path_weights(g_diamond, "top", max_depth=4, min_weight=0.10)
        self.assertAlmostEqual(credits["base"], 0.36, places=10)
        self.assertAlmostEqual(credits["m1"], 0.6, places=10)

        # Depth > 4 and weight < 0.10 are pruned.
        deep_roadmap = {
            "goal_id": "deep",
            "nodes": [
                _enc_node("d0", tier=5, encompassings={"d1": 0.9}),
                _enc_node("d1", tier=4, encompassings={"d2": 0.9}),
                _enc_node("d2", tier=3, encompassings={"d3": 0.9}),
                _enc_node("d3", tier=2, encompassings={"d4": 0.9}),
                _enc_node("d4", tier=1, encompassings={"d5": 0.9}),
                _enc_node("d5", tier=0),
                _enc_node("weak", tier=0),
            ],
        }
        deep_roadmap["nodes"][0]["encompassings"]["weak"] = 0.09  # type: ignore[index]
        g_deep = build_encompassings_graph(deep_roadmap)
        c_deep = compute_max_path_weights(g_deep, "d0", max_depth=4, min_weight=0.10)
        self.assertIn("d4", c_deep)
        self.assertNotIn("d5", c_deep)
        self.assertNotIn("weak", c_deep)

        # Cycles, self-loops, dangling IDs, and invalid weights never hang or raise.
        messy_roadmap = {
            "goal_id": "messy",
            "nodes": [
                _enc_node("a", encompassings={"b": 0.8, "a": 1.0, "ghost": 0.9, "neg": -0.5, "nan": float("nan"), "over": 1.5}),
                _enc_node("b", encompassings={"a": 0.9, "c": 0.5}),
                _enc_node("c"),
                _enc_node("neg"),
                _enc_node("nan"),
                _enc_node("over"),
            ],
        }
        g_messy = build_encompassings_graph(messy_roadmap)
        self.assertNotIn("a", g_messy["a"])
        self.assertNotIn("ghost", g_messy["a"])
        self.assertNotIn("neg", g_messy["a"])
        self.assertNotIn("nan", g_messy["a"])
        self.assertEqual(g_messy["a"]["over"], 1.0)
        c_messy = compute_max_path_weights(g_messy, "a", max_depth=4, min_weight=0.10)
        self.assertNotIn("a", c_messy)
        self.assertAlmostEqual(c_messy["b"], 0.8, places=6)
        self.assertAlmostEqual(c_messy["c"], 0.4, places=6)

        # Strict layer separation: prerequisites without encompassings transfer ZERO credit.
        sep_roadmap = {
            "goal_id": "sep",
            "nodes": [
                _enc_node("upper", tier=1, prerequisites=["base"]),
                _enc_node("base", tier=0),
            ],
        }
        g_sep = build_encompassings_graph(sep_roadmap)
        self.assertEqual(compute_max_path_weights(g_sep, "upper", max_depth=4, min_weight=0.10), {})

    def test_virtual_time_bridge_numerical_and_overdue_retention(self) -> None:
        today = date(2026, 12, 23)
        ref_now = datetime(2026, 12, 23, 4, 0, tzinfo=timezone.utc)

        # Reference check at t=20 (R_now=0.90), S=20, D=5.0, DR=0.90 for c=0.25/0.50/1.00.
        expected = [(0.25, 26.24, 0.925), (0.50, 34.42, 0.95), (1.00, 59.25, 1.0)]
        for credit, exp_s, exp_r in expected:
            roadmap = {
                "goal_id": "vt",
                "nodes": [
                    _enc_node("top", tier=1, encompassings={"base": credit}),
                    _enc_node("base", tier=0),
                ],
            }
            mastery = {
                "goal_id": "vt",
                "nodes": {
                    "top": make_node_state("in_progress"),
                    "base": make_node_state("mastered"),
                },
            }
            base_card = _make_card(
                "c_base",
                "base",
                stability=20.0,
                difficulty=5.0,
                due=today.isoformat(),
                last_review=(today - timedelta(days=20)).isoformat(),
                reps=3,
                lapses=0,
                imp_streak=0,
            )
            orig_last = base_card["fsrs"]["last_review"]  # type: ignore[index]
            events = propagate_fire(
                roadmap,
                mastery,
                {"cards": [base_card]},
                trigger_node_id="top",
                grade=3,
                parent_event_id="evt-1",
                today=today,
                ref_now_utc=ref_now,
                desired_retention=0.90,
                enable_fuzz=False,
            )
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["direction"], "down_credit")
            fsrs = base_card["fsrs"]
            self.assertAlmostEqual(float(fsrs["stability"]), exp_s, delta=0.05)  # type: ignore[index]
            self.assertEqual(fsrs["difficulty"], 5.0)  # type: ignore[index]
            self.assertEqual(fsrs["last_review"], orig_last)  # type: ignore[index]
            self.assertEqual(fsrs["imp_streak"], 1)  # type: ignore[index]
            self.assertIsNotNone(fsrs["virtual_last_review"])  # type: ignore[index]
            t_eff = resolve_elapsed_days(fsrs, today, now_utc=ref_now)  # type: ignore[arg-type]
            self.assertAlmostEqual(retrievability(t_eff, float(fsrs["stability"])), exp_r, delta=0.002)  # type: ignore[index]

        # Overdue card: t=45 (R_now ≈ 0.836), c=0.25 -> S' ≈ 28.82, R_new ≈ 0.877 < 0.90 -> stays due TODAY!
        ov_roadmap = {
            "goal_id": "ov",
            "nodes": [
                _enc_node("top", tier=1, encompassings={"base": 0.25}),
                _enc_node("base", tier=0),
            ],
        }
        ov_mastery = {
            "goal_id": "ov",
            "nodes": {
                "top": make_node_state("in_progress"),
                "base": make_node_state("mastered"),
            },
        }
        ov_card = _make_card(
            "c_ov",
            "base",
            stability=20.0,
            difficulty=5.0,
            due=(today - timedelta(days=25)).isoformat(),
            last_review=(today - timedelta(days=45)).isoformat(),
            reps=3,
        )
        ov_events = propagate_fire(
            ov_roadmap,
            ov_mastery,
            {"cards": [ov_card]},
            trigger_node_id="top",
            grade=3,
            parent_event_id="evt-ov",
            today=today,
            ref_now_utc=ref_now,
            desired_retention=0.90,
            enable_fuzz=False,
        )
        self.assertEqual(len(ov_events), 1)
        self.assertAlmostEqual(float(ov_card["fsrs"]["stability"]), 28.82, delta=0.1)  # type: ignore[index]
        self.assertEqual(ov_card["fsrs"]["due"], today.isoformat())  # type: ignore[index]

    def test_four_anti_false_credit_guards_and_explicit_reset(self) -> None:
        today = date(2026, 12, 23)
        ref_now = datetime(2026, 12, 23, 4, 0, tzinfo=timezone.utc)
        roadmap = {
            "goal_id": "guards",
            "nodes": [
                _enc_node("top", tier=1, encompassings={
                    "m_ok": 0.8,
                    "m_inprog": 0.8,
                    "m_review": 0.8,
                    "m_remedial": 0.8,
                }),
                _enc_node("m_ok", tier=0),
                _enc_node("m_inprog", tier=0),
                _enc_node("m_review", tier=0),
                _enc_node("m_remedial", tier=0),
            ],
        }
        mastery = {
            "goal_id": "guards",
            "nodes": {
                "top": make_node_state("in_progress"),
                "m_ok": make_node_state("mastered"),
                "m_inprog": make_node_state("in_progress"),
                "m_review": make_node_state("needs_review"),
                "m_remedial": make_node_state("mastered", remedial=True),
            },
        }
        cards = [
            _make_card("c_top", "top", stability=10.0, due=today.isoformat(), last_review=(today - timedelta(days=10)).isoformat()),
            _make_card("c_eligible", "m_ok", stability=20.0, difficulty=5.0, due=today.isoformat(), last_review=(today - timedelta(days=20)).isoformat()),
            _make_card("c_new", "m_ok", stability=None, difficulty=None, state="new", reps=0, last_review=None),
            _make_card("c_hard_d", "m_ok", stability=20.0, difficulty=7.6, due=today.isoformat(), last_review=(today - timedelta(days=20)).isoformat()),
            _make_card("c_leech", "m_ok", stability=20.0, difficulty=5.0, lapses=6, due=today.isoformat(), last_review=(today - timedelta(days=20)).isoformat()),
            _make_card("c_streak3", "m_ok", stability=20.0, difficulty=5.0, imp_streak=3, due=today.isoformat(), last_review=(today - timedelta(days=20)).isoformat()),
            _make_card("c_fresh", "m_ok", stability=40.0, difficulty=5.0, imp_streak=1, due=(today + timedelta(days=39)).isoformat(), last_review=(today - timedelta(days=1)).isoformat()),
            _make_card("c_inprog", "m_inprog", stability=20.0, due=today.isoformat(), last_review=(today - timedelta(days=20)).isoformat()),
            _make_card("c_rev", "m_review", stability=20.0, due=today.isoformat(), last_review=(today - timedelta(days=20)).isoformat()),
            _make_card("c_rem", "m_remedial", stability=20.0, due=today.isoformat(), last_review=(today - timedelta(days=20)).isoformat()),
        ]

        # Grade 2 (Hard) transfers NO credit at all.
        hard_events = propagate_fire(
            roadmap, mastery, {"cards": cards},
            trigger_node_id="top", grade=2, parent_event_id="evt-h",
            today=today, ref_now_utc=ref_now, desired_retention=0.90, enable_fuzz=False,
        )
        self.assertEqual(hard_events, [])

        # Grade 3 (Good) credits ONLY c_eligible; c_fresh keeps imp_streak=1 untouched.
        good_events = propagate_fire(
            roadmap, mastery, {"cards": cards},
            trigger_node_id="top", grade=3, parent_event_id="evt-g",
            today=today, ref_now_utc=ref_now, desired_retention=0.90, enable_fuzz=False,
        )
        self.assertEqual([ev["card_id"] for ev in good_events], ["c_eligible"])
        fresh_card = next(c for c in cards if c["id"] == "c_fresh")
        self.assertEqual(fresh_card["fsrs"]["imp_streak"], 1)  # type: ignore[index]

        # Explicit review on c_eligible resets virtual_last_review=None and imp_streak=0.
        elig = next(c for c in cards if c["id"] == "c_eligible")
        self.assertIsNotNone(elig["fsrs"]["virtual_last_review"])  # type: ignore[index]
        self.assertEqual(elig["fsrs"]["imp_streak"], 1)  # type: ignore[index]
        execute_card_review_with_fire(
            roadmap, mastery, {"cards": cards},
            card_record=elig, rating=3, today=today, now_utc=ref_now, desired_retention=0.90, enable_fuzz=False,
        )
        self.assertIsNone(elig["fsrs"]["virtual_last_review"])  # type: ignore[index]
        self.assertEqual(elig["fsrs"]["imp_streak"], 0)  # type: ignore[index]

    def test_asymmetric_penalties_up_and_conditional_down_diagnostic(self) -> None:
        today = date(2026, 12, 23)
        ref_now = datetime(2026, 12, 23, 4, 0, tzinfo=timezone.utc)
        roadmap = {
            "goal_id": "asym",
            "nodes": [
                _enc_node("top", tier=1, encompassings={"p_healthy": 0.9, "p_weak": 0.9, "p_drift": 0.9}),
                _enc_node("p_healthy", tier=0),
                _enc_node("p_weak", tier=0),
                _enc_node("p_drift", tier=0),
            ],
        }
        mastery = {
            "goal_id": "asym",
            "nodes": {
                "top": make_node_state("in_progress"),
                "p_healthy": make_node_state("mastered"),
                "p_weak": make_node_state("mastered"),
                "p_drift": make_node_state("mastered"),
            },
        }

        # 1. Failing base node (G=1) pushes up_penalty to top.
        c_top = _make_card("c_top", "top", stability=30.0, difficulty=5.0, due=(today + timedelta(days=25)).isoformat(), last_review=(today - timedelta(days=5)).isoformat())
        c_base = _make_card("c_base", "p_healthy", stability=20.0, difficulty=5.0, due=today.isoformat(), last_review=(today - timedelta(days=20)).isoformat())
        up_evs = propagate_fire(
            roadmap, mastery, {"cards": [c_top, c_base]},
            trigger_node_id="p_healthy", grade=1, parent_event_id="evt-up",
            today=today, ref_now_utc=ref_now, desired_retention=0.90, enable_fuzz=False,
        )
        self.assertTrue(any(ev["direction"] == "up_penalty" and ev["card_id"] == "c_top" for ev in up_evs))
        self.assertLess(float(c_top["fsrs"]["stability"]), 30.0)  # type: ignore[index]
        self.assertLess(c_top["fsrs"]["due"], (today + timedelta(days=25)).isoformat())  # type: ignore[index]

        # 2. First fail on top (consec_fails=1, no failed_prereq_id) MUST NOT touch prereqs!
        p_h = _make_card("cp_h", "p_healthy", stability=40.0, due=(today + timedelta(days=38)).isoformat(), last_review=(today - timedelta(days=2)).isoformat())
        p_w = _make_card("cp_w", "p_weak", stability=5.0, due=(today - timedelta(days=10)).isoformat(), last_review=(today - timedelta(days=15)).isoformat())
        p_d = _make_card("cp_d", "p_drift", stability=12.0, imp_streak=3, due=(today + timedelta(days=2)).isoformat(), last_review=(today - timedelta(days=10)).isoformat())
        no_diag = propagate_fire(
            roadmap, mastery, {"cards": [p_h, p_w, p_d]},
            trigger_node_id="top", grade=1, parent_event_id="evt-nd",
            today=today, ref_now_utc=ref_now, desired_retention=0.90, consec_fails=1, enable_fuzz=False,
        )
        self.assertEqual(no_diag, [])

        # 3. Explicit failed_prereq_id hits ONLY that prereq (-30% S, due=today).
        exp_diag = propagate_fire(
            roadmap, mastery, {"cards": [p_h, p_w, p_d]},
            trigger_node_id="top", grade=1, parent_event_id="evt-exp",
            today=today, ref_now_utc=ref_now, desired_retention=0.90,
            failed_prereq_id="p_healthy", consec_fails=1, enable_fuzz=False,
        )
        self.assertEqual([ev["node_id"] for ev in exp_diag], ["p_healthy"])
        self.assertAlmostEqual(float(p_h["fsrs"]["stability"]), 28.0, places=2)  # type: ignore[index]
        self.assertEqual(p_h["fsrs"]["due"], today.isoformat())  # type: ignore[index]
        self.assertEqual(float(p_w["fsrs"]["stability"]), 5.0)  # type: ignore[index]

        # 4. Auto-detection at consec_fails >= 2 targets top 1–2 highest-blame prereqs (p_weak, p_drift).
        p_h2 = _make_card("cp_h2", "p_healthy", stability=40.0, due=(today + timedelta(days=38)).isoformat(), last_review=(today - timedelta(days=1)).isoformat())
        p_w2 = _make_card("cp_w2", "p_weak", stability=5.0, due=(today - timedelta(days=10)).isoformat(), last_review=(today - timedelta(days=15)).isoformat())
        p_d2 = _make_card("cp_d2", "p_drift", stability=12.0, imp_streak=3, due=(today + timedelta(days=2)).isoformat(), last_review=(today - timedelta(days=10)).isoformat())
        auto_diag = propagate_fire(
            roadmap, mastery, {"cards": [p_h2, p_w2, p_d2]},
            trigger_node_id="top", grade=1, parent_event_id="evt-auto",
            today=today, ref_now_utc=ref_now, desired_retention=0.90, consec_fails=2, enable_fuzz=False,
        )
        hit_nodes = {ev["node_id"] for ev in auto_diag if ev["direction"] == "down_diagnostic"}
        self.assertTrue(1 <= len(hit_nodes) <= 2)
        self.assertIn("p_weak", hit_nodes)
        self.assertIn("p_drift", hit_nodes)
        self.assertNotIn("p_healthy", hit_nodes)

    def test_review_log_honest_undo_calibration_and_cli_commands(self) -> None:
        today = date(2026, 12, 23)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="fire-cli",
                goals={"fire-cli": {"deadline": "2027-02-01", "desired_retention": 0.90, "why": "test"}},
            )
            seed_goal(
                tmp,
                "fire-cli",
                title="FIRe CLI",
                domain="programming",
                nodes=[
                    _enc_node("base", tier=0, exam_weight="high"),
                    _enc_node("top", tier=1, prerequisites=["base"], encompassings={"base": 0.8}),
                ],
                mastery_nodes={
                    "base": make_node_state("mastered"),
                    "top": make_node_state("in_progress"),
                },
                cards=[
                    _make_card("c_top", "top", stability=10.0, due=today.isoformat(), last_review=(today - timedelta(days=10)).isoformat()),
                    _make_card("c_base", "base", stability=20.0, difficulty=5.0, due=today.isoformat(), last_review=(today - timedelta(days=20)).isoformat()),
                ],
            )
            paths = resolve_paths(tmp)
            orig_cards = json.loads(paths.cards_path("fire-cli").read_text(encoding="utf-8"))
            orig_top_fsrs = dict(orig_cards["cards"][0]["fsrs"])
            orig_base_fsrs = dict(orig_cards["cards"][1]["fsrs"])

            # fire-preview CLI
            fp = run_script("tracker.py", ["--root", str(tmp), "fire-preview", "fire-cli", "top", "--json"])
            self.assertEqual(fp.returncode, 0, fp.stderr)
            fp_data = json.loads(fp.stdout)
            self.assertEqual(fp_data["down_credit"], [{"node_id": "base", "weight": 0.8}])

            # review-card with confidence=3 triggers FIRe credit on c_base
            rev = run_script(
                "tracker.py",
                ["--root", str(tmp), "review-card", "c_top", "--rating", "3", "--confidence", "3", "--today", today.isoformat(), "--json"],
            )
            self.assertEqual(rev.returncode, 0, rev.stderr)
            rev_data = json.loads(rev.stdout)
            self.assertEqual(rev_data["fire_summary"]["down_credit_cards"], 1)

            log_path = paths.review_log_path("fire-cli")
            events_after_rev = read_review_log_events(log_path)
            self.assertEqual(len(events_after_rev), 2)
            self.assertEqual(events_after_rev[0]["source_type"], "explicit")
            self.assertEqual(events_after_rev[1]["source_type"], "fire_implicit")

            # record-step logs explicit confidence_check
            st_ok = run_script(
                "tracker.py",
                ["--root", str(tmp), "record-step", "top", "--correct", "true", "--confidence", "high", "--today", today.isoformat(), "--json"],
            )
            self.assertEqual(st_ok.returncode, 0, st_ok.stderr)
            st_bad = run_script(
                "tracker.py",
                ["--root", str(tmp), "record-step", "top", "--correct", "false", "--confidence", "3", "--failed-prereq", "base", "--today", today.isoformat(), "--json"],
            )
            self.assertEqual(st_bad.returncode, 0, st_bad.stderr)
            self.assertIn("fire_summary", json.loads(st_bad.stdout))

            # undo-review restores c_top AND c_base and appends review_reverted (never deletes lines!)
            lines_before_undo = len(log_path.read_text(encoding="utf-8").splitlines())
            undo_res = run_script(
                "tracker.py",
                ["--root", str(tmp), "undo-review", "fire-cli", "--today", today.isoformat(), "--json"],
            )
            self.assertEqual(undo_res.returncode, 0, undo_res.stderr)
            undo_data = json.loads(undo_res.stdout)
            self.assertIs(undo_data["reverted"], True)
            self.assertEqual(undo_data["restored_fire_cards"], 1)
            lines_after_undo = len(log_path.read_text(encoding="utf-8").splitlines())
            self.assertEqual(lines_after_undo, lines_before_undo + 1)
            self.assertEqual(read_review_log_events(log_path)[-1]["type"], "review_reverted")

            restored_cards = json.loads(paths.cards_path("fire-cli").read_text(encoding="utf-8"))
            self.assertEqual(restored_cards["cards"][0]["fsrs"]["stability"], orig_top_fsrs["stability"])
            self.assertEqual(restored_cards["cards"][0]["fsrs"]["reps"], orig_top_fsrs["reps"])
            self.assertEqual(restored_cards["cards"][1]["fsrs"]["stability"], orig_base_fsrs["stability"])
            self.assertEqual(restored_cards["cards"][1]["fsrs"]["due"], orig_base_fsrs["due"])
            self.assertEqual(restored_cards["cards"][1]["fsrs"]["imp_streak"], 0)

            # Repeat undo-review safely returns nothing_to_undo.
            undo_noop = run_script("tracker.py", ["--root", str(tmp), "undo-review", "fire-cli", "--today", today.isoformat(), "--json"])
            self.assertEqual(undo_noop.returncode, 0, undo_noop.stderr)
            self.assertEqual(json.loads(undo_noop.stdout)["status"], "nothing_to_undo")

            # calibration counts strictly explicit un-reverted events (ignores fire_implicit and reverted).
            cal = run_script("tracker.py", ["--root", str(tmp), "calibration", "fire-cli", "--json"])
            self.assertEqual(cal.returncode, 0, cal.stderr)
            cal_data = json.loads(cal.stdout)
            self.assertEqual(cal_data["total_samples"], 2)
            self.assertEqual(cal_data["levels"]["3"]["accuracy_pct"], 50.0)
            self.assertEqual(cal_data["false_confident_count"], 1)

            # Pure unit check ignoring fire_implicit even if it carried confidence.
            mixed = [
                make_confidence_check_event("n1", 3, True, today=today),
                make_confidence_check_event("n1", 3, False, today=today),
                {"event_id": "imp1", "type": "fire_implicit", "source_type": "fire_implicit", "confidence": 1, "grade": 1},
            ]
            cal_unit = compute_confidence_calibration(mixed, goal_id="u")
            self.assertEqual(cal_unit["total_samples"], 2)
            self.assertAlmostEqual(cal_unit["overconfidence_gap"], 0.45, places=4)

    def test_benchmark_150_nodes_2000_cards_and_demo_html_integrity(self) -> None:
        today = date(2026, 12, 23)
        ref_now = datetime(2026, 12, 23, 4, 0, tzinfo=timezone.utc)

        # Build 150 nodes where "root_top" encompasses a ~35-node DAG (~460 cards).
        nodes: list[dict[str, object]] = []
        for i in range(150):
            enc: dict[str, float] = {}
            if i == 0:
                enc = {f"n_{j:03d}": 0.85 for j in range(1, 11)}
            elif 1 <= i <= 10:
                enc = {f"n_{10 + (i - 1) * 2 + k:03d}": 0.7 for k in (1, 2)}
            elif 11 <= i <= 30:
                enc = {f"n_{31 + (i % 5):03d}": 0.65}
            nodes.append(_enc_node(f"n_{i:03d}", tier=max(0, 3 - (i // 11)), encompassings=enc or None))

        roadmap = {"goal_id": "bench", "nodes": nodes}
        mastery = {
            "goal_id": "bench",
            "nodes": {f"n_{i:03d}": make_node_state("mastered" if i > 0 else "in_progress") for i in range(150)},
        }
        cards = [
            _make_card(
                f"bc_{i:04d}",
                f"n_{i % 150:03d}",
                stability=15.0 + (i % 20),
                difficulty=4.5,
                due=(today + timedelta(days=(i % 10))).isoformat(),
                last_review=(today - timedelta(days=10 + (i % 10))).isoformat(),
                reps=3,
            )
            for i in range(2000)
        ]
        cards_data = {"cards": cards}
        target_card = cards[0]

        t0 = time.perf_counter()
        tx = execute_card_review_with_fire(
            roadmap,
            mastery,
            cards_data,
            card_record=target_card,
            rating=3,
            today=today,
            now_utc=ref_now,
            desired_retention=0.90,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertGreater(tx.fire_summary["down_credit_nodes"], 20)
        self.assertGreater(tx.fire_summary["down_credit_cards"], 250)
        self.assertLess(elapsed_ms, 25.0, f"FIRe tick too slow: {elapsed_ms:.2f} ms")

        # Verify demo --html renders cleanly without innerHTML / inline onclick.
        with tempfile.TemporaryDirectory() as td:
            out_html = Path(td) / "demo_v12b.html"
            res = run_script("dashboard.py", ["--demo", "--html", "--no-open", "--today", today.isoformat(), "-o", str(out_html)])
            self.assertEqual(res.returncode, 0, res.stderr)
            html = out_html.read_text(encoding="utf-8")
            self.assertNotIn("innerHTML", html)
            self.assertNotRegex(html, r"\bonclick\s*=")
            for marker in ("undo_last_review", "fire-weight-badge", "calibration-block", "formatFireToastMessage"):
                self.assertIn(marker, html)

            # In-memory DesktopApi demo flow: review triggers FIRe + undo restores cleanly.
            api = DashboardApi(resolve_paths(Path(td)), demo_mode=True, today_override=today)
            gid = api.get_payload()["selected_goal"]
            r = api.review_card(gid, "card-demo-001", 3)
            self.assertEqual(r["fire_summary"]["down_credit_nodes"], 2)
            self.assertEqual(r["fire_summary"]["down_credit_cards"], 2)
            u = api.undo_last_review(gid)
            self.assertIs(u["undo"]["reverted"], True)
            self.assertEqual(u["undo"]["restored_fire_cards"], 2)


if __name__ == "__main__":
    unittest.main()
