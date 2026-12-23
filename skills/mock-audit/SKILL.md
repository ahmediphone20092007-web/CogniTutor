---
name: mock-audit
description: Clarify exam format up front, run hint-free full/mini mock from benchmarks/ with dual-axis content+format audit, verify via math_check.py/tests, apply Red Flag trigger, and build an 80/20 deadline plan.
---

# mock-audit — mock exam & format audit

## Inputs (fixed cache order; no raw JSON / SPEC / pedagogy_rules reads)
1. `docs/pedagogy_lite.md` -> this skill -> 1 `domains/<domain>.md` (fallback `universal.md`).
2. `scripts/tracker.py brief` -> `scripts/tracker.py context <node_id>` (per mapped node).
3. `goals/<goal_id>/benchmarks/`, `goals/<goal_id>/goal_spec/`, node sources (`<stem>.toc.md` first, targeted lines only; `assets/` PNGs only if essential).

## Outputs
- State via `scripts/tracker.py`: `record-step` (1 call/node), `add-card` (post-fix only), `outer-fringe` check.
- Log: `state/goals/<goal_id>/sessions/YYYY-MM-DD_mock-audit.md`.

Status/prereq/outer-fringe/date defs: `skills/diagnose/SKILL.md`.

## Protocol
1. **Preconditions:** load `docs/pedagogy_lite.md`, run `tracker.py brief`. `Active goal: none` -> `goal-init`; error -> stop & report. Load 1 `domains/<domain>.md`. Note if `benchmarks/` is empty.
2. **Clarify exam format BEFORE starting (Clarification Gate):** if not already locked in `goal_spec/` or `format_constraints`, ask 1 short `A / B / C` round confirming:
   - **Task format:** multiple-choice test / written full solutions / oral ticket / live coding.
   - **Scope & length:** `full` variant vs `mini` (3–5 tasks: `high_weight`, `red_flag`, `needs_review`/`provisional`).
   - **Timer & strictness:** strict exam timing + grading rubric / tool bans (no calculator, proofs required, etc.).
3. **Assemble variant:** map each task internally to `node_id`s; interleave; **hide topic/node/method names pre-submission**. Sources: `benchmarks/` -> `sources_user`/`sources_auto` (L1–L3) -> custom analog tagged `[unverified]` (verified pre-issue). Require brief reasoning + solution + `C=1/2/3` per task.
4. **Run (no hints, delayed feedback):** forbid hints, interim confirmations, or topic names. Grade ONLY after full submission. Require `C=1/2/3` before grading.
5. **Dual-axis audit (Verify BEFORE verdict):**
   - **Axis A — Content:** `stem_math` mandatory `scripts/math_check.py` (`eval`/`equiv`/`check-eq`/`solve-eq`, `solve-eq` agent-only); `higher_math` optional `math_check.py` + proof check; `programming` run basic/edge/negative tests + complexity/security; others follow `domains/<domain>.md`.
   - **Axis B — Format (`format_constraints` + `goal_spec/`):** grade `OK` / `Partial (risk)` / `Fail (lost pts)` on ODZ/equivalence, full case split/root filter, justifications, tool bans, domain conventions. **Hard rule:** right answer + critical format fail != `format_ok: true`.
6. **Debrief, errors & Red Flag trigger:** show summary table `| # | node | C | content | format | error_type | note |`. Give 3-part feedback (broke -> principle -> next action). `C=3` + error -> immediate counterexample + 7d hypercorrection. **Red Flag trigger:** if systemic failures hit completed/high-weight nodes (or `red_flag=true`), stop recommending new topics and propose changing strategy (repair base, re-read concrete textbook section, switch to `drill` or `unstick`).
7. **Persist (ONE call per tested node):**
   `scripts/tracker.py record-step <node_id> --correct <true|false> --cbm <1|2|3> [--status ...] [--gate-true ...] [--gate-false ...] [--misconception "..."] [--resolve-misconception "<substr>"] [--error-type <slip|lapse|rule|knowledge> --what "..." --cause "..." --fix "..."]`
   - Clean pass (content `OK`, format `OK`, `C>=2`, sound logic) -> `--correct true --gate-true format_ok --gate-true interleaved_transfer` (+ `cbm_c3` if `C=3`; `serial_3_or_bkt` if threshold met).
   - Format fail w/ right answer -> `--correct false --gate-false format_ok` (+ `--status needs_review` if `mastered`).
   - Content error/skip/`C=1` guess -> `--correct false --gate-false delayed_24h --gate-false interleaved_transfer` (+ `--status needs_review` if `mastered`/`provisional`; `--misconception "..."` on `C=3` wrong).
   - `mastered` ONLY when all 6 flags true.
   - Add 0-token FSRS cards (`lapse`/`rule` post-fix only; no card for `slip`). Verify `tracker.py outer-fringe`.
8. **80/20 plan & close:** rank top 3–5 priorities (`C=3` misconceptions -> `red_flag`/high-weight gaps -> systemic format leaks). If `deadline <= 21d`, offer raising `desired_retention` to 0.92–0.95 (never >0.95, with consent). Save `state/goals/<goal_id>/sessions/YYYY-MM-DD_mock-audit.md`. Candid summary (content vs format separately, next step). Remind to start a new chat (or run `/clear` if supported).
