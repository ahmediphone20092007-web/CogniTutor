"""Tests for pure-stdlib FSRS-6 engine, exam planner, DAG readiness, CLI, UI, and speed."""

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
    write_json,
    write_profile,
)

ensure_scripts_on_path()

from fsrs_exam import (  # noqa: E402
    FSRS6_DEFAULT_WEIGHTS,
    build_daily_plan,
    dynamic_desired_retention,
    fsrs6_review_step,
    interval_for_retention,
    micro_interleave,
    next_stability_same_day,
    recompute_node_readiness,
    retrievability,
    schedule_interval_days,
    study_today,
)
from tracking.config import resolve_paths  # noqa: E402
from viz.desktop import DashboardApi  # noqa: E402


def _make_review_card(
    card_id: str,
    node_id: str,
    *,
    stability: float,
    difficulty: float = 5.0,
    due: str,
    last_review: str,
    reps: int = 3,
    lapses: int = 0,
    flagged: bool = False,
    state: str = "review",
) -> dict[str, object]:
    return {
        "id": card_id,
        "node_id": node_id,
        "type": "concept",
        "front": f"Q {card_id}",
        "back": f"A {card_id}",
        "flagged_for_review": flagged,
        "fsrs": {
            "stability": stability,
            "difficulty": difficulty,
            "due": due,
            "last_review": last_review,
            "state": state,
            "reps": reps,
            "lapses": lapses,
        },
    }


def _make_new_card(card_id: str, node_id: str, due: str) -> dict[str, object]:
    return {
        "id": card_id,
        "node_id": node_id,
        "type": "concept",
        "front": f"New Q {card_id}",
        "back": f"New A {card_id}",
        "fsrs": {
            "stability": None,
            "difficulty": None,
            "due": due,
            "state": "new",
            "reps": 0,
            "lapses": 0,
        },
    }


