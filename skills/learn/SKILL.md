---
name: learn
description: Teach one outer-fringe node via tracker.py (brief/context/record-step/add-card), adaptive level mode, 1 step/turn, wheel-spinning stop, error taxonomy, FSRS cards, sleep rule, and 6-flag Mastery Gate.
---

# learn — teach one node

## Inputs (fixed cache order; no raw JSON / SPEC / pedagogy_rules reads)
1. `docs/pedagogy_lite.md` -> this skill -> 1 `domains/<domain>.md` (fallback `universal.md`).
2. `scripts/tracker.py brief` (independent commands: `;` on Win PS 5.1 — never `&&` in PS 5.1; check shell before `&&`; Python: `.venv\Scripts\python.exe` on Win / `.venv/bin/python` on macOS/Linux) + `outer-fringe` / `due` as needed -> `scripts/tracker.py context <node_id>`.
3. Node materials from `context` (`sources_user` first, then `sources_auto`). Locators in `goals/<goal_id>/gap_report.md`.

## Outputs
- State via `scripts/tracker.py`: `record-step`, `add-card` (+ `outer-fringe` check on status changes).
- Log: `state/goals/<goal_id>/sessions/YYYY-MM-DD_<node_id>.md`.

Status/prereq/outer-fringe/date defs: `skills/diagnose/SKILL.md`.

## Protocol

### 0. Preconditions
1. Load `docs/pedagogy_lite.md`, run `tracker.py brief`. `Active goal: none` -> `goal-init`. Validation error -> stop & report.
2. Load 1 `domains/<domain>.md` matching `brief` domain (fallback `universal.md`).

### 1. Select Node
1. If `brief` shows `due.nodes > 0`, run `tracker.py due`; handle `provisional` nodes w/ `next_review <= today` first (step 7).
2. Else pick from `outer-fringe`: `needs_review` -> `in_progress` -> `available`; tie-break `tier` asc, `exam_weight` (`high`->`medium`->`low`).
3. Run `tracker.py context <node_id>`. If user requests `locked` node -> list unclosed prereqs, offer first; do not teach w/o explicit re-confirm.
4. `last_studied = -` -> offer `diagnose`; if declined, use current `level` (default `novice`).
5. If node `domain` != goal `domain`, load `domains/<node.domain>.md`. Set `in_progress`: `tracker.py record-step <node_id> --status in_progress`.

### 2. Node Material (Targeted PDF Reads + Image Guard)
1. For `sources_user` / `sources_auto` `.md` files: read `<stem>.toc.md` first (or locate `<!-- Page N -->` / headings via `gap_report.md`), then read ONLY the needed line range. Open `assets/` PNGs ONLY when directly required.
2. Both lists empty -> warn & offer: (a) `map-source` / `fetch-source`, or (b) proceed tagging every model-memory claim `[unverified]` (trust level 4) and noting in log.
3. Verification: `scripts/math_check.py` (`eval`/`equiv`/`check-eq`/`solve-eq`) ONLY when effective `domain` in `["stem_math", "higher_math"]` w/ numeric/symbolic work (mandatory `stem_math`, optional `higher_math`; `solve-eq` is `agent-verification-only`). Other domains: follow `domains/<domain>.md` (code tests for `programming`).

### 3. Mode by `level` (Expertise Reversal)
- **novice:** 4C/ID mental model (1–2 short paras, <=4 new items; details JIT) -> 2–4 worked examples w/ subgoal labels (1/turn + "why this step?") -> fading (drop scaffold at >=70–80%; <70% restore/check prereq) -> independent. Respect domain specifics (PRIMM/Parsons, 3R, etc.).
- **intermediate:** PS-I (2–3 attempts, 10–15 min, no hints) -> canonical contrast -> self-explain principle -> contrast pairs -> interleave w/ related same-subject tasks.
- **advanced:** no worked examples; mixed unstructured tasks w/o topic label; terse error-only feedback.
- **Level shifts:** `novice->intermediate` >=80% unsupported; `intermediate->advanced` 3-streak C=3 interleaved; <70% or wheel-spin -> drop 1.

