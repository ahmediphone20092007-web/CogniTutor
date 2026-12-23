"""Unit tests for Obsidian Markdown export, safe re-sync, and CLI integration."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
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

from obsidian_export import (  # noqa: E402
    export_goal_data_to_obsidian,
    export_goal_to_obsidian,
    make_short_obsidian_filename,
    sanitize_obsidian_filename,
    validate_export_dir,
)
from tracking.config import resolve_paths  # noqa: E402


class ObsidianExportTests(unittest.TestCase):
    def test_export_frontmatter_wikilinks_notes_sources_callouts_and_moc(self) -> None:
        today = date(2026, 12, 21)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="alg-goal",
                goals={
                    "alg-goal": {
                        "deadline": "2027-06-15",
                        "desired_retention": 0.9,
                        "why": "Master core algebra concepts",
                    }
                },
            )
            base_node = make_roadmap_node("base_vec", "Vectors: Intro | Basics?", tier=0, exam_weight="high")
            base_node.update(
                {
                    "why": 'Used everywhere: "dot" & cross products',
                    "notes": "Roadmap fallback note",
                    "high_weight": True,
                    "source_ref": {"file": "sources/user/ch1.pdf", "page": 12, "label": "Ch 1"},
                }
            )
            next_node = make_roadmap_node(
                "lin_maps",
                "Linear Maps / Matrices",
                tier=1,
                prerequisites=["base_vec"],
            )
            seed_goal(
                tmp,
                "alg-goal",
                title="Linear Algebra",
                domain="higher_math",
                nodes=[base_node, next_node],
                mastery_nodes={
                    "base_vec": make_node_state("mastered", bkt_p_mastery=0.95),
                    "lin_maps": make_node_state("in_progress", bkt_p_mastery=0.45, notes="Mastery override note"),
                },
                cards=[
                    {
                        "id": "c-1",
                        "node_id": "base_vec",
                        "type": "concept",
                        "front": "What is a basis?\nGive two conditions.",
                        "back": "Linearly independent\nand spans the space.",
                        "flagged_for_review": True,
                        "fsrs": {
                            "stability": 1.5,
                            "difficulty": 5.5,
                            "due": "2026-12-21",
                            "state": "review",
                            "reps": 4,
                            "lapses": 2,
                            "last_review": "2026-12-19",
                        },
                    }
                ],
                errors=[
                    {
                        "id": "e-1",
                        "date": "2026-12-20",
                        "node_id": "lin_maps",
                        "type": "rule",
                        "cbm_confidence": 3,
                        "hypercorrection_due": "2026-12-27",
                        "what_happened": "Swapped matrix multiplication order",
                        "root_cause": "Assumed commutativity",
                        "fix_action": "Check dimensions and order",
                        "resolved": False,
                    }
                ],
            )
            # Ensure base_vec reads roadmap fallback note while lin_maps uses mastery override note.
            paths = resolve_paths(tmp)
            result = export_goal_to_obsidian(paths, "alg-goal", today=today)
            self.assertEqual(result.exported_nodes, 2)
            self.assertEqual(result.written_files, 3)
            self.assertTrue(result.graph_config_written)
            self.assertEqual(result.output_dir, (tmp / "exports" / "obsidian" / "alg-goal").resolve())

            base_md = result.node_files["base_vec"].read_text(encoding="utf-8")
            self.assertIn("managed_by: cognitutor", base_md)
            self.assertIn('cognitutor_id: "base_vec"', base_md)
            self.assertIn('goal_id: "alg-goal"', base_md)
            self.assertIn('status: "mastered"', base_md)
            self.assertIn("high_weight: true", base_md)
            self.assertIn("red_flag: true", base_md)
            self.assertIn('aliases:\n  - "Vectors: Intro | Basics?"', base_md)
            self.assertIn('tags:\n  - "cognitutor"\n  - "domain/higher_math"\n  - "status/mastered"\n  - "priority/high"\n  - "flag/red"', base_md)
            self.assertNotIn("  - \"#", base_md)
            self.assertIn("## Зачем это нужно", base_md)
            self.assertIn('Used everywhere: "dot" & cross products', base_md)
            self.assertIn("## Мои заметки", base_md)
            self.assertIn("Roadmap fallback note", base_md)
            self.assertIn("## Источники", base_md)
            self.assertIn("Ch 1 — `sources/user/ch1.pdf`, стр. 12", base_md)
            self.assertIn("> [!question]- [F] What is a basis?", base_md)
            self.assertIn("> Give two conditions.", base_md)
            self.assertIn("> Linearly independent", base_md)
            self.assertIn("> and spans the space.", base_md)

            next_md = result.node_files["lin_maps"].read_text(encoding="utf-8")
            base_stem = result.node_files["base_vec"].stem
            self.assertIn(f"- [[{base_stem}|Vectors: Intro / Basics?]]", next_md)
            self.assertIn("Mastery override note", next_md)
            # One-way links only: base_vec must not link forward to lin_maps.
            next_stem = result.node_files["lin_maps"].stem
            self.assertNotIn(f"[[{next_stem}", base_md)

            moc_md = result.moc_path.read_text(encoding="utf-8")
            self.assertIn("managed_by: cognitutor", moc_md)
            self.assertIn("## Высокий вес", moc_md)
            self.assertIn("## Красный флаг", moc_md)
            self.assertIn("## Все темы", moc_md)
            self.assertIn(f"[[{base_stem}|", moc_md)
            self.assertIn(f"[[{next_stem}|", moc_md)

    def test_sanitize_filename_collisions_and_protected_dirs(self) -> None:
        self.assertEqual(sanitize_obsidian_filename("CON", "node_con"), "CON_topic")
        self.assertEqual(sanitize_obsidian_filename("aux.txt", "node_aux"), "aux.txt_topic")
        self.assertNotIn(":", sanitize_obsidian_filename("A:B*C?D<E>F|G[H]#I^J/K\\L", "fb"))
        self.assertEqual(sanitize_obsidian_filename("///:::", "fallback_id"), "fallback_id")

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            paths = resolve_paths(tmp)
            for forbidden in (
                tmp,
                tmp / "goals",
                tmp / "goals" / "g1",
                tmp / "state",
                tmp / "sources" / "user",
                tmp / "scripts",
                tmp / ".git",
            ):
                with self.subTest(forbidden=str(forbidden)):
                    with self.assertRaises(ValueError):
                        validate_export_dir(paths, forbidden)

            # Two nodes colliding case-insensitively get unique stems.
            write_profile(
                tmp,
                active_goal="col-goal",
                goals={"col-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "col-goal",
                nodes=[
                    make_roadmap_node("n1", "Topic: One"),
                    make_roadmap_node("n2", "topic one"),
                ],
                mastery_nodes={"n1": make_node_state("available"), "n2": make_node_state("available")},
            )
            out_dir = tmp / "exports" / "custom"
            res = export_goal_to_obsidian(paths, "col-goal", out_dir=out_dir, today=date(2026, 12, 21))
            stems_lower = {p.stem.casefold() for p in res.node_files.values()}
            self.assertEqual(len(stems_lower), 2)

    def test_safe_resync_preserves_user_files_and_other_goals(self) -> None:
        today = date(2026, 12, 21)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            vault = tmp / "user_vault"
            vault.mkdir()
            personal_note = vault / "Personal Note.md"
            personal_note.write_text("# My private note\nNever overwrite me.", encoding="utf-8")
            colliding_note = vault / "Shared Topic.md"
            colliding_note.write_text("# User own Shared Topic\nKeep intact!", encoding="utf-8")
            other_goal_note = vault / "Other Goal Topic.md"
            other_goal_note.write_text(
                '---\nmanaged_by: cognitutor\ngoal_id: "other-goal"\n---\n# Other\n',
                encoding="utf-8",
            )
            stale_same_goal = vault / "Old Removed Topic.md"
            stale_same_goal.write_text(
                '---\nmanaged_by: cognitutor\ngoal_id: "sync-goal"\n---\n# Stale\n',
                encoding="utf-8",
            )

            write_profile(
                tmp,
                active_goal="sync-goal",
                goals={"sync-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "sync-goal",
                nodes=[make_roadmap_node("shared_topic", "Shared Topic")],
                mastery_nodes={"shared_topic": make_node_state("available")},
            )
            paths = resolve_paths(tmp)
            res = export_goal_to_obsidian(paths, "sync-goal", out_dir=vault, today=today)

            # User's colliding note is untouched; CogniTutor wrote a disambiguated copy.
            self.assertEqual(colliding_note.read_text(encoding="utf-8"), "# User own Shared Topic\nKeep intact!")
            self.assertNotEqual(res.node_files["shared_topic"].name, colliding_note.name)
            self.assertTrue(personal_note.is_file())
            self.assertTrue(other_goal_note.is_file())
            self.assertFalse(stale_same_goal.exists())
            self.assertEqual(res.removed_stale, 1)

    def test_graph_config_preserved_unless_explicit_flag_and_cli(self) -> None:
        today = date(2026, 12, 21)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            vault = tmp / "vault"
            write_profile(
                tmp,
                active_goal="cli-goal",
                goals={"cli-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "cli-goal",
                nodes=[
                    make_roadmap_node("t1", "Topic One", tier=0),
                    make_roadmap_node("t2", "Topic Two", tier=1, prerequisites=["t1"]),
                ],
                mastery_nodes={"t1": make_node_state("mastered"), "t2": make_node_state("available")},
            )

            # First CLI export creates .obsidian/graph.json with showArrow and colorGroups.
            first = run_script(
                "tracker.py",
                [
                    "--root", str(tmp),
                    "--today", today.isoformat(),
                    "export-obsidian", "cli-goal",
                    "--out", str(vault),
                    "--json",
                ],
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            first_data = json.loads(first.stdout)
            self.assertTrue(first_data["graph_config_written"])
            graph_json_path = vault / ".obsidian" / "graph.json"
            cfg = json.loads(graph_json_path.read_text(encoding="utf-8"))
            self.assertIs(cfg["showArrow"], True)
            queries = {g["query"] for g in cfg["colorGroups"]}
            self.assertIn("tag:#flag/red", queries)
            self.assertIn("tag:#status/mastered", queries)
            self.assertIn("tag:#priority/high", queries)

            # Customize graph.json and verify default re-export does NOT overwrite it.
            custom_cfg = '{"custom": true}\n'
            graph_json_path.write_text(custom_cfg, encoding="utf-8")
            second = run_script(
                "tracker.py",
                [
                    "--root", str(tmp),
                    "--today", today.isoformat(),
                    "export-obsidian", "cli-goal",
                    "--out", str(vault),
                    "--json",
                ],
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertFalse(json.loads(second.stdout)["graph_config_written"])
            self.assertEqual(graph_json_path.read_text(encoding="utf-8"), custom_cfg)

            # Explicit --with-graph-config overwrites it.
            third = run_script(
                "tracker.py",
                [
                    "--root", str(tmp),
                    "--today", today.isoformat(),
                    "export-obsidian", "cli-goal",
                    "--out", str(vault),
                    "--with-graph-config",
                    "--json",
                ],
            )
            self.assertEqual(third.returncode, 0, third.stderr)
            self.assertTrue(json.loads(third.stdout)["graph_config_written"])
            rebuilt = json.loads(graph_json_path.read_text(encoding="utf-8"))
            self.assertIs(rebuilt["showArrow"], True)

    def test_graph_config_colors_filter_physics_and_foreign_protection(self) -> None:
        today = date(2026, 12, 21)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            vault = tmp / "vault"
            write_profile(
                tmp,
                active_goal="cfg-goal",
                goals={"cfg-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "cfg-goal",
                nodes=[
                    make_roadmap_node("n1", "Topic One", tier=0),
                    make_roadmap_node("n2", "Topic Two", tier=1, prerequisites=["n1"]),
                ],
                mastery_nodes={"n1": make_node_state("mastered"), "n2": make_node_state("available")},
            )
            paths = resolve_paths(tmp)
            res = export_goal_to_obsidian(paths, "cfg-goal", out_dir=vault, today=today)
            cfg = json.loads(res.graph_config_path.read_text(encoding="utf-8"))

            self.assertEqual(cfg["_managed_by"], "cognitutor")
            self.assertEqual(cfg["search"], "-file:_MOC")
            self.assertIs(cfg["showArrow"], True)
            self.assertGreaterEqual(cfg["repelStrength"], 12)
            self.assertGreaterEqual(cfg["linkDistance"], 160)
            self.assertLessEqual(cfg["centerStrength"], 0.4)
            self.assertIn("textFadeMultiplier", cfg)

            color_map = {}
            for group in cfg["colorGroups"]:
                rgb = group["color"]["rgb"]
                self.assertIsInstance(rgb, int)
                self.assertNotIsInstance(rgb, bool)
                color_map[group["query"]] = rgb

            self.assertEqual(color_map["tag:#status/mastered"], 1091314)
            self.assertEqual(color_map["tag:#status/in_progress"], 16098851)
            self.assertEqual(color_map["tag:#status/needs_review"], 15684432)
            self.assertEqual(color_map["tag:#flag/red"], 15684432)
            self.assertEqual(color_map["tag:#priority/high"], 8947967)
            self.assertEqual(color_map["tag:#status/available"], 9807270)

            # Foreign configs without _managed_by marker (even matching tags or empty defaults) are NEVER overwritten.
            for foreign in (
                {
                    "search": "path:MyNotes",
                    "colorGroups": [
                        {"query": "tag:#flag/red", "color": {"a": 1, "rgb": 16007006}},
                        {"query": "tag:#status/mastered", "color": {"a": 1, "rgb": 3462041}},
                    ],
                    "showArrow": True,
                },
                {"search": "", "colorGroups": [], "showArrow": False},
            ):
                with self.subTest(foreign=foreign):
                    raw_foreign = json.dumps(foreign, ensure_ascii=False)
                    res.graph_config_path.write_text(raw_foreign, encoding="utf-8")
                    kept = export_goal_to_obsidian(paths, "cfg-goal", out_dir=vault, today=today)
                    self.assertFalse(kept.graph_config_written)
                    self.assertEqual(res.graph_config_path.read_text(encoding="utf-8"), raw_foreign)

            # Explicitly marked CogniTutor graph.json updates cleanly.
            managed_cfg = {"_managed_by": "cognitutor", "search": "", "colorGroups": []}
            res.graph_config_path.write_text(json.dumps(managed_cfg), encoding="utf-8")
            updated = export_goal_to_obsidian(paths, "cfg-goal", out_dir=vault, today=today)
            self.assertTrue(updated.graph_config_written)
            self.assertEqual(json.loads(res.graph_config_path.read_text(encoding="utf-8"))["search"], "-file:_MOC")

    def test_short_russian_filenames_aliases_and_alt_dependencies_modules(self) -> None:
        today = date(2026, 12, 21)
        long_a = "Задачи с параметром: линейные и квадратные уравнения, расположение корней"
        long_b = "Задачи с параметром: трансцендентные, функциональные и графические методы"
        short_a = make_short_obsidian_filename(long_a, "param_1", max_length=32)
        self.assertLessEqual(len(short_a), 32)
        self.assertEqual(short_a, "Задачи с параметром")
        self.assertEqual(
            make_short_obsidian_filename("Прямые, углы и параллельность на плоскости", "geom_1", max_length=32),
            "Прямые, углы и параллельность",
        )

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            out_dir = tmp / "exports" / "alt"
            roadmap = {
                "goal_id": "alt-goal",
                "title": "Alt Dependencies",
                "domain": "stem_math",
                "edges": [{"source": "n_param_a", "target": "n_edge"}],
                "nodes": [
                    {
                        "id": "n_root",
                        "title": "Базовые дроби и проценты без калькулятора",
                        "tier": 0,
                        "exam_weight": "high",
                        "prerequisites": [],
                    },
                    {
                        "id": "n_param_a",
                        "title": long_a,
                        "tier": 1,
                        "exam_weight": "high",
                        "prereqs": ["n_root"],
                    },
                    {
                        "id": "n_param_b",
                        "title": long_b,
                        "tier": 2,
                        "requires": ["n_param_a"],
                        "depends_on": ["n_root"],
                        "parent": "n_root",
                    },
                    {
                        "id": "n_edge",
                        "title": "Итоговая тема по уравнениям",
                        "tier": 3,
                    },
                    {
                        "id": "n_mod_1",
                        "title": "Сектор окружности и длина дуги",
                        "tier": 0,
                        "module": "Планиметрия",
                    },
                    {
                        "id": "n_mod_2",
                        "title": "Касательная и секущая к окружности",
                        "tier": 0,
                        "section": "Планиметрия",
                    },
                ],
            }
            mastery = {
                "goal_id": "alt-goal",
                "nodes": {
                    n["id"]: make_node_state("available")
                    for n in roadmap["nodes"]
                },
            }
            profile = {
                "active_goal": "alt-goal",
                "default_desired_retention": 0.88,
                "goals": {"alt-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            }
            res = export_goal_data_to_obsidian(
                goal_id="alt-goal",
                roadmap=roadmap,
                mastery=mastery,
                cards_data={"cards": []},
                errors_data={"errors": []},
                profile=profile,
                out_dir=out_dir,
                today=today,
                paths=resolve_paths(tmp),
            )
            # Colliding short titles are disambiguated while staying compact.
            stem_a = res.node_files["n_param_a"].stem
            stem_b = res.node_files["n_param_b"].stem
            self.assertNotEqual(stem_a.casefold(), stem_b.casefold())
            self.assertLessEqual(len(stem_a), 32)
            self.assertLessEqual(len(stem_b), 48)

            text_a = res.node_files["n_param_a"].read_text(encoding="utf-8")
            self.assertIn(f'aliases:\n  - "{long_a}"', text_a)
            self.assertIn(f"# {long_a}", text_a)
            self.assertIn(f"[[{res.node_files['n_root'].stem}|", text_a)

            text_b = res.node_files["n_param_b"].read_text(encoding="utf-8")
            self.assertIn(f"[[{stem_a}|", text_b)
            self.assertIn(f"[[{res.node_files['n_root'].stem}|", text_b)

            text_edge = res.node_files["n_edge"].read_text(encoding="utf-8")
            self.assertIn(f"[[{stem_a}|", text_edge)

            # Unlinked nodes sharing a module receive module tag and link to a compact hub note.
            text_m1 = res.node_files["n_mod_1"].read_text(encoding="utf-8")
            text_m2 = res.node_files["n_mod_2"].read_text(encoding="utf-8")
            self.assertIn('  - "module/планиметрия"', text_m1)
            self.assertIn("[[Раздел — Планиметрия|Планиметрия]]", text_m1)
            self.assertIn("[[Раздел — Планиметрия|Планиметрия]]", text_m2)
            self.assertTrue((out_dir / "Раздел — Планиметрия.md").is_file())

    def test_export_renders_mental_model_and_misconceptions_only_when_non_empty(self) -> None:
        today = date(2026, 12, 21)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="mm-goal",
                goals={"mm-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "mm-goal",
                nodes=[
                    make_roadmap_node("empty_node", "Empty Node"),
                    make_roadmap_node("rich_node", "Rich Node"),
                ],
                mastery_nodes={
                    "empty_node": make_node_state("available"),
                    "rich_node": make_node_state(
                        "in_progress",
                        mental_model=["Always check the domain before canceling."],
                        misconceptions=["Assumed (a + b)^2 = a^2 + b^2."],
                    ),
                },
            )
            res = export_goal_to_obsidian(resolve_paths(tmp), "mm-goal", today=today)
            empty_md = res.node_files["empty_node"].read_text(encoding="utf-8")
            self.assertNotIn("## Ментальная модель", empty_md)
            self.assertNotIn("## Выявленные ловушки и заблуждения", empty_md)

            rich_md = res.node_files["rich_node"].read_text(encoding="utf-8")
            self.assertIn("## Ментальная модель\n\n- Always check the domain before canceling.", rich_md)
            self.assertIn(
                "## Выявленные ловушки и заблуждения\n\n- Assumed (a + b)^2 = a^2 + b^2.",
                rich_md,
            )

    def test_unicode_nfc_windows_sanitization_and_obsidian_uri_encoding(self) -> None:
        import unicodedata
        import urllib.parse

        from obsidian_export import build_obsidian_open_uri

        nfd_title = unicodedata.normalize("NFD", "Счётный йод: ёлка? \"тест\"... ")
        nfc_stem = sanitize_obsidian_filename(nfd_title, "fallback")
        self.assertTrue(unicodedata.is_normalized("NFC", nfc_stem))
        self.assertEqual(nfc_stem, unicodedata.normalize("NFC", nfc_stem))
        for bad in ('<', '>', ':', '"', '/', '\\', '|', '?', '*'):
            self.assertNotIn(bad, nfc_stem)
        self.assertFalse(nfc_stem.endswith("."))
        self.assertFalse(nfc_stem.endswith(" "))

        for reserved in ("CON", "PRN", "AUX", "NUL", "COM1", "LPT9"):
            self.assertEqual(sanitize_obsidian_filename(reserved, "fb"), f"{reserved}_topic")

        today = date(2026, 12, 23)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            write_profile(
                tmp,
                active_goal="nfc-goal",
                goals={"nfc-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            nfd_a = unicodedata.normalize("NFD", "Йогурт и ёж")
            nfd_b = unicodedata.normalize("NFD", "Свойство ёлки")
            seed_goal(
                tmp,
                "nfc-goal",
                title=nfd_a,
                nodes=[
                    make_roadmap_node("n_a", nfd_a, tier=0),
                    make_roadmap_node("n_b", nfd_b, tier=1, prerequisites=["n_a"]),
                ],
                mastery_nodes={"n_a": make_node_state("mastered"), "n_b": make_node_state("available")},
            )
            res = export_goal_to_obsidian(resolve_paths(tmp), "nfc-goal", today=today)
            stem_a = res.node_files["n_a"].stem
            self.assertTrue(unicodedata.is_normalized("NFC", stem_a))
            md_b = res.node_files["n_b"].read_text(encoding="utf-8")
            self.assertTrue(unicodedata.is_normalized("NFC", md_b))
            self.assertIn(f"[[{stem_a}|Йогурт и ёж]]", md_b)

            uri = build_obsidian_open_uri(res.node_files["n_a"])
            self.assertTrue(uri.startswith("obsidian://open?path="))
            decoded_path = urllib.parse.unquote(uri.split("path=", 1)[1])
            self.assertTrue(unicodedata.is_normalized("NFC", decoded_path))
            self.assertIn("Йогурт", decoded_path)

    def test_mathjax_normalization_preserves_code_blocks(self) -> None:
        from obsidian_export import normalize_math_for_obsidian

        sample = (
            "Inline \\(a + b\\) and escaped \\\\(c\\\\).\n"
            "Code span `\\(keep_inline\\)` stays intact.\n"
            "Block \\[x^2 + y^2 = z^2\\] here.\n"
            "```tex\n"
            "\\(keep_fenced\\)\n"
            "\\[keep_block\\]\n"
            "```\n"
            "After fence: \\(e^{i\\pi} + 1 = 0\\).\n"
        )
        normalized = normalize_math_for_obsidian(sample)
        self.assertIn("Inline $a + b$ and escaped \\\\(c\\\\).", normalized)
        self.assertIn("`\\(keep_inline\\)`", normalized)
        self.assertIn("Block $$x^2 + y^2 = z^2$$ here.", normalized)
        self.assertIn("\\(keep_fenced\\)", normalized)
        self.assertIn("\\[keep_block\\]", normalized)
        self.assertIn("After fence: $e^{i\\pi} + 1 = 0$.", normalized)

    def test_node_rename_removes_old_file_via_cognitutor_id(self) -> None:
        today = date(2026, 12, 23)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            vault = tmp / "vault"
            vault.mkdir()
            personal = vault / "Personal.md"
            personal.write_text("# Keep me\n", encoding="utf-8")

            write_profile(
                tmp,
                active_goal="ren-goal",
                goals={"ren-goal": {"deadline": None, "desired_retention": 0.88, "why": None}},
            )
            seed_goal(
                tmp,
                "ren-goal",
                title="Rename Goal",
                nodes=[make_roadmap_node("topic_1", "Original Title", tier=0)],
                mastery_nodes={"topic_1": make_node_state("available")},
            )
            paths = resolve_paths(tmp)
            first = export_goal_to_obsidian(paths, "ren-goal", out_dir=vault, today=today)
            old_file = first.node_files["topic_1"]
            self.assertTrue(old_file.is_file())

            # Rename node title keeping the same cognitutor_id.
            rm = json.loads(paths.roadmap_path("ren-goal").read_text(encoding="utf-8"))
            rm["nodes"][0]["title"] = "Renamed Topic"
            paths.roadmap_path("ren-goal").write_text(json.dumps(rm, indent=2, ensure_ascii=False), encoding="utf-8")

            second = export_goal_to_obsidian(paths, "ren-goal", out_dir=vault, today=today)
            new_file = second.node_files["topic_1"]
            self.assertNotEqual(old_file.name, new_file.name)
            self.assertFalse(old_file.exists())
            self.assertTrue(new_file.is_file())
            self.assertEqual(second.removed_stale, 1)
            self.assertTrue(personal.is_file())


if __name__ == "__main__":
    unittest.main()
