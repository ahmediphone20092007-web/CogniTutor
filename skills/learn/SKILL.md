---
name: learn
description: Teach one node using Predict->Explain->Check, soft prerequisites, tool-first mode, 4-step hint ladder, reasoning+confidence tracking, Anti-stupor, Red Flag stop, Feynman check + mental_model/misconceptions persistence, and 6-flag Mastery Gate.
---

# learn — teach one node

## Inputs (fixed cache order; no raw JSON / SPEC / pedagogy_rules reads)
1. `docs/pedagogy_lite.md` -> this skill -> 1 `domains/<domain>.md` (fallback `universal.md`).
2. `scripts/tracker.py brief` (`;` on Win PS 5.1, never `&&`; OS venv Python) + `outer-fringe` / `due` -> `scripts/tracker.py context <node_id>`.
3. Node materials from `context` (`sources_user` first, then `sources_auto`). Locators in `goals/<goal_id>/gap_report.md`.

## Outputs
- State via ONE `scripts/tracker.py record-step` call per turn + `add-card` post-fix.
- Log: `state/goals/<goal_id>/sessions/YYYY-MM-DD_<node_id>.md`.

Status/prereq/outer-fringe/date defs: `skills/diagnose/SKILL.md`.

## Protocol

### 0. Preconditions & Anti-Stupor
1. Load `docs/pedagogy_lite.md`, run `tracker.py brief`. `Active goal: none` -> `goal-init`. Validation error -> stop & report.
2. Load 1 `domains/<domain>.md` matching `brief` (fallback `universal.md`).
3. **Anti-stupor:** if learner fell behind, feels overwhelmed, or returns after a gap — **FORBIDDEN** to dump backlog. Pick **1** priority manageable node (`high_weight` / fewest open prereqs / urgent review) and issue 1 starter micro-task with a ready tool.

### 1. Select Node (Soft Prerequisites & Red Flag)
1. If `brief` shows `due.nodes > 0`, run `tracker.py due`; handle `provisional` nodes w/ `next_review <= today` first (step 7).
2. Else pick from `outer-fringe`: `needs_review` -> `in_progress` -> `available`; tie-break `tier` asc, `high_weight`/`exam_weight`.
3. Run `tracker.py context <node_id>`. Read `mental_model`, `misconceptions`, `red_flag`/`red_flag_reasons`, and **prereq context** (`mental_model` + `misconceptions` of direct prerequisites).
4. **Soft prerequisites:** if learner chooses a `locked` node with unclosed prereqs, list them and offer the base first (or a 5-min mini-check) — **never hard-block** if learner explicitly confirms proceeding (consider `tool-first`).
5. **Red Flag trigger:** if `red_flag=true` (or repeated failures on completed nodes), pause racing forward; explicitly propose shifting strategy (smaller steps, concrete textbook/notes, or repairing a soft prereq).
6. If `last_studied = -`, offer `diagnose`; if declined, start at current `level` (`novice`). If `node.domain != goal.domain`, load `domains/<node.domain>.md`. Set `in_progress` via `record-step`.

### 2. Node Material (Targeted Reads + Image Guard)
1. Read `<stem>.toc.md` first, then ONLY needed line ranges. Open `assets/` PNGs ONLY when essential.
2. No sources -> warn & offer `map-source` / `fetch-source`, or proceed tagging model-memory claims `[unverified]`.
3. **Verify BEFORE verdict:** `scripts/math_check.py` (`stem_math` mandatory, `higher_math` optional; `solve-eq` agent-only); execute code/tests (`programming`).

### 3. Mode by `level` & `tool-first`
- **`tool-first` (applied goals / momentum):** present theorem/method as a black box + 1 applied task for intuition first; defer formal proofs (or skip if goal is purely applied, testing boundaries + bug-finding for `solo_depth`).
- **`novice`:** short model (1–2 paras, <=4 new items) -> **zero-base fading** (do NOT ask blind `Predict` on step 1: `1 full worked example -> completion/gap task -> independent task`, then start `Predict -> Explain -> Check` once anchored). Code: PRIMM + Parsons. Dense texts: 3R + memory maps.
- **`intermediate`:** PS-I (2–3 attempts) -> canonical contrast -> self-explain principle -> contrast pairs -> interleave.
- **`advanced`:** no worked examples; mixed unstructured tasks without topic label.
- **Adaptive pacing:** 2 confident solves in a row -> harder task; 2 fails -> split step smaller or offer 5-min rollback to soft prerequisite. Level shifts: `novice->intermediate` >=80% unsupported; `intermediate->advanced` 3-streak `C=3` interleaved; <70% or wheel-spin -> drop 1.

