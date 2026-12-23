---
name: fetch-source
description: Search, cross-check via trusted_sources.yaml trust ladder, and verify theory/examples for empty or partial roadmap nodes; saves sources/auto/<domain>/<node_id>.md and updates roadmap.json (sources_auto, optional source_ref/why) and gap_report.md.
---

# fetch-source — source & verify node theory

## Inputs (fixed cache order; no raw JSON reads for lookup)
1. `docs/pedagogy_lite.md` -> this skill -> `trusted_sources.yaml` -> 1 `domains/<domain>.md` (fallback `universal.md`).
2. `scripts/tracker.py brief` -> `scripts/tracker.py context <node_id>` + `goals/<goal_id>/gap_report.md`.

## Outputs
- `sources/auto/<domain>/<node_id>.md`
- `goals/<goal_id>/roadmap.json` (`sources_auto` array + optional `source_ref`/`why` when missing)
- `goals/<goal_id>/gap_report.md` (updated binding + recalculated coverage)

Defs: `skills/diagnose/SKILL.md`. Report template: `skills/map-source/SKILL.md`.

## Protocol
> **HARD STOP (no web tool):** If the active agent has NO web-search or URL-fetch tool available, it is **FORBIDDEN** to invent URLs/citations or set `status: verified` / `cross_checked`. Stop immediately and ask the user to provide sources (e.g., via `sources/user/` + `map-source`). Fall back to L4 `unverified` only with explicit user consent after warning.

1. **Preconditions & Clarification Gate:** run `tracker.py brief` (`Active goal: none` -> `goal-init`; error -> stop & report). Before searching externally, confirm whether the learner already has local textbooks, lecture slides, or notes for this goal/node (`sources/user/` is strictly read-only). Load `trusted_sources.yaml` + 1 `domains/<domain>.md` (re-check node `domain` from `context` once selected).
2. **Select 1–3 nodes (default 1/pass):** user-named (warn if already `full` in `sources_user`), else priority: (1) empty outer-fringe / `high_weight` nodes, (2) other empty nodes (`tier` asc -> dependents desc -> `exam_weight`), (3) `partial` nodes. Reuse existing `verified`/`cross_checked` files; upgrade `unverified`/`conflict` when possible.
3. **Trust ladder (`trusted_sources.yaml`, ascending `priority`):**
   - L1 `user` (`sources/user/`): if unlinked file exists -> suggest `map-source` first.
   - L2 `curated_open` (`status: verified`): authoritative open sources for `domain` (skip to L3 if absent/`universal`). Record title, URL/ref, date `YYYY-MM-DD`.
   - L3 `web_search` (`status: cross_checked`): >=2 **independent** sources (no mirrors/reposts). Lower `priority` wins conflicts; unresolved same-level conflict -> `status: conflict` + `## Source Conflicts`.
   - L4 `model_memory` (`status: unverified`): only if offline or L2–L3 failed. Warn user first, add warning banner, tag key claims `[unverified]`. Never sole ground to grade learner answers.
   - No verbatim copyright dumps; write concise original notes matching `sources_user` notation.
4. **Domain verification (mandatory pre-write):**
   - `stem_math`: verify ALL calculations, transforms, roots, keys via `scripts/math_check.py` (`eval`/`equiv`/`check-eq`/`solve-eq`; `solve-eq` agent-only). Never mental math.
   - `higher_math`: `math_check.py` for numeric/symbolic steps; check proofs logically (quantifiers, hypotheses).
   - `programming`: actually run examples/tests; check APIs vs official docs/RFCs.
   - Other domains: do NOT call `math_check.py`; verify via L2–L3 sources & `domains/<domain>.md`.
   - Align with goal `format_constraints` and `target_bloom`.
5. **Write `sources/auto/<domain>/<node_id>.md` (UTF-8):**
   - YAML frontmatter: `node_id`, `domain`, `status` (`verified|cross_checked|conflict|unverified`), `trust_level` (`2|3|4`), `updated` (`YYYY-MM-DD`), `verified_with` (`math_check.py|code_tests|source_cross_check|unverified_memory`), `sources` (`title`, `url_or_ref`, `accessed`).
   - 6 sections: `# <title>`, `## 1. Mental Model` (1–2 paras, <=4 new items), `## 2. Rules & Boundaries`, `## 3. Worked Examples` (2–4 w/ subgoal labels), `## 4. Traps & Distractors` (3–5 w/ type + refutation), `## 5. Practice Exercises` (3–5 at `target_bloom`, NO answers shown, 1–2 traps + 1 contrast), (`## Source Conflicts` if `conflict`), `## 6. Verification Keys (agent-only)`.
6. **Update `roadmap.json` & `gap_report.md`:** re-read `roadmap.json`, append path to `sources_auto` (no dupes, keep all else). Optionally populate `source_ref` (if absent, pointing to the new `.md` file + `label`) and concise `why` (if missing). Update `gap_report.md` (`locator`: `§1–5 (<status>)`; `coverage`: `full` only if `verified`/`cross_checked` w/ theory+examples+exercises, else `partial`).
7. **Check & report:** `sources/user/` untouched, frontmatter valid, verification done, JSON valid, gap report synced. Report node, path, status/trust level, verifier, remaining empty count, next step (`learn`/`diagnose`/`fetch-source`). Remind to start a new chat (or run `/clear` if supported).
