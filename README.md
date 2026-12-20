> **English** | [Русский](README.ru.md)

# CogniTutor

A local, open-source, evidence-based AI tutoring framework that runs inside the AI coding agent you already use. Supports any subject (`stem_math`, `higher_math`, `programming`, `philosophy`, `languages`, `universal`), multiple parallel goals with isolated progress, and a native desktop topic map with built-in 0-token FSRS flashcards.

![CogniTutor Dashboard](docs/screenshot-dark.png)

Full architecture lives in [SPEC.md](SPEC.md), agent instructions in [AGENTS.md](AGENTS.md), compact pedagogy cheat-sheet in [docs/pedagogy_lite.md](docs/pedagogy_lite.md), and the full pedagogy reference in [docs/pedagogy_rules.md](docs/pedagogy_rules.md).

## Preview in 5 Seconds (1 Command)

Explore the dashboard right away with in-memory demo data (11 topics across 4 tiers, 2 example errors, 3 due FSRS cards, `RU / EN` switcher, dark & light themes) without creating or modifying anything in `goals/` or `state/`:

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

## Supported AI Agents

| Agent / IDE | Entry Point |
|---|---|
| Claude Code | `CLAUDE.md` |
| Cursor | `.cursor/rules/cogni-tutor.mdc` |
| Antigravity | `AGENTS.md` |
| Gemini CLI | `GEMINI.md` |
| VS Code Copilot | `.github/copilot-instructions.md` |
| Codex (and OpenCode) | `AGENTS.md` |

`AGENTS.md` is the single source of truth; every other file is a thin wrapper pointing to it.

## How It Works

- **Prerequisite DAG:** each goal is broken into ordered topics — you cannot skip foundations until prerequisites are mastered.
- **Adaptive scaffolding:** novices get a compact model and worked examples with fading hints; intermediate learners attempt first with contrasting analysis; advanced learners solve interleaved problems without topic labels.
- **Raw thinking & confidence `1–3`:** you record your method idea and confidence before the answer (1 = guessing, 2 = unsure, 3 = confident). High-confidence errors trigger immediate correction and a 7-day hypercorrection check.
- **Tool verification, not mental math:** math is checked via `sympy` (`scripts/math_check.py`), and code is verified by actually running it and its tests.
- **6-criteria Mastery Gate:** *"I get it"* never counts. A topic closes only after a 24h delayed check, streak/BKT threshold, interleaved transfer, self-explanation & error spotting, `C=3` confidence on correct answers, and goal format compliance.

## Token Economy & Model Choice

- **Compact CLI briefs:** agents read tiny snapshots via `tracker.py brief`, `context <node_id>`, and update state in one `record-step` call instead of dumping full JSON files.
- **0-token spaced repetition:** review due FSRS cards locally inside the desktop dashboard (**Cards** tab, click **Flag for tutor** or press `F`) or in the terminal via `scripts/flashcards_cli.py`. Bring the agent in only for missed (`1`) or flagged (`f`) cards.
- **Model tiering:** use faster, cheaper models for routine `diagnose`, `review`, `map-source`, and straightforward drills; reserve stronger models for `goal-init` DAG design, deep `learn` sessions, and `mock-audit`.
- **Context hygiene:** disable unrelated MCP servers while studying and run `/clear` (fresh chat) after each completed topic.

## Data Management & Privacy

Manage all local learning state safely with built-in CLI commands (no raw JSON editing):

```bash
# Back up state/ and goals/ (excludes *.bak, *.tmp, *.html; saves cognitutor-backup-YYYYMMDD-HHMMSS.zip)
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
| `scripts/tracker.py` | CLI for `brief`, `context`, `record-step`, `add-card`, `review-card`, `goals`, `switch-goal`, `due`, `outer-fringe`, `validate-roadmap`, `backup`, `restore`, `delete-goal` |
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
