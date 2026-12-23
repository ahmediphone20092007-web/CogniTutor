> **English** | [Русский](README.ru.md)

# CogniTutor

A local, open-source, evidence-based AI tutoring framework that runs inside the AI coding agent you already use. Supports any subject (`stem_math`, `higher_math`, `programming`, `philosophy`, `languages`, `universal`), multiple parallel goals with isolated progress, an FSRS-6 exam planner with a **Today** view and FIRe implicit-repetition DAG, and a native desktop topic map with built-in 0-token flashcards.

![CogniTutor Dashboard](docs/screenshot-dark.png)

Full architecture lives in [SPEC.md](SPEC.md), agent instructions in [AGENTS.md](AGENTS.md), compact pedagogy cheat-sheet in [docs/pedagogy_lite.md](docs/pedagogy_lite.md), and the full pedagogy reference in [docs/pedagogy_rules.md](docs/pedagogy_rules.md).

## Preview in 5 Seconds (1 Command)

Explore the dashboard right away with in-memory demo data (11 topics across 4 tiers with `why`/`notes`/`source_ref`/`high_weight`, `mental_model`/`misconceptions`, soft prerequisites, a stale `>14d` topic, a Red Flag topic, 2 example errors, 8 FSRS cards including LaTeX, code blocks, an inline SVG diagram, and flag `F` across a 7-day forecast, `RU / EN` switcher, dark & light themes) without creating or modifying anything in `goals/` or `state/`:

```bash
python scripts/dashboard.py --demo
```

- **Windows (no console window):** `python scripts/dashboard.pyw --demo` (or double-click `scripts/dashboard.pyw`).
- **Headless / no `pywebview`:** falls back cleanly to a self-contained offline HTML snapshot in your OS temp directory without a traceback.

## Setup in 3 Steps

### 1. Prepare the environment

Dependencies are lightweight (no CUDA or heavy ML packages) and pinned in `requirements.txt`.

**Windows (PowerShell):**

```powershell
python scripts/setup.py
```

**macOS / Linux:**

```bash
python3 scripts/setup.py
```

The script checks Python 3.10+, creates `.venv`, installs dependencies, prepares `goals/`, `sources/`, `state/`, creates a starter `state/profile.json` (never overwriting an existing profile), and verifies the tracker. Run read-only checks with `--check-only`.

Manual alternative:

```powershell
# Windows (PowerShell)
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

```bash
# macOS / Linux
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

### 2. Open the folder in your AI agent

Launch any supported agent from the `cogni-tutor` repository root.

### 3. Send your first goal

- *"I want to prepare for a linear algebra exam by June 15 — here is the syllabus."*
- *"I want to learn Python backend development from scratch in the evenings."*
- *"I put my notes in `sources/user/my_notes.pdf`; help me study and test myself."*
- Not sure where to start? Just say: *"hi, where do I start?"*

Open the topic map anytime with `.venv\Scripts\python.exe scripts/dashboard.py` (Windows) / `.venv/bin/python scripts/dashboard.py` (macOS/Linux), or `scripts/dashboard.pyw` on Windows for a silent launch without a terminal window.

## Supported AI Agents & Scope

> **Environment requirement:** CogniTutor runs inside **agentic IDEs and CLIs with local terminal & filesystem access** — not in a plain browser chat without disk access.
>
> **Best-fit scope:** optimal for structured disciplines and exams (STEM, programming, mathematics, CS, engineering) with clear dependency graphs and verifiable tasks.

| Agent / IDE | Entry Point |
|---|---|
| Claude Code | `CLAUDE.md` |
| Cursor | `.cursor/rules/cogni-tutor.mdc` |
| Windsurf / Codex / OpenCode | `AGENTS.md` |
| Antigravity | `AGENTS.md` |
| Gemini CLI | `GEMINI.md` |
| VS Code Copilot Agent | `.github/copilot-instructions.md` |

`AGENTS.md` is the single source of truth; every other file is a thin wrapper pointing to it.

## How It Works

