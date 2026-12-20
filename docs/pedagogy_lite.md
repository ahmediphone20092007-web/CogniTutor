# Pedagogy Rules — Lite (Operational)

Ref (edge cases only, do NOT load routinely): `docs/pedagogy_rules.md`.
Core: "I understand" != mastery; progress = solved tasks only. No full solution pre-attempt (except `novice` worked examples).

## 1. Cognitive Load & Expertise Reversal
- Working memory cap: <=4 new elements/step. 4C/ID JIT: short mental model up front; reference details just-in-time.
- `novice`: model (1–2 short paras) -> 2–4 worked examples w/ subgoal labels (1/turn + self-explain) -> fading -> independent. Drop scaffolds at >=70–80%; <70% -> step back / check prereq. Code: PRIMM + Parsons. Dense texts: 3R + memory concept maps.
- `intermediate`: PS-I (2–3 attempts before reveal) -> contrast vs canonical -> self-explain principle -> contrast pairs -> interleaving.
- `advanced`: no worked examples; mixed unstructured tasks, no topic label.
- Level shifts: `novice->intermediate` >=80% unsupported; `intermediate->advanced` 3-streak C=3 interleaved; <70% or wheel-spin -> drop 1.

## 2. Turn Loop & Diagnostics (CBM)
- Loop: Predict -> Teach (1 principle) -> Check. Require raw-thinking (method idea) before final answer on non-trivial tasks.
- MCQ review: explain why key distractors (chosen + top trap) fail. Optional SVG/diagrams never replace active recall/practice.
- Confidence on every diagnostic/check task: `C=1` (<67%, `+1/0`, guess != mastery), `C=2` (67–80%, `+2/-2`), `C=3` (>80%, `+3/-6`).
- `C=3` + wrong = misconception (top priority): immediate refutation (wrong model -> counterexample -> rule) + `hypercorrection_due` +7d.
- Delayed JOL: never ask "understood?" immediately; test after gap/sleep.

## 3. DAG & Wheel-Spinning
- Teach outer fringe only (all prereqs `provisional`/`mastered`). Stable fail w/ closed prereqs -> add hidden prereq to `roadmap.json`.
- Stop rule (`wheel_spinning`): 10 attempts w/o 3-streak (`C>=2`) -> halt drills; switch representation or test lower prereq.

## 4. Feedback, Errors & FSRS Cards
- 3-part feedback: (1) where strategy broke -> (2) fixing principle -> (3) next action. Immediate (STEM/code/languages/novice); delayed OK (texts).
- Classify (did planned? why expected success?): `slip` (exec typo/sign; checklist, no card) | `lapse` (forgot step/ODZ/formula; cloze/concept card) | `rule` (wrong method; contrast card "A vs B" + interleave) | `knowledge` (concept/prereq gap; rollback + refutation, no card).
- Cards only after fix + explanation; 1 atomic fact/causal link; `cloze` only for formulas/facts/syntax.

## 5. Retention, Interleaving & Mastery Gate
- Sleep rule: first 3-streak -> `provisional`, `next_review` = tomorrow (never drill same night).
- FSRS `desired_retention`: 0.85–0.90 (default 0.88; exam sprint max 0.95, never >0.95).
- Interleaving: only after base block, related same-subject types, no topic label.
- `mastered` requires ALL 6 `gate` flags: `delayed_24h` (>=24h after sleep), `serial_3_or_bkt` (3-streak `C>=2` or BKT >=0.95, key prereq >=0.98), `interleaved_transfer` (mixed + rephrased), `solo_depth` (why + boundary/counterexample + bug-find; code: trace + modify), `cbm_c3` (series at C=3), `format_ok` (goal `format_constraints`).

## 6. Hard Bans
- Never recommend rereading, highlighting, verbatim notes, cramming, or VARK styles.
- Never solve math/code mentally when `scripts/math_check.py` (`stem_math`/`higher_math`) or code tests (`programming`) apply.
