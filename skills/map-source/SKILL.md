---
name: map-source
description: Convert raw user PDFs via ingest_pdf.py (producing .md + .toc.md + assets/), map sections to active roadmap nodes via sources_user, and rebuild goals/<goal_id>/gap_report.md.
---

# map-source — attach user materials

## Inputs
- Active goal from `scripts/tracker.py brief` (`goals/<goal_id>/roadmap.json` for targeted `sources_user` update only).
- User files in `sources/user/` (**STRICTLY READ-ONLY** — never move, rename, overwrite, or delete).

## Outputs
- `goals/<goal_id>/roadmap.json` (updated `sources_user` arrays only).
- `goals/<goal_id>/gap_report.md` (cumulative binding table + recalculated coverage).

## Protocol
1. **Preconditions:** run `tracker.py brief`. `Active goal: none` or missing `roadmap.json` -> `goal-init`.
2. **Convert raw/newer PDFs:** for any `.pdf` in `sources/user/` missing sibling `.md` or newer than `.md`, run `scripts/ingest_pdf.py <pdf_path>` (Win: `.venv\Scripts\python.exe`; POSIX: `.venv/bin/python`; flags: `-o`, `--patterns`, `--drop-pattern`, `--no-auto-headers`, `--render-pages auto|all|none`, `--dpi`, `--no-figures`). Also generates `<stem>.toc.md`. On error -> report; never fabricate page content.
3. **Select files:** user-named files, else all files in `sources/user/` not yet in any `sources_user` (skip generated files inside `assets/`). None -> jump to step 7.
4. **Targeted read & TOC (image guard):** read `<stem>.toc.md` first (headings + `<!-- Page N -->` line ranges), then read ONLY needed line ranges to confirm theory / worked examples / exercises. Open PNGs from `assets/` ONLY when directly required (diagrams/degraded formulas). Read raw PDF only if conversion failed. List unreadable pages in report.
5. **Map to nodes:** match by content (`title`, `target_bloom`, `benchmark_refs`). Coverage: `full` (theory + worked examples + exercises at `target_bloom`), `partial` (missing examples/exercises/depth), passing mention -> skip. Out-of-route sections -> report (do not auto-add nodes; suggest hidden prereq if needed).
6. **Update `roadmap.json`:** re-read, append paths to `sources_user` (`.md` first, original `.pdf` second; deduplicate; keep all other fields intact; UTF-8 indent 2). Store locators/coverage in `gap_report.md`, not in `roadmap.json`.
7. **Format gaps & `gap_report.md`:** compare vs `format_constraints` & `benchmarks` (calculator mismatch, answers-only vs full proof, low difficulty, missing task types, notation drift). Update `goals/<goal_id>/gap_report.md` cumulatively (keep existing binding rows; drop rows whose file left `sources_user`):
   - Covered = `full` row or non-empty `sources_auto`; Partial = `partial` only; Empty = both `sources_user` & `sources_auto` empty.
   - Sections: `# Gap report — <goal_id>` (`Updated: YYYY-MM-DD`), `## Summary` (total/covered/partial/empty + weight breakdown), `## Bindings` (`node | file | locator | coverage | examples | exercises`), `## Partial Nodes` (`node | tier | weight | missing`), `## Empty Nodes` (`node | tier | weight | dependents`, sorted tier asc -> weight), `## Format Gaps` (`constraint | in materials | risk | action`), `## Out-of-Route`, `## Processed Files` (`path | date | read issues`).
8. **Verify & report:** valid JSON (only `sources_user` changed), all paths exist, `sources/user/` untouched. Report covered count, top-5 empty nodes, main format gaps. Next: `fetch-source` or `diagnose`. Remind `/clear`.