- **Clarification Gate & Live Map:** on vague goals, the tutor asks up to 3–4 short `A / B / C` questions to close 6 blind spots (goal, scope, baseline, deadline/time, user sources, depth/format) and confirms a 4–5 line **Contract** before writing files. You can build a full DAG or start fast with a **Live Map** of 3–5 topics.
- **Soft prerequisite graph:** each goal is broken into ordered topics with soft prerequisites — you can inspect and open any topic directly, see recommended foundations with their status, and highlight the minimal unmastered chain via **Compass**.
- **`Predict → Explain → Check` & `tool-first`:** every micro-step asks for a prediction before explanation and ends with a check. Applied goals can use **`tool-first`** (black-box tool + applied task before proofs). Adaptive scaffolding adjusts to `novice`, `intermediate`, and `advanced`, stepping difficulty up after 2 confident solves or splitting smaller after 2 misses.
- **4-step hint ladder & Anti-stupor:** stuck learners get (1) guiding question -> (2) exact broken step -> (3) analogous different example -> (4) full solution only on explicit request + reinforcement task. When overwhelmed, **Anti-stupor** picks 1 manageable node and 1 starter task instead of dumping the backlog.
- **Reasoning memory & confidence `1–3`:** you state 1–2 phrases of reasoning and confidence (`1` guess, `2` unsure, `3` confident). High-confidence errors trigger immediate counterexamples, a 7-day hypercorrection check, and `misconceptions` tracking. Before closing a node, a **Feynman check** saves your own-words anchor into `mental_model` (max 3 short entries per node, `<=140` chars, synced to `context` and direct prerequisites).
- **Red Flag & tool verification:** math is verified via `sympy` (`scripts/math_check.py`) and code by actually running tests *before* grading. Systemic failures (`wheel_spinning`, `needs_review`, `>=2` open or `>=1` `C=3` errors, single-card `lapses >= 2`, or lapse rate `>=0.35` with `reps >= 3`) raise a **Red Flag** to pause racing and shift strategy.
- **6-criteria Mastery Gate:** *"I get it"* never counts for the AI tutor. CLI completion via `tracker.py` closes a topic only after a 24h delayed check, streak/BKT threshold, interleaved transfer, Feynman check (`mental_model`) & error spotting (`solo_depth`), `C=3` confidence on correct answers, and goal format compliance. (In the desktop UI, you can also adjust status manually if needed.)

## Included Skills (9)

| Skill | Purpose |
|---|---|
| `goal-init` | Clarification Gate (6 blind spots + Contract), Full DAG or 3–5 topic **Live Map** |
| `fetch-source` | Verified theory search via `trusted_sources.yaml` (asks for local user notes first) |
| `map-source` | Chapter-scoped PDF ingestion (`why`, `source_ref`, soft prereqs) + past-exam `high_weight` analysis |
| `diagnose` | Bottom-up diagnostic with reasoning-aloud + CBM `1–3` confidence & `--misconception` logging |
| `learn` | `Predict → Explain → Check`, `tool-first`, 4-step hints, Anti-stupor, Feynman check + `mental_model` |
| `review` | 0-token-first review; agent handles flagged (`F`/`1`) cards, hypercorrection, and Red Flag shifts |
| `mock-audit` | Format clarification up front, hint-free dual-axis content/format audit, and 80/20 deadline plan |
| `drill` | Unlabelled interleaved practice across 2–4 nodes (no topic name pre-attempt) + contrast FSRS cards |
| `unstick` | Guided help on external homework/mock tasks via the 4-step hint ladder linked to `roadmap.json` |

## Desktop Dashboard Highlights

- **Today view, FSRS-6 exam planner & FIRe DAG:** exam deadline pacing with dynamic retention ramp, daily burden caps, topological readiness, implicit prerequisite credit with honest undo via append-only `review_log.jsonl`, and modular offline UI assets documented in [docs/ui_design.md](docs/ui_design.md).
- **Structured map + Obsidian graph export:** view topics in the clean hierarchical SVG map, or export/sync any goal as linked Markdown notes (`[[WikiLinks]]`, YAML frontmatter, tags, `mental_model`/`misconceptions`, `_MOC_<goal_id>.md`, and preconfigured `.obsidian/graph.json`) to explore the full force-directed graph inside real **Obsidian**.
- **Compass & Anti-stupor:** highlight the minimal chain of unmastered prerequisites to any target topic, or click **Where to start?** to jump to one highest-priority manageable step.
- **Quick search (`Ctrl+K`) & smart filters:** command palette across topics, cards, and errors; filter by `high_weight`, Red Flag (repeated per-card lapses, wheel-spinning, needs review, or open/C=3 errors), flagged for AI (`F`), or unreviewed `>14d`.
- **Safe inline editing (desktop app):** edit or delete FSRS cards, save personal node `notes` in `state/goals/<goal_id>/mastery.json`, switch status manually, open validated local `source_ref` files, and click **Export to Obsidian** with folder selection (atomic writes with traversal protection; automatically read-only/hidden in `--html`).
- **Offline rich content & stats:** bundled KaTeX (`$...$` / `$$...$$`, no CDN), lightweight syntax-highlighted code blocks with copy button, safe local images, a 7-day FSRS forecast chart, 7d/14d activity stats, and a 3-step Empty State onboarding screen with one-click **Open Demo**.

See [ROADMAP.md](ROADMAP.md) for completed milestones and planned ideas.

## Obsidian Integration

Export any goal as an Obsidian-ready folder (or safely sync into an existing Vault — only files with `managed_by: cognitutor` and the matching `goal_id` are updated or pruned; personal notes are never touched):

```bash
# Default output: exports/obsidian/<goal_id>/ (gitignored)
.venv/bin/python scripts/tracker.py export-obsidian <goal_id>

# Custom Vault directory; --with-graph-config overwrites existing .obsidian/graph.json
.venv/bin/python scripts/tracker.py export-obsidian <goal_id> --out /path/to/vault --with-graph-config
```

