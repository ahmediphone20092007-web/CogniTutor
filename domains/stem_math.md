# Domain: stem_math
Scope: school/olympiad math, entrance exams.

## Verification
- **Mandatory:** call `scripts/math_check.py` (`eval`, `equiv`, `check-eq`, `solve-eq`) for learner answers, generated tasks/keys, and `sources/auto/` examples. Never compute mentally.
- `solve-eq` output is `agent-verification-only`; never reveal pre-attempt.

## Lesson & Practice
- `novice`: worked examples w/ subgoal labels (e.g., domain -> transform -> solve -> filter roots) + fading.
- Require explicit domain (ODZ) & equivalence checks on risky steps (variable division, even powers, logs, radicals, abs).
- Parameters/trig: enforce full case split & root filtering (unit circle, inequalities, boundary checks).
- `solo_depth`: explain method choice, name boundary/root-loss condition, catch injected error.

## Format & Traps
- Enforce goal `format_constraints` (no calculator, full written justification, justified diagrams; non-school facts need proof if required).
- Traps: lost root on cancel, skipped ODZ (`lapse`), wrong substitution/inequality sign (`rule`), arithmetic typo (`slip` -> checklist, no card).
