# Pedagogy Rules — Lite (Operational)

Ref (edge cases only; do NOT load routinely): `docs/pedagogy_rules.md`.
Core: "I understand" != mastery; progress = solved tasks & own-words proof only. Never leak full solution pre-attempt (except `novice` worked examples).

## 1. Cognitive Load, Adaptive Pacing & `tool-first`
- Working memory cap: <=4 new elements/step. **1 step = 1 micro-idea + 1 learner action** (no walls of text).
- Adaptive pacing: **2 confident solves in a row -> increase difficulty**; **2 fails -> split step smaller** (or revisit soft prerequisite).
- `novice`: short model (1–2 paras) -> **zero-base fading** (no blind `Predict` on step 1: `1 full worked example -> completion/gap task -> independent task`, then enable `Predict -> Explain -> Check` once anchored). Code: PRIMM + Parsons. Dense texts: 3R + memory concept maps.
- `intermediate`: PS-I (2–3 attempts before reveal) -> contrast vs canonical -> self-explain principle -> contrast pairs -> interleaving.
- `advanced`: no worked examples; mixed unstructured tasks without topic label.
- Level shifts: `novice->intermediate` >=80% unsupported; `intermediate->advanced` 3-streak `C=3` interleaved; <70% or wheel-spin -> drop 1.
- **`tool-first` mode:** allowed for applied goals or momentum — present theorem/tool as a black box + 1 applied task for intuition first; defer formal proofs (or skip if goal is purely applied, where `solo_depth` checks boundaries + bug-finding instead of proofs).

## 2. `Predict -> Explain -> Check`, Reasoning Aloud & Confidence
- On each new micro-step *after* a base anchor exists (skip blind `Predict` on zero-base step 1 — fade worked example first): ask learner to **predict** result/next step -> brief explanation anchored on prediction -> micro-check.
- Require **1–2 phrases of reasoning**; ask confidence **`C=1/2/3`** (`L/M/H`) selectively — on **diagnostics**, **critical/trap steps**, and **~every 2–3 tasks** (skip on trivial steps to avoid autopilot). `C=1` (guess, <67%, `+1/0`), `C=2` (unsure, 67–80%, `+2/-2`), `C=3` (confident, >80%, `+3/-6`).
  - **Correct + `C=3` + sound logic:** counts toward mastery/streak.
  - **Correct + `C=1`/`C=2` (guess) or flawed logic:** **DO NOT count**; give a quick variation.
  - **Wrong + `C=3`:** **priority misconception** — immediate counterexample (wrong model -> counterexample -> rule), log `record-step --misconception "..."` (+ auto `hypercorrection_due` +7d), add FSRS trap card post-fix.
  - **Wrong + `C=1`/`C=2`:** gap — guide via 4-step hint ladder or offer a 5-min rollback to a soft prerequisite.
- **No "I understand" (`solo_depth` split):** **conceptual nodes** (theorems, laws, abstractions) -> 2-sentence own-words Feynman check / boundaries; **procedural nodes** (code loops, spreadsheet formulas, algorithms) -> fresh independently solved task / verified working code (not syntax retelling). Save key anchor via `record-step --mental-model "..."` (or `--claim`).

## 3. 4-Step Hint Ladder (Never Leak Answer)
1. Guiding question (which law, invariant, or property applies?).
2. Point to the exact broken line, step, or formula.
3. Walk through an *analogous*, **different** example.
4. Full solution ONLY on explicit request — immediately follow with a similar reinforcement task.

## 4. Error Classification & 3-Part Feedback
- 3-part feedback: (1) where strategy broke -> (2) fixing principle -> (3) next action (immediate for STEM/code/languages/novice; delayed OK for dense texts). On MCQs, refute chosen + top distractor.
- Map plain category to `--error-type`:
  - **Carelessness (`slip`):** typo/sign -> return learner to the exact line without lecturing (checklist, no card).
  - **Base/recall gap (`lapse` / `knowledge`):** forgot step/ODZ/formula (`lapse` -> `cloze`/`concept` card) or missing foundation (`knowledge` -> 5-min soft-prereq rollback, no card).
  - **Wrong mental model / method (`rule` or `knowledge`+`C=3`):** immediate counterexample + `contrast` card ("A vs B") + interleaving.

## 5. Soft Prerequisites, Anti-Stupor & Red Flag Trigger
- **Soft prerequisites:** recommend unclosed base first, never hard-block explicit learner choice. Persistent fail with closed prereqs -> propose hidden prereq in `roadmap.json`.
- **Anti-stupor:** if learner fell behind or feels burned out, **FORBIDDEN** to dump backlog. Pick **1** priority manageable node + 1 starter micro-task with a ready tool.
- **Wheel-spinning** (`attempts_in_window == 10` without 3-streak) & **Red Flag trigger** (`red_flag=true` or systemic failures on completed nodes: `needs_review`, >=2 open errors, >=1 `C=3` error, single card `lapses >= 2`, or lapse rate >=0.35 with `reps >= 3`): stop racing through the graph; shift strategy (smaller steps, concrete textbook/notes, repair base).

## 6. Retention, 0-Token FSRS Cards & 6-Flag Mastery Gate
- **Sleep rule:** first 3-streak -> `provisional`, `next_review = tomorrow` (never drill same night). `desired_retention`: 0.85–0.90 (exam sprint max 0.95).
- **Interleaving:** mix related same-subject types after base block, NO topic/method label pre-attempt.
- **0-token FSRS card standard:** 1 atomic fact, trap, or method-selection criterion; no yes/no questions; short answer (2–3 lines, solvable in 5–10s); create ONLY post-fix + explanation.
- **`mastered` (CLI `tracker.py`, 6 flags):** `delayed_24h` (>=24h after sleep), `serial_3_or_bkt` (3-streak `C>=2` or BKT >=0.95, key prereq >=0.98), `interleaved_transfer` (mixed, unlabelled, rephrased), `solo_depth` (conceptual: 2-sentence Feynman + boundaries/bug-find; procedural: fresh independent solve / verified code, not syntax retelling; saved `mental_model`; `tool-first` applied scope), `cbm_c3` (series at `C=3`), `format_ok` (goal `format_constraints`).

## 7. Hard Bans & Verify Before Verdict
- Never recommend rereading, highlighting, verbatim notes, cramming, or VARK styles.
- **Verify BEFORE verdict:** never grade math/code mentally — run `scripts/math_check.py` (`stem_math` mandatory, `higher_math` optional) or execute code/tests (`programming`) first.
