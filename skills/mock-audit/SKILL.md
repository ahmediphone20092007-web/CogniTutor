---
name: mock-audit
description: Hint-free mock exam or mini-mock from benchmarks/ and format_constraints with dual-axis content + formatting audit, domain verification, single-call tracker.py record-step updates, and 80/20 deadline plan.
---

# mock-audit — mock exam & format audit

## Inputs (fixed cache order; no raw JSON / SPEC / pedagogy_rules reads)
1. `docs/pedagogy_lite.md` -> this skill -> 1 `domains/<domain>.md` (fallback `universal.md`).
2. `scripts/tracker.py brief` -> `scripts/tracker.py context <node_id>` (per mapped node).
3. `goals/<goal_id>/benchmarks/`, `goals/<goal_id>/goal_spec/`, node sources (read `<stem>.toc.md` first, targeted lines only; open `assets/` PNGs only if essential).

## Outputs
- State via `scripts/tracker.py`: `record-step` (1 call/node), `add-card` (post-fix only), `outer-fringe` check.
- Log: `state/goals/<goal_id>/sessions/YYYY-MM-DD_mock-audit.md`.

Status/prereq/outer-fringe/date defs: `skills/diagnose/SKILL.md`.

## Protocol
1. **Preconditions:** load `docs/pedagogy_lite.md`, run `tracker.py brief`. `Active goal: none` -> `goal-init`; error -> stop & report. Load 1 `domains/<domain>.md` (check per-node domains via `context`). Note if `benchmarks/` is empty.
2. **Assemble variant:** offer `full` (unused benchmark variant or weighted equivalent) or `mini` (3–5 tasks: `high` weight, `needs_review`/`provisional`, or chosen section). Map each task internally to `node_id`s; interleave; **hide topic/node/method names pre-submission**. Sources: `benchmarks/` -> `sources_user`/`sources_auto` (L1–L3) -> custom analog tagged `[unverified]` (verified pre-issue). State `format_constraints`, time limit, and ask for raw-thinking + full solution + `C=1/2/3` per task.
3. **Run (no hints, delayed feedback):** forbid hints, interim confirmations, or topic names. Grade ONLY after full variant submission. Require `C=1/2/3` before grading any task.
4. **Dual-axis audit:**
   - **Axis A — Content:** `stem_math` mandatory `scripts/math_check.py` (`eval`/`equiv`/`check-eq`/`solve-eq`, `solve-eq` agent-only; no mental math); `higher_math` optional `math_check.py` + logical proof check; `programming` run basic/edge/negative tests + complexity/security; others follow `domains/<domain>.md` (do NOT call `math_check.py`).
   - **Axis B — Format (`format_constraints` + `goal_spec/`):** grade `OK` / `Partial (risk)` / `Fail (lost pts)` on ODZ/equivalence, full case split/root filter, non-school proofs, justified diagrams, tool bans/domain conventions. **Hard rule:** right answer + critical format fail != `format_ok: true`. Keep content & format separate.
5. **Debrief & errors:** show summary table `| # | node | C | content | format | error_type | note |`. Give 3-part feedback (broke -> principle -> next action) per error/format defect. `C=3` + error -> immediate refutation + 7d hypercorrection.
6. **Persist (ONE call per tested node):**
   `scripts/tracker.py record-step <node_id> --correct <true|false> --cbm <1|2|3> [--status ...] [--gate-true ...] [--gate-false ...] [--error-type <slip|lapse|rule|knowledge> --what "..." --cause "..." --fix "..."]`
   - Clean pass (content `OK`, format `OK`, `C>=2`) -> `--correct true`, `--gate-true format_ok`, `--gate-true interleaved_transfer` (+ `cbm_c3` if C=3; `serial_3_or_bkt` if 3-streak / BKT >=0.95 / >=0.98 key prereq).
   - Format fail w/ right answer -> `--correct false --gate-false format_ok` (+ `--status needs_review` if `mastered`).
   - Content error/skip -> `--correct false --gate-false delayed_24h --gate-false interleaved_transfer` (+ `--status needs_review` if `mastered`/`provisional`).
   - `mastered` ONLY when all 6 gate flags true.
   - Add FSRS cards (`lapse`/`rule` ONLY after fix + explanation) via `scripts/tracker.py add-card <node_id> --front "..." --back "..." --type <concept|cloze|contrast>`. For `slip`: no card, give short self-check list.
   - Recalc outer fringe on status changes; verify w/ `tracker.py outer-fringe`.
7. **80/20 plan & close:** read `deadline` & `retention` from `brief`: rank top 3–5 priorities (1: `C=3` misconceptions, 2: failed high-dependent prereqs & `high` weight, 3: systemic format losses). If `deadline <= 21d`, offer raising `desired_retention` to 0.92–0.95 (never >0.95, only w/ consent). Save `state/goals/<goal_id>/sessions/YYYY-MM-DD_mock-audit.md` (suffix `_2`/`_3` if exists). Give candid summary (content vs format separately, main point leaks, next step). Remind `/clear`.