### 4. Turn Loop (`Predict -> Explain -> Check` & Hint Ladder)
1. **1 micro-step / 1 task per turn (3–8 lines).** Never leak full solution pre-attempt (except `novice` worked examples).
2. **`Predict -> Explain -> Check`:** once a base anchor exists (zero-base starts with worked-example fading), ask learner to *predict* result/next step -> brief explanation -> micro-check.
3. **On "don't understand":** do NOT guess the cause — ask which exact step broke (problem statement, formula, or transition).
4. **4-step hint ladder:** (1) guiding question -> (2) point to exact broken step/formula -> (3) analogous different example -> (4) full solution ONLY on explicit request + similar reinforcement task right after.
5. **Reasoning aloud + selective confidence:** require 1–2 phrases of thought; ask `C=1/2/3` (`L/M/H`) on critical/trap steps and ~every 2–3 tasks (skip trivial steps). Correct + `C=1` or flawed logic -> **DO NOT count** (`--correct false`), give quick variation.
6. **3-part feedback** on errors: broke -> principle -> next action. Plain error type: carelessness (`slip`: return to line, checklist, no card) | recall/base gap (`lapse` -> `cloze`/`concept` card; `knowledge` -> rollback, no card) | wrong model (`rule` or `C=3` wrong -> counterexample + `contrast` card + interleave).
7. **ONE `record-step` call per turn:**
   `scripts/tracker.py record-step <node_id> --correct <true|false> --cbm <1|2|3> [--status ...] [--level ...] [--gate-true <flag>] [--gate-false <flag>] [--next-review YYYY-MM-DD|none] [--claim "<anchor>"] [--misconception "<wrong model>"] [--resolve-misconception "<substr|all>"] [--error-type <slip|lapse|rule|knowledge> --what "..." --cause "..." --fix "..."]`
   - `C=3` + wrong -> auto `hypercorrection_due = +7d` + `--misconception "..."` + immediate counterexample.
   - If a failure in a higher-tier task clearly stems from a gap in a specific base node, pass `--failed-prereq <node_id>` to `tracker.py record-step` / `review-card`.
   - When an active misconception is disproven and solved with `C>=2`, pass `--resolve-misconception "<substr>"` (and resolve `errors.json` record if `hypercorrection_due <= today`).
8. **Wheel-spinning (`attempts_in_window == 10`, no 3-streak):** halt drills; switch representation, probe soft prereq, or propose a hidden prereq in `roadmap.json`.
9. **0-token FSRS cards (`lapse`/`rule` or `C=3` trap ONLY, post-fix):**
   `scripts/tracker.py add-card <node_id> --front "..." --back "..." --type <concept|cloze|contrast>`
   1 atomic fact/trap/criterion; no yes/no; 2–3 line answer (5–10s). Cite card ID in error fix.

### 5. Mastery Gate Flags & Feynman Check (Current Session Evidence Only)
- **`solo_depth` (conceptual vs procedural):** **conceptual nodes** (theorems, laws, abstractions) -> 2-sentence own-words Feynman check + boundaries/counterexample/bug-find; **procedural nodes** (code loops, formulas in Calc, standard algorithms) -> fresh independently solved task / verified working code (not syntax retelling). Save essence via `--mental-model` / `--claim` (<=140 chars). Never accept "I understand".
- Other 5 flags: `serial_3_or_bkt` (>=3-streak `C>=2` or BKT >=0.95; key prereq >=0.98) | `cbm_c3` (series at `C=3`) | `format_ok` (goal `format_constraints`) | `interleaved_transfer` (mixed, unlabelled, rephrased) | `delayed_24h` (step 7 only).

### 6. Close Session
1. **Sleep rule:** first 3-streak -> `--status provisional --next-review <tomorrow>` (no same-night drilling).
2. **`mastered` ONLY when all 6 `gate` flags are `true`** (`tracker.py` enforces this for AI agents).
3. Verify dependents via `tracker.py outer-fringe` if status changed.
4. Save `state/goals/<goal_id>/sessions/YYYY-MM-DD_<node_id>.md` (suffix `_2`/`_3` if exists): goal/domain/node, level in->out, mode (`tool-first`?), sources/`[unverified]`, tasks/correct/%, streak & wheel-spin, errors, `mental_model`/`misconceptions` updates, new cards, gate flags, status in->out & `next_review`, 1–2 lines linking prior topics, next step.
5. Give brief summary (closed, remaining for `mastered`, delayed check date). Remind user to start a new chat (or run `/clear` if supported).

### 7. Delayed Check (`provisional`, `next_review <= today`)
1. 2–3 rephrased tasks w/o hints, mixed with 1–2 related closed nodes, NO topic label, require reasoning + `C=1/2/3`.
2. All correct (`C>=2`, sound logic) -> `--gate-true delayed_24h` (+ `interleaved_transfer`, `cbm_c3`, `format_ok` as earned). If all 6 true -> `--status mastered --next-review none`; else keep `provisional`, `--next-review <tomorrow>`.
3. Any error -> `record-step ... --correct false --status needs_review --gate-false delayed_24h [--misconception ...] --error-type ... --what ... --cause ... --fix ...`. Close per step 6.
