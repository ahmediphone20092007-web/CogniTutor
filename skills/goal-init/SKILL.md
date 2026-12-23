---
name: goal-init
description: Clarify a learning goal (6 blind spots + Contract), build a full or Live Map soft-prerequisite DAG (goals/<goal_id>/roadmap.json), register in state/profile.json, and initialize isolated state/goals/<goal_id>/.
---

# goal-init — clarify & initialize goal/DAG

*Exception: this skill creates/initializes JSON files directly (no tracker goal exists yet).*

## Inputs
- User goal description, optional `deadline` (`YYYY-MM-DD`), optional `why`, optional mode (`full` vs **Live Map**).
- `goals/<goal_id>/goal_spec/` (syllabus/requirements) and `goals/<goal_id>/benchmarks/` (past exams/reference tasks).

## Outputs
- `goals/<goal_id>/roadmap.json` (with optional `why`, `high_weight`, `source_ref`)
- `state/profile.json` (`active_goal`, `goals.<goal_id>`)
- `state/goals/<goal_id>/` (`mastery.json`, `cards.json`, `errors.json`, `sessions/`)

## Protocol

### Phase 0 — `clarify` (Mandatory Clarification Gate)
On any vague goal or 2+ interpretations, **do NOT write files or propose a full roadmap yet.**
1. Close the **6 blind spots** (max 3–4 questions/turn, up to 2 short rounds, `A / B / C` options):
   - (1) Goal & success criterion, (2) Scope & boundaries (specific chapters/tickets, not "all math"), (3) Real baseline (offer 3-question mini-check if unsure), (4) Deadline & weekly hours, (5) User sources & past exams (ask BEFORE inventing), (6) Depth & format (proofs vs `tool-first` applied vs intuition).
2. Offer mode: **A)** Full DAG from syllabus/goal, **B)** **Live Map** (start fast with **3–5 current topics**, grow the map as needs appear).
3. Present a **4–5 line Contract** (goal, scope, baseline/mode, deadline/budget, sources/depth) and wait for explicit confirmation before proceeding.

### Phase 1 — Build & Initialize
1. **Preconditions:** load `docs/pedagogy_lite.md` and `state/profile.json`. If `active_goal` exists and differs -> confirm switch. Never delete/modify old goals.
2. **ID & dirs:** propose `goal_id` (`[a-z0-9-]`, 3–40 chars), get approval. Create `goals/<goal_id>/{goal_spec,benchmarks}/`. If both empty and user has no files -> build from description only with explicit consent (note in report).
3. **Parse `goal_spec/` & `benchmarks/`:**
   - Extract topics with file+page locators, official weights, and format rules -> `format_constraints`.
   - Assign benchmark refs `<filename_no_ext>#<task_no>`; map tested skills + `target_bloom`.
   - Converted PDFs: read `<stem>.toc.md` first, then targeted line ranges; open `assets/` PNGs only if essential.
4. **Decompose (Full DAG or Live Map):**
   - **Full DAG:** decompose top-down to tier 0 (1 node = 1 testable skill, 1–3 sessions; `id`: `<area>_<topic>`).
   - **Live Map:** create **3–5 immediate topics** covering the learner's current week/target; add more nodes later via confirmed edits.
5. **DAG & tiers:** direct soft `prerequisites` only (no transitive edges). `tier = 0` if none, else `1 + max(prereq tier)`. Verify refs exist and graph is acyclic.
6. **Metadata:**
   - `exam_weight`: `high` (>=10% benchmark tasks or top official weight), `medium` (3–10%), `low` (<3% or prereq-only). Set `high_weight: true` for top-priority exam/past-ticket nodes.
   - Optional `why` (1 line: why the topic matters), `source_ref` (`[{"file": "...", "page": ..., "label": "..."}]`).
   - Optional `encompassings`: `{"<base_id>": 0.3..1.0}` — implicit practice weights for FIRe; fill **only** when solving this node genuinely practices `<base_id>` (never copy conceptual `prerequisites` blindly).
   - `target_bloom`: `remember|understand|apply|analyze|evaluate|create` (exam tasks >= `apply`).
   - `domain`: `stem_math|higher_math|programming|philosophy|languages|universal`.
   - `format_constraints`: global exact rules (no calculator, full justification, tests required, etc.).
7. **Approve before write:** show node counts/tier, `high_weight` nodes, `domain`, `format_constraints`, nodes missing `benchmark_refs`. Apply edits, confirm.
8. **Write `goals/<goal_id>/roadmap.json`** (UTF-8, indent 2; sorted by `tier`, then `id`; no deadline here):
   ```json
   {"goal_id":"math-exam","title":"...","domain":"stem_math","format_constraints":["..."],"nodes":[{"id":"arith_fractions","title":"...","tier":0,"prerequisites":[],"exam_weight":"low","high_weight":false,"why":"...","source_ref":[],"target_bloom":"apply","sources_user":[],"sources_auto":[],"benchmark_refs":["VAR-1#1"]}]}
   ```
9. **Update `state/profile.json`:** set `active_goal = <goal_id>`; set `goals.<goal_id>` = `{"deadline": "YYYY-MM-DD"|null, "desired_retention": <default 0.88, max 0.95>, "why": "..."|null}`. Keep other goals & `default_desired_retention`.
10. **Init `state/goals/<goal_id>/`:** create `sessions/`. Write `mastery.json` (`goal_id` + every node: `status`: `"available"` for tier 0 else `"locked"` [soft in UI/`learn`], `level: "novice"`, `bkt_p_mastery: 0.0`, `attempts_in_window: 0`, `consecutive_correct: 0`, `wheel_spinning: false`, `last_studied: null`, `next_review: null`, `gate`: 6 flags `false`). Create `cards.json` (`{"cards": []}`) and `errors.json` (`{"errors": []}`) ONLY if missing.
11. **Checks:** run `scripts/tracker.py validate-roadmap --goal <goal_id>`; confirm key parity `roadmap.nodes` <-> `mastery.nodes`, `available` iff tier 0, all benchmark tasks mapped (else report).
12. **Report:** goal, mode (Full/Live Map), deadline, tier counts, starting nodes, `format_constraints`, gaps. Next: `map-source` or `diagnose`. Remind user to start a new chat (or run `/clear` if supported).
