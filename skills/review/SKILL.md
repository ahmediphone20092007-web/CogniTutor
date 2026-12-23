---
name: review
description: Spaced review prioritizing 0-token desktop Cards tab / flashcards_cli.py; agent handles flagged (F/1) cards, hypercorrection errors, due nodes, reasoning memory updates, and Red Flag strategy shifts.
---

# review — spaced review, `F` cards & Red Flag check

## Zero-Token First
- For routine FSRS cards, point user to **0-token review**:
  - Desktop dashboard **Cards** tab (`scripts/dashboard.py`, press `F` to flag for AI), OR
  - Terminal: `.venv\Scripts\python.exe scripts/flashcards_cli.py [--goal <id> | --all-goals] [--limit N]` (POSIX: `.venv/bin/python`).
- Use the agent ONLY for: (a) hypercorrection errors, (b) due/`provisional`/`needs_review` nodes, (c) cards rated `1` or flagged `F`/`f`, or (d) Red Flag strategy reset.

## Inputs (fixed cache order; no raw JSON / SPEC / pedagogy_rules reads)
1. `docs/pedagogy_lite.md` -> this skill -> 1 `domains/<domain>.md` (fallback `universal.md`).
2. `scripts/tracker.py brief` (`;` on Win PS 5.1, never `&&`; OS venv Python) + `due` -> `scripts/tracker.py context <node_id>`.
3. Sources from `context`: `<stem>.toc.md` first, targeted lines only; `assets/` PNGs only if essential.

## Outputs
- State via `scripts/tracker.py`: `review-card`, `record-step` (incl. `--mental-model`/`--misconception`/`--resolve-misconception`), `add-card` (+ `resolved: true` targeted edit in `errors.json`).
- Log: `state/goals/<goal_id>/sessions/YYYY-MM-DD_review.md`.

Status/prereq/outer-fringe/date defs: `skills/diagnose/SKILL.md`.

## Protocol

### 0. Preconditions & Red Flag Trigger
1. Load `docs/pedagogy_lite.md`; run `tracker.py brief` + `tracker.py due` (or `--goal`/`--all-goals`/`--json`). `Active goal: none` -> `goal-init`; error -> stop & report.
2. Load 1 `domains/<domain>.md`. Note `retention` (<=0.95).
3. Empty queue (0 errors, 0 nodes, 0 cards) -> report nothing due; suggest `learn` or `drill`.
4. Only unflagged FSRS cards due (no `1`/`F` pasted) -> recommend desktop Cards / `flashcards_cli.py` first.
5. **Red Flag trigger:** inspect `red_flag`/`red_flag_reasons` from `context` (wheel-spinning, `needs_review`, >=2 open errors, >=1 `C=3` error, single card `lapses >= 2`, lapse rate >=0.35 with `reps >= 3`). If systemic failures appear across completed nodes, **stop racing through the DAG** and propose a strategy shift (simplify steps, re-anchor on textbook/notes, repair soft prerequisite, or switch to `unstick`/`learn`).

### 1. Build Interleaved Round (10–15 items)
1. Priority: (1) hypercorrection errors (`resolved: false`, `hypercorrection_due <= today`), (2) `red_flag` / due `provisional` nodes, (3) flagged (`F`/`1`) FSRS cards.
2. Mix related items within same goal; avoid same node back-to-back if >=2 options exist (alternate `concept`/`cloze`/`contrast` for single node).
3. **Never reveal topic, node, or method pre-attempt.**

### 2. Turn Loop (1 Item / Turn, 3–8 lines)
1. Issue prompt; require answer + **1–2 phrases of reasoning** + confidence `C=1/2/3` (`L/M/H`). Missing `C` -> ask before grading.
2. **Verify BEFORE verdict:** `scripts/math_check.py` (`stem_math` mandatory, `higher_math` optional) or run code/tests (`programming`) or `domains/<domain>.md`.
3. 3-part feedback on error: broke -> principle -> next action. `C=3` + error -> immediate counterexample. Use 4-step hint ladder if learner asks for help on a due node.

### 3. Persist Immediately After Each Answer
- **FSRS card:** `scripts/tracker.py review-card <card_id> --rating <1|2|3|4>` (wrong -> `1`; correct `C=1` -> `2`; correct `C=2`/effortful `C=3` -> `3`; easy `C=3` -> `4`). If a failure clearly stems from a base node gap, add `--failed-prereq <node_id>`; revert mistakes via `tracker.py undo-review`. If card was flagged `F` and is now solid, note its fix and (if requested) unflag in desktop UI.
- **Node — ONE call:**
  `scripts/tracker.py record-step <node_id> --correct <true|false> --cbm <1|2|3> [--status ...] [--gate-true ...] [--gate-false ...] [--next-review YYYY-MM-DD|none] [--claim "..."] [--misconception "..."] [--resolve-misconception "<substr|all>"] [--error-type ... --what "..." --cause "..." --fix "..."]`
  - Correct w/ `C>=2` & sound logic -> `--correct true`; wrong or `C=1` guess -> `--correct false`.
  - `provisional` pass -> `--gate-true delayed_24h` (+ earned flags); `mastered` ONLY when all 6 flags true.
  - `mastered` pass -> push `--next-review` forward (+7/+14/+30d). Fail -> `--status needs_review --gate-false delayed_24h`.
  - When a flagged misconception is cleared (`C>=2`), pass `--resolve-misconception "<substr>"` and optionally save the corrected takeaway via `--claim`.
- **Hypercorrection error:** correct w/ `C>=2` -> mark `resolved: true` (targeted edit in `errors.json`) + `record-step --correct true --cbm <2|3> --resolve-misconception "<substr>"`. Wrong/`C=1` -> keep unresolved, refutation, move `hypercorrection_due` +7d.
- **New 0-token FSRS cards (`lapse`/`rule`/`C=3` trap ONLY, post-fix):** `scripts/tracker.py add-card <node_id> --front "..." --back "..." --type <concept|cloze|contrast>` (no yes/no, 2–3 line answer). No card for `slip`.

### 4. Close Session
1. Re-run `tracker.py due` to confirm handled items cleared.
2. Save `state/goals/<goal_id>/sessions/YYYY-MM-DD_review.md` (suffix `_2`/`_3` if exists): counts, handled `F`/`1` cards, resolved misconceptions, Red Flag alerts, strategy changes, remaining due, next step.
3. Short plain summary + remind user to start a new chat (or run `/clear` if supported).
