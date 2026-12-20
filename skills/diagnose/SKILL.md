---
name: diagnose
description: Baseline diagnostic via 5–8 bottom-up DAG tasks with CBM 1–3 confidence using tracker.py (brief/outer-fringe/context/record-step); detects misconceptions, KST frontier, and node levels.
---

# diagnose — find knowledge frontier

## Inputs (fixed cache order; no raw JSON / SPEC / pedagogy_rules reads)
1. `docs/pedagogy_lite.md` -> this skill -> 1 `domains/<domain>.md` (fallback `universal.md`).
2. `scripts/tracker.py brief` (independent commands: `;` on Win PS 5.1 — never `&&` in PS 5.1; check shell before `&&`; Python: `.venv\Scripts\python.exe` on Win / `.venv/bin/python` on macOS/Linux) + `outer-fringe` -> `scripts/tracker.py context <node_id>`.

## Outputs
- Node `level`/`status`/`last_studied`/`next_review` + errors via `scripts/tracker.py record-step` (no BKT/gate updates in diagnose).
- Log: `state/goals/<goal_id>/sessions/YYYY-MM-DD_diagnose.md`.

## Shared Definitions (`diagnose`, `learn`, `review`, `fetch-source`, `mock-audit`)
- **Statuses:** `locked` -> `available` -> `in_progress` -> `provisional` -> `mastered`; `needs_review` = failed delayed check/review.
- **Closed prereq:** `provisional` or `mastered`.
- **Outer-fringe recalc:** `locked` -> `available` if all prereqs closed; `available` -> `locked` if any unclosed; never touch `in_progress`/`provisional`/`mastered`/`needs_review`.
- **Dates:** `YYYY-MM-DD`; tomorrow = today + 1d.

## Protocol

### 0. Preconditions
1. Load `docs/pedagogy_lite.md`, run `tracker.py brief`. `Active goal: none` -> `goal-init`. Validation error -> stop, report, write nothing.
2. Load 1 `domains/<domain>.md` from `brief` (fallback `universal.md`).

### 1. Slice Plan
1. Candidates: `locked`/`available` nodes w/ `last_studied = null` (start w/ `outer-fringe`; inspect further candidates w/ compact script without dumping full JSON).
2. Order: `tier` asc -> dependents count desc -> `exam_weight` (`high`->`medium`->`low`).
3. Slice size: 5–8 tasks (offer follow-up slice if more remain).

### 2. Task Selection (Targeted Reads + Image Guard)
- Call `tracker.py context <node_id>` (`format_constraints`, `target_bloom`, `benchmark_refs`, source paths).
- 1 task = 1 node at `target_bloom`, no hints/method name.
- Source priority: `benchmark_refs` -> `sources_user`/`sources_auto` (read `<stem>.toc.md` first, then needed line range; open `assets/` PNGs only if essential) -> custom task tagged `[unverified]`.
- >=2 trap tasks (ODZ, sign, boundary, common method confusion). Respect `format_constraints`.

### 3. Run Slice (1 Task / Turn, 3–8 lines)
1. Issue task; require answer (+ steps if goal requires) AND `C=1` (<67%), `C=2` (67–80%), or `C=3` (>80%). No `C` -> ask for `C` before grading.
2. Verify via `scripts/math_check.py` (when `domain` in `["stem_math", "higher_math"]` w/ computation/symbolic work) or `domains/<domain>.md`. CBM score: `C=1` `+1/0`, `C=2` `+2/-2`, `C=3` `+3/-6`.
3. Reply "correct / wrong" only; defer detailed breakdown to `learn` (except `C=3` misconception).

### 4. Interpret & Log
| Outcome | Log tag | Next move |
|---|---|---|
| Correct, C=3 | `known` | probe higher dependent node |
| Correct, C=2 | `shaky` | probe higher dependent node |
| Correct, C=1 | `guess` | NOT mastery; probe prereq (no error record) |
| Wrong, C=1/2 | `gap` | probe prereq |
| Wrong, C=3 | `misconception` | immediate refutation (3–5 sent.: wrong model -> counterexample -> rule, no full solution) + probe prereq |

Log every `gap`/`misconception` before next reply (no FSRS cards in diagnose):
`scripts/tracker.py record-step <node_id> --cbm <1|2|3> --error-type <slip|lapse|rule|knowledge> --what "..." --cause "..." --fix "..."`
(`--cbm 3` auto-sets `hypercorrection_due = +7d`.)

### 5. Stop & Update State
Stop at 8 tasks or when every probed branch hits a boundary (failed/guessed node whose prereqs passed).
For each tested node call `tracker.py record-step <node_id> --level <...> --status <...> --last-studied <today> [--next-review <tomorrow>]` (do NOT pass `--correct`, `--gate-true`, `--gate-false`):
- `known`: `level=advanced` if confirmed by 2 tasks at C=3 (2nd w/ trap/rephrased), else `intermediate`; `status=provisional`, `next_review=tomorrow`.
- `shaky`: `level=intermediate`; `status=available` if prereqs closed else `locked`.
- `guess`/`gap`/`misconception`: `level=novice`; `status=available` if prereqs closed else `locked`.
- **KST inference:** untested/unfailed direct prereqs of `known` -> `provisional`, `intermediate`, `next_review=tomorrow` (tag `inferred` in log).
- Recalc outer fringe after updates.

### 6. Log & Summary
Save `state/goals/<goal_id>/sessions/YYYY-MM-DD_diagnose.md` (suffix `_2`/`_3` if exists): table (`# | node | task | ok | C | CBM | tag`), total CBM score, `inferred` nodes, misconceptions + 7d recheck dates, newly unlocked nodes.
Give short plain summary: known/inferred, misconceptions + due date, gaps, starting `available` node, next step (`learn` or next `diagnose`). Remind user to run `/clear` before `learn`.
