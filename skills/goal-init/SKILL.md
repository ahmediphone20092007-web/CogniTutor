---
name: goal-init
description: Build a prerequisite DAG from scratch (goals/<goal_id>/roadmap.json) from goal_spec/ and benchmarks/, register goal in state/profile.json, and initialize isolated state/goals/<goal_id>/.
---

# goal-init — initialize goal & DAG

*Exception: this skill creates/initializes JSON files directly (no tracker goal exists yet).*

## Inputs
- User goal description, optional `deadline` (`YYYY-MM-DD`), optional `why`.
- `goals/<goal_id>/goal_spec/` (syllabus/requirements PDF or MD) and `goals/<goal_id>/benchmarks/` (past exams/reference tasks).

## Outputs
- `goals/<goal_id>/roadmap.json`
- `state/profile.json` (`active_goal`, `goals.<goal_id>`)
- `state/goals/<goal_id>/` (`mastery.json`, `cards.json`, `errors.json`, `sessions/`)

## Protocol
1. **Preconditions:** load `docs/pedagogy_lite.md` and `state/profile.json`. If `active_goal` exists and differs -> ask confirm before switching. Never delete/modify old goals.
2. **ID & dirs:** propose `goal_id` (`[a-z0-9-]`, 3–40 chars), get approval. Create `goals/<goal_id>/{goal_spec,benchmarks}/`. If both empty -> ask user to add files; build from description only w/ explicit consent (mark in report).
3. **Parse `goal_spec/` & `benchmarks/`:**
   - Extract topics w/ file+section/page locators, official weights, and format rules -> candidate `format_constraints`.
   - Assign benchmark refs `<filename_no_ext>#<task_no>` (e.g., `VAR-1#5`); map tested skills + Bloom level (`target_bloom`).
   - For converted PDFs: read `<stem>.toc.md` first, then targeted line ranges; open `assets/` PNGs only if essential.
4. **Decompose top-down to tier 0:** ask "what must be known first?" until base nodes. 1 node = 1 testable skill/concept (1–3 sessions). `id`: unique snake_case `<area>_<topic>`.
5. **DAG & tiers:** direct `prerequisites` only (no transitive edges). `tier = 0` if none, else `1 + max(prereq tier)`. Verify all refs exist and graph is acyclic (full topo sort); fix cycles before writing.
6. **Metadata:**
   - `exam_weight`: `high` (>=10% benchmark tasks or top official weight), `medium` (3–10%), `low` (<3% or prereq-only).
   - `target_bloom`: `remember` | `understand` | `apply` | `analyze` | `evaluate` | `create` (exam tasks >= `apply`).
   - `domain`: `stem_math` | `higher_math` | `programming` | `philosophy` | `languages` | `universal`.
   - `format_constraints`: global exact strings (no calculator, full justification, etc.).
7. **Approve before write:** show node counts/tier, `high` weight nodes, `domain`, `format_constraints`, nodes w/o `benchmark_refs`. Apply edits, get confirmation.
8. **Write `goals/<goal_id>/roadmap.json`** (UTF-8, indent 2; nodes sorted by `tier`, then `id`; no extra fields; no deadline here):
   ```json
   {"goal_id":"math-exam","title":"...","domain":"stem_math","format_constraints":["..."],"nodes":[{"id":"arith_fractions","title":"...","tier":0,"prerequisites":[],"exam_weight":"low","target_bloom":"apply","sources_user":[],"sources_auto":[],"benchmark_refs":["VAR-1#1"]}]}
   ```
9. **Update `state/profile.json`:** set `active_goal = <goal_id>`; set `goals.<goal_id>` = `{"deadline": "YYYY-MM-DD"|null, "desired_retention": <default 0.88, max 0.95>, "why": "..."|null}`. Keep other goals & `default_desired_retention`.
10. **Init `state/goals/<goal_id>/`:** create `sessions/`. Write `mastery.json` (`goal_id` + every node: `status`: `"available"` for tier 0 else `"locked"`, `level: "novice"`, `bkt_p_mastery: 0.0`, `attempts_in_window: 0`, `consecutive_correct: 0`, `wheel_spinning: false`, `last_studied: null`, `next_review: null`, `gate`: 6 flags `false`). Create `cards.json` (`{"cards": []}`) and `errors.json` (`{"errors": []}`) ONLY if missing.
11. **Checks:** valid JSON, acyclic DAG, exact key parity `roadmap.nodes` <-> `mastery.nodes`, `available` iff tier 0, all benchmark tasks mapped (else report).
12. **Report:** goal, deadline, tier counts, starting nodes, `format_constraints`, gaps. Next: `map-source` or `diagnose`. Remind user to run `/clear`.
