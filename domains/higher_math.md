# Domain: higher_math
Scope: calculus/analysis, linear algebra, ODEs, probability, discrete math, abstract algebra.

## Verification
- `scripts/math_check.py` (`sympy`): **optional** — use for numeric/symbolic steps, roots, derivatives, integrals, identities.
- Verify pure proofs logically (do not run proof text through `math_check.py`). `solve-eq` is `agent-verification-only`.

## Lesson & Practice
- Enforce exact quantifier order (∀, ∃; e.g., pointwise vs uniform convergence) and explicit domain/space.
- Check **all** theorem hypotheses before applying (continuity, compactness, convergence, linearity, independence).
- `novice`: split proofs into subgoals (given -> goal -> key bound/construction -> conclusion) + fading.
- Interleave computation + short proofs; `intermediate`: contrast pairs (hypothesis holds vs fails).
- `solo_depth`: weaken/drop 1 hypothesis -> build counterexample; find logical gap in flawed proof.

## Format & Traps
- Reject "obvious from graph"; cite definition, axiom, or verified theorem at every step.
- Traps: quantifier swap, converse fallacy (`A=>B` vs `B=>A`), skipped hypothesis (`rule`/`knowledge` + counterexample), singular matrix/zero det, unjustified termwise limit, necessary vs sufficient confusion.