### 4. Guards & Turn Loop
1. **1 step / 1 task per turn (3–8 lines).** No full solution pre-attempt (except `novice` worked examples). Ask raw-thinking before answer on hard tasks; Predict -> Teach -> Check.
2. Require `C=1/2/3` on every check task. `C=1` + correct = guess (do NOT count toward streak; pass `--correct false`). Verify numeric/symbolic answers via `math_check.py` where required.
3. **3-part feedback** on errors: (1) where strategy broke -> (2) fixing principle -> (3) next action (immediate for STEM/code/novice; delayed OK for texts). On MCQs, briefly refute chosen + top distractor.
4. **Update everything in ONE call:**
   `scripts/tracker.py record-step <node_id> --correct <true|false> --cbm <1|2|3> [--status ...] [--level ...] [--gate-true <flag>] [--gate-false <flag>] [--next-review YYYY-MM-DD|none] [--error-type <slip|lapse|rule|knowledge> --what "..." --cause "..." --fix "..."]`
   - `C=3` + error -> auto `hypercorrection_due = +7d` + immediate refutation.
   - `slip` (exec typo; checklist, no card) | `lapse` (forgot step/ODZ/formula; `cloze`/`concept`) | `rule` (wrong method; `contrast` "A vs B" + interleave) | `knowledge` (concept/prereq gap; rollback + refutation, no card).
5. **Wheel-spinning (`attempts_in_window == 10`, no 3-streak):** `tracker.py` sets `wheel_spinning=true`. Immediately halt drills and either (a) switch representation/contrast, (b) probe lower prereq, or (c) propose a **hidden prereq** in `roadmap.json` (on consent: add node, recalc `tier`, add to `mastery.json`, recalc outer fringe). Log trigger. Reset window after strategy change (manual `attempts_in_window = 0` only if continuing same node).
6. **FSRS cards (`lapse`/`rule` only, AFTER fix + explanation):**
   `scripts/tracker.py add-card <node_id> --front "..." --back "..." --type <concept|cloze|contrast>`
   1 atomic fact/causal link; `cloze` only for formulas/facts/syntax; cite card ID in error fix.
7. Open errors w/ `hypercorrection_due <= today` (from `context`) -> test misconception; correct w/ `C>=2` -> mark `resolved: true` via targeted JSON edit.

### 5. Mastery Gate Flags (Evidence From Current Session Only)
`serial_3_or_bkt` (>=3-streak w/ `C>=2` or BKT >=0.95; key prereq >=0.98 — >=3 dependents or on path to `exam_weight: high`) | `solo_depth` (why + boundary/counterexample + bug-find; code: trace + modify) | `cbm_c3` (series at C=3) | `format_ok` (all goal `format_constraints`) | `interleaved_transfer` (mixed, no topic label, rephrased) | `delayed_24h` (step 7 only).
Reset a flag to `false` only on subsequent failure of that criterion.

### 6. Close Session
1. **Sleep rule:** first 3-streak -> `--status provisional --next-review <tomorrow>` (do not drill same night).
2. **`mastered` ONLY when all 6 `gate` flags are `true`** (`tracker.py` enforces this).
3. Persist final changes via `tracker.py record-step`; recalc outer fringe for dependents if status changed, verify w/ `tracker.py outer-fringe`.
4. Write `state/goals/<goal_id>/sessions/YYYY-MM-DD_<node_id>.md` (suffix `_2`/`_3` if exists): goal/domain/node, level in->out, sources/locators/`[unverified]`, tasks/correct/%, end streak & wheel-spin, errors, new cards, gate flags, status in->out & `next_review`, **1–2 lines linking prior topics**, next step.
5. Tell learner briefly: what closed, what remains for `mastered`, when delayed check is. Do NOT ask "understood?". Remind user to start a fresh chat (`/clear`).

### 7. Delayed Check (`provisional`, `next_review <= today`)
1. 2–3 node tasks w/o hints, rephrased, interleaved w/ 1–2 related closed nodes, no topic label, require `C=1/2/3`.
2. All correct (`C>=2`) -> `--gate-true delayed_24h` (+ `interleaved_transfer`, `cbm_c3`, `format_ok` as earned). If all 6 flags true -> `--status mastered --next-review none`; else keep `provisional`, `--next-review <tomorrow>`.
3. Any error -> `tracker.py record-step <node_id> --correct false --cbm <1|2|3> --status needs_review --gate-false delayed_24h --error-type ... --what "..." --cause "..." --fix "..."`; recalc outer fringe (dependents revert to `locked`). Close per step 6.
