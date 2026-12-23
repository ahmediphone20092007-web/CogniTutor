---
name: diagnose
description: Baseline diagnostic via 5–8 bottom-up DAG tasks with reasoning-aloud + CBM 1–3 confidence using tracker.py; detects guesses, logs misconceptions, KST frontier, and node levels.
---

# diagnose — find knowledge frontier

## Inputs (fixed cache order; no raw JSON / SPEC / pedagogy_rules reads)
1. `docs/pedagogy_lite.md` -> this skill -> 1 `domains/<domain>.md` (fallback `universal.md`).
2. `scripts/tracker.py brief` (`;` on Win PS 5.1, never `&&`; OS venv Python) + `outer-fringe` -> `scripts/tracker.py context <node_id>`.

## Outputs
- Node `level`/`status`/`last_studied`/`next_review`, errors, and `--misconception` via `scripts/tracker.py record-step` (no BKT/gate updates in diagnose).
- Log: `state/goals/<goal_id>/sessions/YYYY-MM-DD_diagnose.md`.

## Shared Definitions (`diagnose`, `learn`, `review`, `fetch-source`, `mock-audit`, `drill`, `unstick`)
- **Statuses:** `locked` -> `available` -> `in_progress` -> `provisional` -> `mastered`; `needs_review` = failed delayed check/review. (`locked` is soft in UI/`learn`: warns & offers base, does not hard-block explicit choice.)
- **Closed prereq:** `provisional` or `mastered`.
- **Outer-fringe recalc:** `locked` -> `available` if all prereqs closed; `available` -> `locked` if any unclosed; never touch `in_progress`/`provisional`/`mastered`/`needs_review`.
- **Dates:** `YYYY-MM-DD`; tomorrow = today + 1d.

## Protocol

### 0. Preconditions
1. Load `docs/pedagogy_lite.md`, run `tracker.py brief`. `Active goal: none` -> `goal-init`. Validation error -> stop & report.
2. Load 1 `domains/<domain>.md` from `brief` (fallback `universal.md`).

### 1. Slice Plan
1. Candidates: `locked`/`available` nodes w/ `last_studied = null` (prioritize `tier` asc -> dependents desc -> `high_weight`/`exam_weight`).
2. Slice size: 5–8 tasks (offer follow-up slice if more remain).

### 2. Task Selection (Targeted Reads + Image Guard)
- Call `tracker.py context <node_id>` (read `format_constraints`, `target_bloom`, `benchmark_refs`, `mental_model`, `misconceptions`, direct prereq context, source paths).
- 1 task = 1 node at `target_bloom`, no hints or method name.
- Source priority: `benchmark_refs` -> `sources_user`/`sources_auto` (`<stem>.toc.md` first, targeted line range; `assets/` PNGs only if essential) -> custom task tagged `[unverified]`.
- >=2 trap tasks (ODZ, sign, boundary, common method confusion). Respect `format_constraints`.

### 3. Run Slice (1 Task / Turn, 3–8 lines)
1. Issue task; require answer + **1–2 phrases of reasoning** (why this method/step) AND confidence `C=1` (guess, <67%), `C=2` (unsure, 67–80%), or `C=3` (confident, >80%) — plain `L/M/H` (confidence is required on every diagnostic task). Missing `C` or reasoning -> ask before grading.
2. **Verify BEFORE verdict:** `scripts/math_check.py` (when `domain` in `["stem_math", "higher_math"]` w/ numeric/symbolic work) or run code/tests (`programming`) or `domains/<domain>.md`. CBM score: `C=1` `+1/0`, `C=2` `+2/-2`, `C=3` `+3/-6`.
3. Reply "correct / wrong" concisely; defer detailed teaching to `learn` (except `C=3` misconception: immediate counterexample).

### 4. Interpret & Log
| Outcome | Log tag | Next move |
|---|---|---|
| Correct, `C=3`, sound logic | `known` | probe higher dependent node |
| Correct, `C=2`, sound logic | `shaky` | probe higher dependent node |
| Correct, `C=1` OR flawed logic | `guess` | **DO NOT count**; give quick variation or probe prereq (no error record) |
| Wrong, `C=1`/`C=2` | `gap` | probe soft prereq |
| Wrong, `C=3` | `misconception` | **top priority:** immediate counterexample (wrong model -> counterexample -> rule, no full solution) + probe prereq |

Log every `gap`/`misconception` before next reply (no FSRS cards in diagnose):
`scripts/tracker.py record-step <node_id> --cbm <1|2|3> --error-type <slip|lapse|rule|knowledge> --what "..." --cause "..." --fix "..." [--misconception "<concise wrong model, <=140 chars>"]`
(`--cbm 3` auto-sets `hypercorrection_due = +7d`; include `--misconception` for `C=3` wrong or clear false mental model.)

### 5. Stop & Update State
Stop at 8 tasks or when every probed branch hits a boundary.
For each tested node call `tracker.py record-step <node_id> --level <...> --status <...> --last-studied <today> [--next-review <tomorrow>]` (do NOT pass `--correct`, `--gate-true`, `--gate-false`):
- `known`: `level=advanced` if 2 tasks at `C=3` (2nd w/ trap/rephrased), else `intermediate`; `status=provisional`, `next_review=tomorrow`.
- `shaky`: `level=intermediate`; `status=available` if prereqs closed else `locked`.
- `guess`/`gap`/`misconception`: `level=novice`; `status=available` if prereqs closed else `locked`.
- **KST inference:** untested/unfailed direct prereqs of `known` -> `provisional`, `intermediate`, `next_review=tomorrow` (tag `inferred` in log).
- Recalc outer fringe after updates.

### 6. Log & Summary
Save `state/goals/<goal_id>/sessions/YYYY-MM-DD_diagnose.md` (suffix `_2`/`_3` if exists): table (`# | node | task | ok | C | CBM | logic | tag`), total CBM score, `inferred` nodes, misconceptions + 7d recheck dates, newly unlocked nodes.
Give short plain summary: known/inferred, misconceptions + due date, gaps, starting node, next step (`learn` or next `diagnose`). Remind user to start a new chat (or run `/clear` if supported).