class FsrsExamEngineTests(unittest.TestCase):
    def test_fsrs6_math_invariants_same_day_and_rollover(self) -> None:
        self.assertEqual(len(FSRS6_DEFAULT_WEIGHTS), 21)
        for stability in (0.5, 2.5, 10.0, 40.0, 120.0):
            self.assertAlmostEqual(retrievability(stability, stability), 0.9, places=10)
            self.assertAlmostEqual(interval_for_retention(stability, 0.9), stability, places=10)

        # Reference points for w20 = 0.1542 at S = 40.
        self.assertAlmostEqual(interval_for_retention(40.0, 0.95), 16.1, delta=0.2)
        self.assertAlmostEqual(interval_for_retention(40.0, 0.85), 76.3, delta=0.2)

        # Same-day review: G=3 never shrinks S and has diminishing returns; G=1 shrinks down to >= 0.01.
        s0 = 10.0
        s1 = next_stability_same_day(s0, 3)
        s2 = next_stability_same_day(s1, 3)
        self.assertGreaterEqual(s1, s0)
        self.assertGreaterEqual(s2, s1)
        gain_ratio_1 = s1 / s0
        gain_ratio_2 = s2 / s1
        self.assertLessEqual(gain_ratio_2, gain_ratio_1 + 1e-12)

        s_fail = next_stability_same_day(0.02, 1)
        self.assertGreaterEqual(s_fail, 0.01)
        self.assertLessEqual(s_fail, 0.02)

        s_new_good, d_new_good = fsrs6_review_step("new", None, None, 0.0, 3)
        self.assertAlmostEqual(s_new_good, FSRS6_DEFAULT_WEIGHTS[2], places=6)
        self.assertTrue(1.0 <= d_new_good <= 10.0)

        # Anki-style study day boundary at 04:00 local time.
        self.assertEqual(study_today(datetime(2026, 12, 23, 3, 30)), date(2026, 12, 22))
        self.assertEqual(study_today(datetime(2026, 12, 23, 4, 5)), date(2026, 12, 23))

    def test_dynamic_retention_exam_safe_anti_fuzz_collapse_and_edge_dates(self) -> None:
        dr_far_hw = dynamic_desired_retention(0.90, 2.0, 60)
        dr_far_norm = dynamic_desired_retention(0.90, 1.0, 60)
        dr_far_low = dynamic_desired_retention(0.90, 0.5, 60)
        self.assertGreater(dr_far_hw, dr_far_norm)
        self.assertGreater(dr_far_norm, dr_far_low)

        dr_near_30 = dynamic_desired_retention(0.90, 2.0, 30)
        dr_near_10 = dynamic_desired_retention(0.90, 2.0, 10)
        dr_near_1 = dynamic_desired_retention(0.90, 2.0, 1)
        self.assertLess(dr_far_hw, dr_near_30)
        self.assertLess(dr_near_30, dr_near_10)
        self.assertLess(dr_near_10, dr_near_1)
        self.assertLessEqual(dr_near_1, 0.965)

        # Exam-safe card (very high stability) must not be clamped before exam.
        interval_safe, _rd, is_safe = schedule_interval_days(
            stability=200.0,
            base_dr=0.90,
            weight=1.0,
            tau_days=20,
            enable_fuzz=False,
        )
        self.assertTrue(is_safe)
        self.assertGreater(interval_safe, 20)

        # Anti-Fuzz-Collapse: clamping multiple cards yields spread across multiple days before exam.
        clamped_days = set()
        for idx in range(40):
            iv, _rd, safe = schedule_interval_days(
                stability=20.0,
                base_dr=0.90,
                weight=2.0,
                tau_days=20,
                enable_fuzz=True,
                fuzz_seed=f"card-{idx}:3:2026-12-23",
            )
            self.assertFalse(safe)
            self.assertGreaterEqual(iv, 1)
            self.assertLess(iv, 20)
            clamped_days.add(iv)
        self.assertGreaterEqual(len(clamped_days), 2)

        # Edge dates: None, tau=1, tau=0, tau<0 must never raise or divide by zero.
        for tau in (None, 1, 0, -5):
            iv, eff_dr, _safe = schedule_interval_days(
                stability=10.0,
                base_dr=0.90,
                weight=1.0,
                tau_days=tau,
                enable_fuzz=True,
                fuzz_seed="edge-card",
            )
            self.assertGreaterEqual(iv, 1)
            self.assertTrue(math.isfinite(eff_dr))
            if tau in (0, 1):
                self.assertEqual(iv, 1)

    def test_dual_mode_queue_pull_forward_micro_interleave_and_burden(self) -> None:
        today = date(2026, 12, 23)
        roadmap = {
            "goal_id": "exam-g",
            "nodes": [
                make_roadmap_node("n_high", "High Topic", exam_weight="high"),
                make_roadmap_node("n_low", "Low Topic", exam_weight="low"),
            ],
        }
        mastery = {
            "goal_id": "exam-g",
            "nodes": {
                "n_high": make_node_state("in_progress"),
                "n_low": make_node_state("in_progress"),
            },
        }

        # Catch-up mode: tau=60, due > limit (15 > 10), rho = 15/600 = 0.025 <= 0.50.
        catch_up_cards = []
        for i in range(15):
            # Vary elapsed days so retrievabilities differ strictly.
            s_val = 20.0
            last_rev = (today - timedelta(days=i * 2 + 1)).isoformat()
            catch_up_cards.append(
                _make_review_card(
                    f"c_cu_{i:02d}",
                    "n_low" if i < 10 else "n_high",
                    stability=s_val,
                    due=(today - timedelta(days=1)).isoformat(),
                    last_review=last_rev,
                )
            )
        catch_up_cards.append(_make_new_card("c_new_1", "n_high", today.isoformat()))

        cu_plan = build_daily_plan(
            roadmap,
            mastery,
            {"cards": catch_up_cards},
            {"exam_date": (today + timedelta(days=60)).isoformat(), "daily_review_limit": 10},
            today=today,
        )
        self.assertEqual(cu_plan["mode"], "catch_up")
        self.assertEqual(cu_plan["sort_strategy"], "retrievability_desc")
        self.assertEqual(cu_plan["new_cards_limit"], 0)
        # First card in catch-up should be among the highest retrievabilities (most recent review).
        self.assertGreaterEqual(cu_plan["queue"][0]["r_now"], 0.90)

        # Triage mode: tau=14 -> sorts by exam_ev_gain desc (vulnerable high-weight beats low-weight).
        triage_cards = [
            _make_review_card(
                "c_low_ok",
                "n_low",
                stability=30.0,
                due=today.isoformat(),
                last_review=(today - timedelta(days=3)).isoformat(),
            ),
            _make_review_card(
                "c_high_vuln",
                "n_high",
                stability=6.0,
                due=(today - timedelta(days=2)).isoformat(),
                last_review=(today - timedelta(days=8)).isoformat(),
            ),
            _make_new_card("c_new_triage", "n_high", today.isoformat()),
        ]
        tr_plan = build_daily_plan(
            roadmap,
            mastery,
            {"cards": triage_cards},
            {"exam_date": (today + timedelta(days=14)).isoformat(), "daily_review_limit": 10},
            today=today,
        )
        self.assertEqual(tr_plan["mode"], "triage")
        self.assertEqual(tr_plan["sort_strategy"], "exam_ev_gain_desc")
        self.assertEqual(tr_plan["new_cards_limit"], 0)
        self.assertEqual(tr_plan["queue"][0]["id"], "c_high_vuln")

        # Pull-forward inside 1..30 days when due < daily_limit.
        pf_cards = [
            _make_review_card(
                "c_pf_target",
                "n_high",
                stability=8.0,
                due=(today + timedelta(days=3)).isoformat(),
                last_review=(today - timedelta(days=2)).isoformat(),
            ),
        ]
        pf_plan = build_daily_plan(
            roadmap,
            mastery,
            {"cards": pf_cards},
            {"exam_date": (today + timedelta(days=25)).isoformat(), "daily_review_limit": 10},
            today=today,
        )
        self.assertEqual(pf_plan["pull_forward_count"], 1)
        self.assertTrue(pf_plan["queue"][0]["pull_forward"])

        # Micro-interleaving spreads consecutive cards of the same node_id.
        raw_seq = [
            {"id": "1", "node_id": "A"},
            {"id": "2", "node_id": "A"},
            {"id": "3", "node_id": "A"},
            {"id": "4", "node_id": "B"},
            {"id": "5", "node_id": "C"},
        ]
        interleaved = micro_interleave(raw_seq, window=5)
        self.assertEqual(len(interleaved), 5)
        self.assertEqual([x["node_id"] for x in interleaved[:4]], ["A", "B", "A", "C"])

        # High burden floors free_slots at 0 and yields new_cards_limit == 0 in normal mode.
        heavy_cards = [
            _make_review_card(
                f"c_h_{i}",
                "n_low",
                stability=1.0,
                due=(today + timedelta(days=1)).isoformat(),
                last_review=today.isoformat(),
            )
            for i in range(60)
        ]
        heavy_plan = build_daily_plan(
            roadmap,
            mastery,
            {"cards": heavy_cards},
            {"daily_review_limit": 20},
            today=today,
        )
        self.assertEqual(heavy_plan["mode"], "normal")
        self.assertEqual(heavy_plan["free_slots"], 0.0)
        self.assertEqual(heavy_plan["new_cards_limit"], 0)

    def test_topological_readiness_tail_score_leech_hysteresis_and_legacy_compat(self) -> None:
        today = date(2026, 12, 23)
        now_utc = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)

        # 1. Chain of 8 healthy mastered nodes (R ~= 0.90) with alpha=0.30 must NOT collapse top R_eff.
        chain_nodes = [
            make_roadmap_node(f"c{i}", f"Chain {i}", tier=i, prerequisites=[f"c{i-1}"] if i > 0 else [])
            for i in range(8)
        ]
        chain_mastery = {
            "goal_id": "chain",
            "nodes": {f"c{i}": make_node_state("mastered") for i in range(8)},
        }
        chain_cards = {
            "cards": [
                _make_review_card(
                    f"cc_{i}",
                    f"c{i}",
                    stability=10.0,
                    due=(today + timedelta(days=1)).isoformat(),
                    last_review=(today - timedelta(days=10)).isoformat(),
                )
                for i in range(8)
            ]
        }
        chain_rd = recompute_node_readiness({"goal_id": "chain", "nodes": chain_nodes}, chain_mastery, chain_cards, today=today, now_utc=now_utc)
        self.assertGreater(chain_rd["c7"]["r_eff"], 0.85)

        # 2. Tail score catches 20% weak cards (mastered -> needs_review), ignores 1 leech, spares mature card.
        roadmap = {
            "goal_id": "rd",
            "nodes": [
                make_roadmap_node("tail_drop", "Tail Drop"),
                make_roadmap_node("leech_safe", "Leech Safe"),
                make_roadmap_node("mature_safe", "Mature Safe"),
                make_roadmap_node("hyst_mastered", "Hyst Mastered"),
                make_roadmap_node("hyst_review", "Hyst Review"),
                make_roadmap_node("recover_ok", "Recover OK"),
                make_roadmap_node("override_hold", "Override Hold"),
                make_roadmap_node("no_cards_node", "No Cards"),
            ],
        }
        recent_override = (now_utc - timedelta(hours=2)).isoformat()
        mastery = {
            "goal_id": "rd",
            "nodes": {
                "tail_drop": make_node_state("mastered"),
                "leech_safe": make_node_state("mastered"),
                "mature_safe": make_node_state("mastered"),
                "hyst_mastered": make_node_state("mastered"),
                "hyst_review": make_node_state("needs_review", was_mastered=True),
                "recover_ok": make_node_state("needs_review", was_mastered=True, remedial=True, consec_fails=0),
                "override_hold": make_node_state("mastered", manual_override_at=recent_override),
                "no_cards_node": make_node_state("available"),
            },
        }
        cards: list[dict[str, object]] = []
        # tail_drop: 8 strong + 2 very weak (20% collapsed) -> mastered -> needs_review.
        for i in range(8):
            cards.append(_make_review_card(f"td_ok_{i}", "tail_drop", stability=30.0, due=(today + timedelta(days=20)).isoformat(), last_review=(today - timedelta(days=1)).isoformat()))
        for i in range(2):
            cards.append(_make_review_card(f"td_bad_{i}", "tail_drop", stability=1.0, due=(today - timedelta(days=20)).isoformat(), last_review=(today - timedelta(days=30)).isoformat()))

        # leech_safe: 5 strong + 1 leech (lapses=6) -> stays mastered!
        for i in range(5):
            cards.append(_make_review_card(f"ls_ok_{i}", "leech_safe", stability=30.0, due=(today + timedelta(days=20)).isoformat(), last_review=(today - timedelta(days=1)).isoformat()))
        cards.append(_make_review_card("ls_leech", "leech_safe", stability=0.5, due=(today - timedelta(days=50)).isoformat(), last_review=(today - timedelta(days=60)).isoformat(), lapses=6))

        # mature_safe: S=90, elapsed=14 -> high R, stays mastered.
        cards.append(_make_review_card("ms_1", "mature_safe", stability=90.0, due=(today + timedelta(days=76)).isoformat(), last_review=(today - timedelta(days=14)).isoformat()))

        # Hysteresis band (R_own ~= 0.82): mastered stays mastered, needs_review stays needs_review.
        elapsed_82 = round(interval_for_retention(20.0, 0.82))
        cards.append(_make_review_card("hm_1", "hyst_mastered", stability=20.0, due=(today + timedelta(days=5)).isoformat(), last_review=(today - timedelta(days=elapsed_82)).isoformat()))
        cards.append(_make_review_card("hr_1", "hyst_review", stability=20.0, due=(today + timedelta(days=5)).isoformat(), last_review=(today - timedelta(days=elapsed_82)).isoformat()))

        # recover_ok: R_own >= 0.88, Q20 >= 0.78, min_S >= 7.0, consec_fails == 0 -> clears remedial and returns to mastered.
        cards.append(_make_review_card("ro_1", "recover_ok", stability=15.0, due=(today + timedelta(days=10)).isoformat(), last_review=(today - timedelta(days=1)).isoformat()))

        # override_hold: manual_override_at within 24h prevents downgrade.
        cards.append(_make_review_card("oh_1", "override_hold", stability=1.0, due=(today - timedelta(days=20)).isoformat(), last_review=(today - timedelta(days=30)).isoformat()))

        rd = recompute_node_readiness(roadmap, mastery, {"cards": cards}, today=today, now_utc=now_utc, apply_to_mastery=True)
        self.assertEqual(rd["tail_drop"]["status"], "needs_review")
        self.assertEqual(rd["leech_safe"]["status"], "mastered")
        self.assertEqual(rd["leech_safe"]["leech_count"], 1)
        self.assertEqual(rd["mature_safe"]["status"], "mastered")
        self.assertEqual(rd["hyst_mastered"]["status"], "mastered")
        self.assertEqual(rd["hyst_review"]["status"], "needs_review")
        self.assertEqual(rd["recover_ok"]["status"], "mastered")
        self.assertFalse(rd["recover_ok"]["remedial"])
        self.assertEqual(rd["override_hold"]["status"], "mastered")
        self.assertEqual(rd["no_cards_node"]["status"], "available")
        self.assertFalse(rd["no_cards_node"]["has_cards"])
        # Never returns any node to locked.
        for info in rd.values():
            self.assertNotEqual(info["status"], "locked")

    def test_cli_today_set_exam_config_context_and_review_card(self) -> None:
        today = date(2026, 12, 23)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="exam-cli",
                goals={"exam-cli": {"deadline": "2027-02-01", "desired_retention": 0.88, "why": "final"}},
            )
            seed_goal(
                tmp,
                "exam-cli",
                title="Exam CLI",
                domain="programming",
                nodes=[
                    make_roadmap_node("topic_a", "Topic A", exam_weight="high"),
                    make_roadmap_node("topic_b", "Topic B", tier=1, prerequisites=["topic_a"]),
                ],
                mastery_nodes={
                    "topic_a": make_node_state("mastered"),
                    "topic_b": make_node_state("available"),
                },
                cards=[
                    _make_review_card(
                        "c_cli_1",
                        "topic_a",
                        stability=12.0,
                        due=today.isoformat(),
                        last_review=(today - timedelta(days=10)).isoformat(),
                        flagged=True,
                    )
                ],
            )

            cfg_res = run_script(
                "tracker.py",
                ["--root", str(tmp), "set-exam-config", "exam-cli", "--exam-date", "2027-01-20", "--daily-limit", "45", "--json"],
            )
            self.assertEqual(cfg_res.returncode, 0, cfg_res.stderr)
            cfg_data = json.loads(cfg_res.stdout)
            self.assertEqual(cfg_data["exam_date"], "2027-01-20")
            self.assertEqual(cfg_data["daily_review_limit"], 45)

            today_res = run_script(
                "tracker.py",
                ["--root", str(tmp), "today", "exam-cli", "--today", today.isoformat(), "--json"],
            )
            self.assertEqual(today_res.returncode, 0, today_res.stderr)
            today_data = json.loads(today_res.stdout)
            self.assertEqual(today_data["exam_date"], "2027-01-20")
            self.assertEqual(today_data["flagged_card_ids"], ["c_cli_1"])
            self.assertIn("c_cli_1", today_data["handoff_prompt_ru"])

            ctx_res = run_script(
                "tracker.py",
                ["--root", str(tmp), "context", "topic_a", "--today", today.isoformat()],
            )
            self.assertEqual(ctx_res.returncode, 0, ctx_res.stderr)
            self.assertIn("Exam: 2027-01-20", ctx_res.stdout)
            self.assertIn("Readiness: R_own=", ctx_res.stdout)

            # Failing a card increments consec_fails in mastery.json.
            rev_res = run_script(
                "tracker.py",
                ["--root", str(tmp), "review-card", "c_cli_1", "--rating", "1", "--today", today.isoformat(), "--json"],
            )
            self.assertEqual(rev_res.returncode, 0, rev_res.stderr)
            saved_m = json.loads((tmp / "state" / "goals" / "exam-cli" / "mastery.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_m["nodes"]["topic_a"]["consec_fails"], 1)

    def test_ui_today_tab_xss_safety_desktop_api_and_benchmark(self) -> None:
        today = date(2026, 12, 23)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # Demo HTML includes Today tab, daily_plan, handoff prompt, and zero inline onclick / innerHTML.
            demo_html = tmp / "demo_v12a.html"
            res = run_script(
                "dashboard.py",
                ["--demo", "--html", "--no-open", "--today", today.isoformat(), "-o", str(demo_html), "--json"],
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            html = demo_html.read_text(encoding="utf-8")
            self.assertNotIn("innerHTML", html)
            self.assertNotRegex(html, r"\bonclick\s*=")
            for marker in ("tab-today-btn", "buildTodayStage", "today-copy-handoff-btn", "inspector-readiness", "update_exam_config"):
                self.assertIn(marker, html)

            match = re.search(r'<script id="cogni-data" type="application/json">(.*?)</script>', html, flags=re.DOTALL)
            assert match is not None
            demo_payload = json.loads(match.group(1))
            demo_goal = demo_payload["goals"][0]
            self.assertIn("daily_plan", demo_goal)
            self.assertEqual(demo_goal["daily_plan"]["tau_days"], 42)
            self.assertTrue(bool(demo_goal["daily_plan"]["handoff_prompt_ru"]))

            # XSS payloads in goal/node titles are escaped in embedded JSON.
            xss = "</script><img src=x onerror=alert(1)>"
            write_profile(
                tmp,
                active_goal="xss-v12a",
                goals={"xss-v12a": {"deadline": "2027-02-01", "desired_retention": 0.90, "why": xss}},
            )
            seed_goal(
                tmp,
                "xss-v12a",
                title=xss,
                nodes=[make_roadmap_node("n1", xss, exam_weight="high")],
                mastery_nodes={"n1": make_node_state("available")},
                cards=[_make_review_card("c1", "n1", stability=5.0, due=(today + timedelta(days=3)).isoformat(), last_review=(today - timedelta(days=2)).isoformat())],
            )
            xss_html_path = tmp / "xss.html"
            xss_res = run_script("dashboard.py", ["--root", str(tmp), "--html", "-o", str(xss_html_path)])
            self.assertEqual(xss_res.returncode, 0, xss_res.stderr)
            xss_html = xss_html_path.read_text(encoding="utf-8")
            self.assertNotIn("</script><img", xss_html)
            self.assertIn(r"\u003c/script\u003e", xss_html)

            # DesktopApi update_exam_config and get_daily_plan.
            api = DashboardApi(resolve_paths(tmp), today_override=today)
            upd = api.update_exam_config("xss-v12a", "2027-01-15", 35)
            self.assertEqual(upd["config"]["exam_date"], "2027-01-15")
            self.assertEqual(upd["config"]["daily_review_limit"], 35)
            plan = api.get_daily_plan("xss-v12a")
            self.assertEqual(plan["exam_date"], "2027-01-15")
            self.assertEqual(plan["daily_review_limit"], 35)

        # Performance benchmark: 150 nodes + 2000 cards must complete well under 100 ms (target < 50 ms).
        bench_nodes = [
            make_roadmap_node(
                f"n_{i:03d}",
                f"Node {i}",
                tier=i // 15,
                prerequisites=[f"n_{i - 15:03d}"] if i >= 15 else [],
                exam_weight="high" if i % 4 == 0 else "medium",
            )
            for i in range(150)
        ]
        bench_roadmap = {"goal_id": "bench", "nodes": bench_nodes}
        bench_mastery = {
            "goal_id": "bench",
            "nodes": {f"n_{i:03d}": make_node_state("mastered" if i < 60 else "in_progress") for i in range(150)},
        }
        bench_cards = {
            "cards": [
                _make_review_card(
                    f"bc_{i:04d}",
                    f"n_{i % 150:03d}",
                    stability=2.0 + (i % 45),
                    difficulty=3.0 + (i % 6),
                    due=(today + timedelta(days=(i % 30) - 10)).isoformat(),
                    last_review=(today - timedelta(days=(i % 15) + 1)).isoformat(),
                    lapses=1 if i % 17 == 0 else 0,
                    flagged=(i % 100 == 0),
                )
                for i in range(2000)
            ]
        }
        bench_cfg = {"exam_date": (today + timedelta(days=30)).isoformat(), "daily_review_limit": 60, "desired_retention": 0.90}

        t0 = time.perf_counter()
        rd_bench = recompute_node_readiness(bench_roadmap, bench_mastery, bench_cards, today=today)
        plan_bench = build_daily_plan(bench_roadmap, bench_mastery, bench_cards, bench_cfg, today=today, readiness=rd_bench)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        self.assertEqual(len(rd_bench), 150)
        self.assertGreater(plan_bench["today_count"], 0)
        self.assertLess(elapsed_ms, 100.0, f"Scheduler tick too slow: {elapsed_ms:.2f} ms")


if __name__ == "__main__":
    unittest.main()