Or click **Export to Obsidian** inside the desktop dashboard toolbar to export, open the folder, or launch it in Obsidian (checks your local `obsidian.json` vault registry first and guides you with a one-time setup tip instead of triggering `Vault not found.`). Each note includes YAML frontmatter (`status`, `high_weight`, `red_flag`, tags for graph color groups), one-way prerequisite `[[WikiLinks]]` (clean directed arrows), `why`, `notes`, non-empty `mental_model` / `misconceptions` sections, `source_ref`, and collapsible FSRS card callouts (`> [!question]-`), plus `_MOC_<goal_id>.md`.

## Token Economy & Model Choice

- **Compact CLI briefs:** agents read tiny snapshots via `tracker.py brief`, `context <node_id>`, and update state in one `record-step` call instead of dumping full JSON files.
- **0-token spaced repetition:** review due FSRS cards locally inside the desktop dashboard (**Cards** tab, click **Flag for tutor** or press `F`) or in the terminal via `scripts/flashcards_cli.py`. Bring the agent in only for missed (`1`) or flagged (`f`) cards.
- **Model tiering:** use faster, cheaper models for routine `diagnose`, `review`, `map-source`, and straightforward drills; reserve stronger models for `goal-init` DAG design, deep `learn` sessions, and `mock-audit`.
- **Context hygiene:** disable unrelated MCP servers while studying and start a new chat (or run `/clear` if supported) after each completed topic.

## Data Management & Privacy

Manage all local learning state safely with built-in CLI commands (no raw JSON editing):

> **Privacy / offline boundary:** the desktop app, topic map, and FSRS card reviews run **100% locally at 0 tokens** (zero external network calls or CDNs). During active AI tutoring sessions, relevant study context (snippets of notes, `misconceptions`, and excerpts from local PDFs) is sent to your chosen cloud or local LLM.

```bash
# Undo the latest mastery.json change using rotating snapshots in state/goals/<goal_id>/.backups/
.venv/bin/python scripts/tracker.py undo <goal_id>
.venv/bin/python scripts/tracker.py undo <goal_id> --steps 2

# Back up state/ and goals/ (excludes *.bak, *.tmp, *.lock, *.html, .backups/; saves cognitutor-backup-YYYYMMDD-HHMMSS.zip)
.venv/bin/python scripts/tracker.py backup
.venv/bin/python scripts/tracker.py backup -o my-backup.zip

# Restore with zip-slip protection (--force creates an automatic pre-restore backup first)
.venv/bin/python scripts/tracker.py restore my-backup.zip
.venv/bin/python scripts/tracker.py restore my-backup.zip --force

# Delete a goal safely (dry-run preview without --yes; switches active_goal automatically)
.venv/bin/python scripts/tracker.py delete-goal <goal_id>
.venv/bin/python scripts/tracker.py delete-goal <goal_id> --yes
```

*(On Windows, replace `.venv/bin/python` with `.venv\Scripts\python.exe`.)*

`.gitignore` excludes `goals/*`, `sources/user/*`, `sources/auto/*`, `state/profile.json`, `state/goals/*`, `state/*.html`, `cognitutor-backup-*.zip`, `*.pdf`, and `.env` so personal notes and progress never leak to git. Files in `sources/user/` are treated as strictly read-only.

## CLI Tools Quick Reference

| Tool | Purpose |
|---|---|
| `scripts/setup.py` | Cross-platform setup & health check (`--check-only`, `--skip-install`, `--root`) |
| `scripts/dashboard.py` | Native `pywebview` desktop dashboard (`--demo`, `--html`, `--open`, `--no-open`, `--goal`, `-o`) |
| `scripts/dashboard.pyw` | Windows silent launcher via `pythonw.exe` (no console window, forwards all flags) |
| `scripts/tracker.py` | CLI for `brief`, `today`, `set-exam-config`, `context`, `record-step`, `add-card`, `review-card`, `undo-review`, `fire-preview`, `calibration`, `goals`, `switch-goal`, `due`, `outer-fringe`, `validate-roadmap`, `export-obsidian`, `undo`, `backup`, `restore`, `delete-goal` |
| `scripts/fsrs_exam.py` | Pure-stdlib FSRS-6 scheduler, dynamic exam retention, daily queue & topological readiness planner |
| `scripts/fire_engine.py` | FIRe Max-Path DAG implicit-repetition engine, `review_log.jsonl`, honest undo & calibration |
| `scripts/flashcards_cli.py` | Offline terminal FSRS trainer (`--goal`, `--all-goals`, `--limit`, `--today`) |
| `scripts/ingest_pdf.py` | Read-only PDF → Markdown + `.toc.md` converter with header cleanup & figure extraction |
| `scripts/math_check.py` | Safe AST + SymPy verifier (`eval`, `equiv`, `check-eq`, `solve-eq`) |

## Tests

Run the full cross-platform test suite (stdlib `unittest`):

```bash
python -m unittest discover -s tests
```

## License

Released under the [MIT License](LICENSE).
