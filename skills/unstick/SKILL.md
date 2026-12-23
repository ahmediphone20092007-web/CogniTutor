---
name: unstick
description: Unblock a learner on a specific external problem (homework, textbook, mock test) using the 4-step hint ladder without leaking the answer, diagnose the weak node, and link gaps/misconceptions back to roadmap.json via tracker.py.
---

# unstick — guided help on an external problem

## Inputs (fixed cache order; no raw JSON / SPEC / pedagogy_rules reads)
1. `docs/pedagogy_lite.md` -> this skill -> 1 `domains/<domain>.md` (fallback `universal.md`).
2. `scripts/tracker.py brief` (`;` on Win PS 5.1, never `&&`; OS venv Python) -> `outer-fringe` / `context <node_id>` once the weak node is identified.
3. User's external problem statement + their attempt or stuck point.

## Outputs
- State via `scripts/tracker.py`: `record-step` (on matched node) + optional 1 `add-card` post-fix.
- Optional proposal (requires user confirmation) to add a hidden prerequisite to `goals/<goal_id>/roadmap.json`.
- Log: `state/goals/<goal_id>/sessions/YYYY-MM-DD_unstick.md`.

Status/prereq/date defs: `skills/diagnose/SKILL.md`.

## Protocol

### 0. Preconditions
1. Load `docs/pedagogy_lite.md`, run `tracker.py brief` (works even if `Active goal: none`, skipping state writes unless a goal exists).
2. Load matching `domains/<domain>.md` (fallback `universal.md`).

### 1. Clarify the Exact Stuck Point (Clarification Gate)
- **FORBIDDEN** to solve the problem immediately or guess what confused the learner.
- If the learner didn't show an attempt or exact sticking point, ask 1–2 crisp questions:
  - What have you tried so far?
  - Where exactly did logic break: **A)** understanding the problem statement, **B)** picking the formula/method, or **C)** executing a step/transition?

### 2. Verify Internally BEFORE Guiding
- When applicable (`stem_math` mandatory / `higher_math` optional), solve/check privately via `scripts/math_check.py` (`solve-eq` is `agent-verification-only` — **never reveal output**).
- For `programming`, reproduce/verify mentally-rejected code via actual execution and tests before diagnosing.

### 3. Walk the 4-Step Hint Ladder (1 Hint / Turn, 3–8 lines)
Never jump ahead — advance one rung ONLY if the learner still cannot move forward:
1. **Guiding question:** ask which law, invariant, definition, or edge case applies here.
2. **Pinpoint the spot:** point to the exact broken line, assumption, or formula without rewriting the solution.
3. **Analogous example:** walk through a *similar, different* mini-example with subgoal labels, then return the learner to their original problem.
4. **Full solution (last resort):** ONLY upon explicit user request — then immediately give 1 similar reinforcement task to confirm transfer.

Require brief reasoning + confidence `C=1/2/3` (`L/M/H`) on the learner's recovery attempt. Give 3-part feedback (broke -> principle -> next action).

### 4. Map the Gap to `roadmap.json` & Persist
If an active goal exists:
1. Identify the weak/relevant node using `tracker.py brief` + `outer-fringe` (check `context <node_id>` to inspect `mental_model`, `misconceptions`, and direct prereqs).
2. If matched -> record in ONE call:
   `scripts/tracker.py record-step <node_id> --correct <true|false> --cbm <1|2|3> [--claim "<key insight>"] [--misconception "<wrong model>"] [--resolve-misconception "<substr>"] --error-type <slip|lapse|rule|knowledge> --what "..." --cause "..." --fix "..."`
   (Skip `--correct` if the learner hasn't completed an independent follow-up yet; omit `--error-type` if only logging a `--claim`. If the block clearly stems from a specific base node gap, add `--failed-prereq <node_id>`.)
3. Post-fix only, if the gap is `lapse`/`rule` (or a `C=3` trap), optionally create 1 atomic 0-token FSRS card (`concept`/`cloze`/`contrast`, 2–3 line answer, no yes/no). No card for `slip`.
4. If the missing skill does **not** exist in `roadmap.json` -> propose adding a hidden soft prerequisite node (ask confirmation before editing `roadmap.json` and `mastery.json`).

### 5. Close Session
1. Save `state/goals/<goal_id>/sessions/YYYY-MM-DD_unstick.md` (if active goal exists; suffix `_2`/`_3` if needed): problem summary, rung reached (1–4), root error type, matched node (or proposed hidden prereq), `mental_model`/`misconceptions` updates, new card ID, next step.
2. Give a concise 3–5 line summary (what broke, reusable rule, linked topic / next action). Remind user to start a new chat (or run `/clear` if supported).
