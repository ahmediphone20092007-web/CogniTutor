---
name: map-source
description: Convert raw user PDFs via ingest_pdf.py (.md + .toc.md + assets/), clarify chapters on large PDFs, map sections to roadmap nodes (sources_user, source_ref, why, soft prerequisites), analyze past exams for high_weight, and rebuild gap_report.md.
---

# map-source — attach user materials & analyze past exams

## Inputs
- Active goal from `scripts/tracker.py brief` (`goals/<goal_id>/roadmap.json` for targeted updates only).
- User files in `sources/user/` and optionally `goals/<goal_id>/benchmarks/` (**STRICTLY READ-ONLY** — never move, rename, overwrite, or delete).

## Outputs
- `goals/<goal_id>/roadmap.json` (updated `sources_user`, optional `source_ref`, `why`, soft `prerequisites`, and `high_weight`/`exam_weight` when analyzing past exams)
- `goals/<goal_id>/gap_report.md` (cumulative binding table + recalculated coverage)

## Protocol
1. **Preconditions:** run `tracker.py brief`. `Active goal: none` or missing `roadmap.json` -> `goal-init`.
2. **Convert raw/newer PDFs:** for any `.pdf` in `sources/user/` missing sibling `.md` or newer than `.md`, run `scripts/ingest_pdf.py <pdf_path>` (Win: `.venv\Scripts\python.exe`; POSIX: `.venv/bin/python`; flags: `-o`, `--patterns`, `--drop-pattern`, `--no-auto-headers`, `--render-pages auto|all|none`, `--dpi`, `--no-figures`). Also generates `<stem>.toc.md`. On error -> report; never fabricate page content.
3. **Select files & clarify large PDFs:** user-named files, else unlinked files in `sources/user/` (skip `assets/`). **Clarification Gate:** for large PDFs (e.g., >50 pages or full textbook), read `<stem>.toc.md` FIRST and ask which chapters/sections to map (`A / B / C`) instead of parsing everything blindly. None -> jump to step 8.
4. **Targeted read (image guard):** read ONLY the confirmed line ranges (`<!-- Page N -->` / headings). Open PNGs from `assets/` ONLY when directly required (diagrams/degraded formulas). Read raw PDF only if conversion failed. Record unreadable pages.
5. **Map to nodes:** match by content (`title`, `target_bloom`, `benchmark_refs`). Coverage: `full` (theory + worked examples + exercises at `target_bloom`), `partial` (missing examples/exercises/depth), passing mention -> skip. Suggest soft `prerequisites` if textbook reveals missing foundations (confirm before adding hidden nodes).
6. **Past exams / tickets scenario (when user attaches exams, variants, or `benchmarks/`):**
   - Count task frequency per node across attached variants/tickets (or mark explicit official weights).
   - Propose `high_weight: true` (and `exam_weight: "high"`) for frequently tested or high-score nodes (>=10% of tasks/points or repeated across variants); record exact refs (`VAR-1#5`) in `benchmark_refs` after user confirmation.
7. **Update `roadmap.json`:** re-read, append paths to `sources_user` (`.md` first, original `.pdf` second; dedupe; UTF-8 indent 2). Populate missing:
   - `source_ref`: `[{"file": "sources/user/...", "page": <N|"section">, "label": "<short title>"}]`
   - `why`: 1 concise line on why this topic matters / where used (only if missing).
   - `encompassings`: optional `{"<base_id>": 0.3..1.0}` ONLY if exercises genuinely practice `<base_id>` (never auto-copy `prerequisites`).
   - `high_weight` / `exam_weight` (from step 6, if confirmed).
   - Keep detailed locators/coverage tables in `gap_report.md`.
8. **Format gaps & `gap_report.md`:** compare vs `format_constraints` & `benchmarks` (calculator mismatch, answers-only vs full proof, low difficulty, missing task types, notation drift). Update `goals/<goal_id>/gap_report.md` cumulatively:
   - Covered = `full` row or non-empty `sources_auto`; Partial = `partial` only; Empty = both empty.
   - Sections: `# Gap report — <goal_id>` (`Updated: YYYY-MM-DD`), `## Summary`, `## Bindings` (`node | file | locator | coverage | examples | exercises`), `## Partial Nodes`, `## Empty Nodes` (`tier` asc -> weight), `## Format Gaps`, `## Out-of-Route`, `## Processed Files`.
9. **Verify & report:** run `tracker.py validate-roadmap`, confirm all paths exist and `sources/user/` is untouched. Report covered count, newly flagged `high_weight` nodes, top-5 empty nodes, main format gaps. Next: `fetch-source` or `diagnose`. Remind to start a new chat (or run `/clear` if supported).
