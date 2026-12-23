# CogniTutor Roadmap

Tracks completed milestones and planned future improvements. Strict offline-first operation, zero external CDNs, backward compatibility with `schema_version: 1`, and personal data isolation (`.gitignore`) remain hard constraints for all phases.

## Completed — v1.1

### Core Framework
- [x] Multi-goal workspace isolation (`goals/`, `state/profile.json`, `state/goals/<goal_id>/`)
- [x] Prerequisite DAG validation, BKT updates, FSRS scheduling, and 6-criteria Mastery Gate in `scripts/tracker.py`
- [x] Safe CLI backup/restore (with zip-slip protection) and dry-run `delete-goal`
- [x] Offline terminal FSRS trainer (`scripts/flashcards_cli.py`), PDF ingestion (`scripts/ingest_pdf.py`), and SymPy verifier (`scripts/math_check.py`)
- [x] Cross-platform setup script (`scripts/setup.py`) and CI matrix (Windows / macOS / Linux)

### Data, Reasoning Memory & Analytics (Block A)
- [x] Optional backward-compatible `roadmap.json` fields: `why`, `notes` (`mastery.json` with `roadmap.json` fallback), `source_ref`, `high_weight`, `tags`, and soft prerequisite semantics
- [x] Per-node reasoning memory in `mastery.json`: `mental_model` and `misconceptions` (max 3 entries, <=140 chars soft truncation, case-insensitive dedupe, FIFO eviction)
- [x] CLI flags `--mental-model`/`--claim`, `--misconception`, and `--resolve-misconception <substr|all>` in `record-step` and `update-node` (safe no-op on misses without overwriting `.bak`)
- [x] `tracker.py context` returns `mental_model` and `misconceptions` for the target node and its direct prerequisites
- [x] Split `mastered` permissions: strict 6-flag Mastery Gate in CLI for AI agents; manual status override in desktop UI
- [x] Unified **Red Flag** criteria (per-card `lapses >= 2`, `wheel_spinning`, `needs_review`, `>=2` open errors, `>=1` `C=3` error, lapse rate `>=0.35` with `reps >= 3`) and `>14d` staleness check
- [x] Cycle-safe **Compass** minimal path, **Anti-stupor** prioritization, 7-day FSRS forecast, and 7d/14d activity stats

### AI Pedagogy, Rules & 9 Skills (Block B)
- [x] Global **Clarification Gate** in `AGENTS.md` (6 blind spots, max 3–4 `A/B/C` questions/turn, mandatory 4–5 line Contract before writes, no guessing on "don't understand")
- [x] Synced agent wrappers: `CLAUDE.md`, `GEMINI.md`, `.cursor/rules/cogni-tutor.mdc`, `.github/copilot-instructions.md`
- [x] Compact `docs/pedagogy_lite.md`: `Predict -> Explain -> Check`, reasoning-aloud + CBM `1–3` matrix, 4-step hint ladder, Feynman check (`mental_model` -> `solo_depth`), `tool-first` mode, adaptive pacing, Anti-stupor, Red Flag trigger, 0-token FSRS card standard, and verify-before-verdict
- [x] Updated 7 core skills (`goal-init` w/ Phase 0 `clarify` & **Live Map**, `fetch-source`, `map-source` w/ chapter scoping & past-exam `high_weight`, `diagnose`, `learn`, `review`, `mock-audit`)
- [x] Added 2 new skills: `drill` (unlabelled interleaved practice + contrast cards) and `unstick` (4-step hint ladder on external problems linked to `roadmap.json`)

### Desktop Dashboard (Block C)
- [x] Clean hierarchical SVG **Structure** view (no built-in Canvas graph), soft prerequisites, **Compass**, **Where to start?** (Anti-stupor), and right inspector (`why`, clickable base w/ statuses, `source_ref`, editable `notes`, non-empty `mental_model` & `misconceptions`, Red Flag badge, manual status selector)
- [x] Modal `Ctrl+K` / `Cmd+K` command palette across nodes (incl. `mental_model`/`misconceptions`), FSRS cards, and errors; smart filters (`high_weight`, Red Flag, Flagged `F`, `>14d`)
- [x] Atomic desktop `js_api` editing (`update_card`, `delete_card`, `update_node_notes`, `update_node_status`) and validated `open_source` launcher with traversal/symlink protection and read-only `--html` fallback
- [x] Bundled offline KaTeX (JS + CSS + 11 inlined `.woff2`, zero CDNs), syntax-highlighted code blocks with copy button, safe local images, pure SVG 7-day FSRS forecast chart, 7d/14d activity counters, 3-step Empty State onboarding, and enriched in-memory `--demo`

