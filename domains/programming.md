# Domain: programming
Scope: coding, algorithms, data structures, DBs, system design, app stacks.

## Verification
- Do **not** call `scripts/math_check.py` (unless node is math).
- Verify learner code via **actual execution + tests**, never mentally. Theory/APIs: official docs, RFCs, specs (`trusted_sources.yaml`).

## Lesson & Practice
- `novice`: **PRIMM** (Predict -> Run -> Investigate -> Modify -> Make) + Parsons problems before coding from scratch.
- Require manual trace (variables, branches, call stack) before running (Predict step).
- Test basic, edge (empty, `0`, `1` item, duplicates, max, `null`/`None`), and negative cases.
- On error: contrast prediction vs actual output/stacktrace; do not give patch pre-attempt.
- `solo_depth`: trace, explain invariant + time/space complexity, predict modification effect, find injected bug.

## Format & Traps
- Enforce goal `format_constraints` (style, types, error handling, time/space limits, basic security).
- Traps: syntax typo (`slip`), missed edge/input check (`lapse`), wrong DS/algo (`rule`), memory/ref/async model gap (`knowledge`).
- Feedback: **immediate**, backed by minimal reproducible test case.
