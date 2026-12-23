---
name: drill
description: Unlabelled interleaved practice across 2–4 active or completed nodes. Never names the topic/method pre-attempt; tracks reasoning + confidence, adapts difficulty, verifies before verdict, and creates contrast FSRS cards on method confusion.
---

# drill — unlabelled interleaved practice

## Inputs (fixed cache order; no raw JSON / SPEC / pedagogy_rules reads)
1. `docs/pedagogy_lite.md` -> this skill -> 1 `domains/<domain>.md` (fallback `universal.md`).
2. `scripts/tracker.py brief` (`;` on Win PS 5.1, never `&&`; OS venv Python) -> `scripts/tracker.py context <node_id>` for 2–4 selected nodes.
3. Node materials from `context` (`<stem>.toc.md` first, targeted lines only; `assets/` PNGs only if essential).

## Outputs
- State via `scripts/tracker.py`: `record-step` (1 call/task), `add-card` (`contrast` cards post-fix for method confusion).
- Log: `state/goals/<goal_id>/sessions/YYYY-MM-DD_drill.md`.

Status/prereq/date defs: `skills/diagnose/SKILL.md`.

## Protocol

### 0. Preconditions
1. Load `docs/pedagogy_lite.md`, run `tracker.py brief`. `Active goal: none` -> `goal-init`; error -> stop & report.
2. Load 1 `domains/<domain>.md` matching `brief`.

### 1. Select Pool (2–4 Related Nodes)
1. Choose **2–4 related nodes** from `in_progress`, `provisional`, `mastered`, or `needs_review` (same goal/subject so methods actually compete for selection). Prioritize `red_flag`, `high_weight`, and nodes with open `rule` errors or `misconceptions`.
2. If fewer than 2 studied nodes exist, inform user and switch to `learn` (or `diagnose`).
3. Call `tracker.py context <node_id>` for each pool node silently (check `format_constraints`, `mental_model`, `misconceptions`, `red_flag`). Do **NOT** print the pool list to the learner.

### 2. Hard Interleaving Rule (No Labels!)
- **FORBIDDEN** before the learner submits an attempt: never reveal the node title, `node_id`, topic name, chapter, or method/formula name.
- Alternate nodes so the same node/method never repeats back-to-back.
- Target round length: 4–8 tasks (stop early if wheel-spinning or Red Flag triggers).

### 3. Turn Loop (1 Mixed Task / Turn, 3–8 lines)
1. Issue 1 task from the hidden pool (respect `format_constraints`; source priority: `benchmarks/` -> `sources_user`/`sources_auto` -> verified `[unverified]` analog).
2. Require: (a) **which method/tool they pick and why (1–2 phrases)**, (b) solution/answer, and (c) confidence **`C=1/2/3`** (`L/M/H`) selectively on trap/critical tasks and ~every 2–3 tasks (not every trivial step). Missing required reasoning or `C` -> ask before grading.
3. **Verify BEFORE verdict:** `scripts/math_check.py` (`stem_math` mandatory, `higher_math` optional; `solve-eq` agent-only) or execute code/tests (`programming`) or `domains/<domain>.md`.
4. Grade & give 3-part feedback (broke -> principle -> next action):
   - Correct + `C=3` + sound method reasoning -> counts.
   - Correct + `C=1` or flawed reasoning -> **DO NOT count** (`--correct false`), issue a quick variation.
   - Wrong + `C=3` -> **priority misconception**: immediate counterexample, log `--misconception "..."`.
   - Wrong + `C=1`/`C=2` -> 4-step hint ladder if retrying, or classify gap.
5. **Adaptive pacing:** 2 confident solves in a row -> increase difficulty / add distractor condition; 2 fails -> step down difficulty or offer switching to `learn` for the weak node.

### 4. Persist Immediately (ONE `record-step` Call)
`scripts/tracker.py record-step <node_id> --correct <true|false> --cbm <1|2|3> [--gate-true interleaved_transfer] [--gate-false interleaved_transfer] [--status needs_review] [--misconception "..."] [--resolve-misconception "<substr>"] [--error-type <slip|lapse|rule|knowledge> --what "..." --cause "..." --fix "..."]`
- **Method confusion (`rule` or `C=3` wrong choosing X instead of Y):** post-fix, add 1 concise 0-token FSRS `contrast` card:
  - Front: *"By what cue do you choose method X instead of method Y?"* (no yes/no).
  - Back: 2–3 line distinguishing rule/boundary.
  - Command: `scripts/tracker.py add-card <node_id> --front "..." --back "..." --type contrast`.
- **Red Flag trigger:** if a completed node fails repeatedly or hits `red_flag=true`, stop drilling it and recommend strategy change (`learn` / repair soft prereq).

### 5. Close Session
1. Save `state/goals/<goal_id>/sessions/YYYY-MM-DD_drill.md` (suffix `_2`/`_3` if exists): pool nodes (now OK to reveal), table (`# | node | C | method ok | answer ok | error_type`), new contrast cards, misconceptions added/resolved, adaptive shifts, next step.
2. Give a short candid summary (which methods are reliably recognized vs confused, open traps, next action). Remind user to start a new chat (or run `/clear` if supported).