### Native Obsidian Integration (Block D)
- [x] `scripts/obsidian_export.py` & `tracker.py export-obsidian` (default `exports/obsidian/<goal_id>/`, gitignored)
- [x] Short readable filenames (`<=32` chars), YAML `aliases`/frontmatter/tags without `#`, one-way `[[WikiLinks]]`, `_MOC_<goal_id>.md`, collapsible FSRS callouts (`> [!question]-`), and non-empty `mental_model` / `misconceptions` sections
- [x] Safe idempotent sync (`managed_by: cognitutor` marker preserves personal `.md` files) and `.obsidian/graph.json` (`-file:_MOC`, `showArrow: true`, integer `rgb` colorGroups)
- [x] Desktop **Export to Obsidian** button with folder picker and smart `obsidian.json` vault check (prevents `Vault not found.` with RU/EN one-time setup hint)

### Pre-Release Hardening (v1.1.0)
- [x] Strict CSP with per-render `script-src 'nonce-...'` (no `unsafe-eval`, no external network), `inline_assets` allowlist filtering, safe image scheme validation, and HTML escaping helper in `scripts/viz/`
- [x] Hardened AST math parser in `scripts/math_verify/` (explicit `__` & attribute `.` rejection, forbidden identifiers, AST depth/node caps, no `eval`/`sympify`)
- [x] Optimistic concurrency (`revision`) with node/field-level and per-card merge, inter-process `.lock` with stale-lock recovery, Windows `PermissionError` retry on atomic writes, and non-clobbering live notes reload in UI
- [x] Rotating snapshots in `state/goals/<goal_id>/.backups/` (last 10) + reversible `tracker.py undo <goal_id> [--steps N]`
- [x] Archiving of evicted/resolved `mental_model` and `misconceptions` into `archived_*` (capped at 20, kept out of compact `context`)
- [x] Obsidian export hardening: strict foreign `.obsidian/graph.json` protection, Unicode NFC normalization, UTF-8 byte & Windows path length limits, percent-encoded `obsidian://open?path=...`, MathJax `\(...\)`/`\[...\]` → `$...$`/`$$...$$` conversion (code-safe), and orphan-free rename tracking via `cognitutor_id`
- [x] Compact pedagogy refinements: zero-base worked-example fading before `Predict`, conceptual vs procedural `solo_depth` split, and selective confidence tracking
- [x] Verified light-theme WCAG AA contrast (`#1f7a5c` >= 4.5:1 on `#f5f2eb` / `#fbf9f4`) and updated README environment/privacy/scope documentation

## Completed — v1.2.0-beta (v1.2a + v1.2b + Modular Refactor)

### FSRS-6 Exam Planner & Today View (v1.2a)
- [x] Pure-stdlib 21-parameter FSRS-6 engine (`scripts/fsrs_exam.py`) with dynamic exam retention ramp, anti-fuzz collapse, and rollover-aware scheduling
- [x] Daily burden limits & dual-mode queue (`tracker.py today`, `tracker.py set-exam-config`) with pull-forward, micro-interleaving, topological readiness, and leech hysteresis
- [x] Desktop **Today** tab (`scripts/viz/assets/js/10_today.js`) surfacing daily FSRS-6 pacing, recommended node, and session handoff

### FIRe DAG Engine, Append-Only Review Log & Calibration (v1.2b)
- [x] Pure-stdlib Max-Path FIRe engine (`scripts/fire_engine.py`) with 4 anti-false-credit guards, asymmetric upward penalties, and conditional downward diagnostics (`--failed-prereq`)
- [x] Append-only `review_log.jsonl`, honest `tracker.py undo-review`, `tracker.py fire-preview`, and explicit-only `tracker.py calibration`

### Modular UI & AGENTS Refactor
- [x] Extracted offline frontend assets (`scripts/viz/assets/dashboard.css`, `scripts/viz/assets/js/00_core.js`–`50_palette_init.js`, `rich_content.js`, `command_palette.js`) governed by `docs/ui_design.md` and `.cursor/rules/cogni-tutor-ui.mdc`
- [x] Compact `AGENTS.md` and synced wrappers (`CLAUDE.md`, `GEMINI.md`, `.cursor/rules/cogni-tutor.mdc`, `.github/copilot-instructions.md`)

## Planned — Next
1. [ ] **Procedural 0-token cards:** verifiable answers (number / string / formula / automated code tests)
2. [ ] **FSRS-6 parameter optimization:** fitting weights over append-only `review_log.jsonl`
3. [ ] **MCP server over `tracker.py`:** typed Mastery Gates enforced in code rather than prompts
4. [ ] **Goal Packs & Obsidian managed blocks:** shareable exam structure templates (without copyrighted PDFs) and `%% cognitutor:begin/end %%` sections in Obsidian notes
