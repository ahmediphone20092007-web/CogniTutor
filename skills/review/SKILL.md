---
name: review
description: Spaced review prioritizing zero-token offline flashcards_cli.py for routine FSRS cards; agent handles hypercorrection errors, due/provisional nodes, and failed/flagged (1/f) cards with interleaving and tracker.py.
---

# review — spaced review & interleaving

## Zero-Token First
- For routine FSRS cards, tell user to run offline trainer (**0 tokens**):
  - Win: `.venv\Scripts\python.exe scripts/flashcards_cli.py [--goal <id> | --all-goals] [--limit N]`
  - POSIX: `.venv/bin/python scripts/flashcards_cli.py [--goal <id> | --all-goals] [--limit N]`
- Use the agent session ONLY for: (a) hypercorrection errors, (b) due/`provisional` nodes, or (c) card IDs rated `1` or flagged `f` pasted from `flashcards_cli.py`.

## Inputs (fixed cache order; no raw JSON / SPEC / pedagogy_rules reads)
1. `docs/pedagogy_lite.md` -> this skill -> 1 `domains/<domain>.md` (fallback `universal.md`).
2. `scripts/tracker.py brief` (independent commands: `;` on Win PS 5.1 — never `&&` in PS 5.1; check shell before `&&`; Python: `.venv\Scripts\python.exe` on Win / `.venv/bin/python` on macOS/Linux) + `due` -> `scripts/tracker.py context <node_id>` per active node.
3. Sources from `context`: `<stem>.toc.md` first, targeted line range only; open `assets/` PNGs only if essential.

## Outputs
- State via `scripts/tracker.py`: `review-card`, `record-step`, `add-card` (+ `resolved: true` targeted JSON edit for cleared hypercorrection errors).
- Log: `state/goals/<goal_id>/sessions/YYYY-MM-DD_review.md`.

Status/prereq/outer-fringe/date defs: `skills/diagnose/SKILL.md`.

## Protocol

### 0. Preconditions
1. Load `docs/pedagogy_lite.md`; run `tracker.py brief` + `tracker.py due` (or `--goal` / `--all-goals` / `--json`).
2. `Active goal: none` -> `goal-init`. Validation error -> stop, report, write nothing.
3. Load 1 `domains/<domain>.md` matching `brief`. Note `retention` from `brief` (<=0.95).
4. If queue empty (0 errors, 0 nodes, 0 cards) -> report nothing due; suggest `learn`/`diagnose`. Do not over-review.
5. If only FSRS cards are due (0 errors, 0 nodes) and user did not paste `1`/`f` IDs -> recommend `scripts/flashcards_cli.py` first.

### 1. Build Interleaved Round (10–15 items)
1. Priority: (1) hypercorrection errors (`resolved: false`, `hypercorrection_due <= today`), (2) due/`provisional` nodes (`>24h` or `next_review <= today`), (3) FSRS cards (`1`/`f` or agent-requested).
2. Mix **related** items within same goal; never two identical methods or same node back-to-back if >=2 options remain (for single-node cards, alternate `concept`/`cloze`/`contrast`).
3. **Never reveal topic, method, or task type pre-attempt.**

### 2. Turn Loop (1 Item / Turn + CBM, 3–8 lines)
1. Issue 1 prompt; require answer (+ steps per `format_constraints` from `context`) AND `C=1/2/3`. No `C` -> ask for `C` before grading.
2. Verify via `scripts/math_check.py` (only `stem_math` mandatory / `higher_math` optional w/ numeric/symbolic work) or `domains/<domain>.md` (code tests for `programming`).
3. 3-part feedback on error: broke -> principle -> next action. `C=3` + error -> immediate refutation. Immediate for STEM/code/languages; delayed OK after short block for dense texts.

### 3. Persist Immediately After Each Answer
- **FSRS card:** `scripts/tracker.py review-card <card_id> --rating <1|2|3|4>`
  (wrong -> `1` Again; correct C=1 -> `2` Hard; correct C=2 or effortful C=3 -> `3` Good; easy C=3 -> `4` Easy). Never compute FSRS fields manually.
- **Node (`provisional`/`next_review`) — ONE call:**
  `scripts/tracker.py record-step <node_id> --correct <true|false> --cbm <1|2|3> [--status ...] [--gate-true ...] [--gate-false ...] [--next-review YYYY-MM-DD|none] [--error-type ... --what "..." --cause "..." --fix "..."]`
  - Correct w/ `C>=2` -> `--correct true`; wrong or `C=1` guess -> `--correct false`.
  - `provisional` pass (`C>=2`) -> `--gate-true delayed_24h` (+ `interleaved_transfer`, `cbm_c3`, `format_ok`, `serial_3_or_bkt` as earned). `mastered` ONLY when all 6 flags true; else keep `provisional`, `--next-review <tomorrow>`.
  - `mastered` pass -> push `--next-review` forward (+7/+14/+30d). Any fail -> `--status needs_review --gate-false delayed_24h`.
  - `wheel_spinning=true` -> halt drills, move to `needs_review`, fix in `learn`.
  - Recalc outer fringe on status change; check `tracker.py outer-fringe`.
- **Hypercorrection error:** correct w/ `C>=2` -> mark `resolved: true` (targeted edit in `errors.json`) + `record-step <node_id> --correct true --cbm <2|3>`. Error/`C=1` -> keep unresolved, refutation, move `hypercorrection_due` +7d, `record-step ... --correct false` (+ `--status needs_review` if `mastered`/`provisional`).
- **New FSRS cards (`lapse`/`rule` only, AFTER fix + explanation):** `scripts/tracker.py add-card <node_id> --front "..." --back "..." --type <concept|cloze|contrast>`. No card for `slip`.

### 4. Close Session
1. Re-run `tracker.py due` to confirm handled items cleared.
2. Save `state/goals/<goal_id>/sessions/YYYY-MM-DD_review.md` (suffix `_2`/`_3` if exists): counts (E/U/K, ok/guess/wrong), updated cards/nodes, closed hypercorrections, new errors/cards, wheel-spin events, remaining due, next step.
3. Short plain summary (moved intervals, `mastered`/`needs_review`, open misconceptions, next review). Do NOT ask "understood?". Remind user to run `/clear`.
