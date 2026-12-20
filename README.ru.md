> [English](README.md) | **Русский**

# CogniTutor

Локальный open-source фреймворк для доказательного AI-обучения прямо внутри твоего AI-агента. Поддерживает любые предметы (`stem_math`, `higher_math`, `programming`, `philosophy`, `languages`, `universal`), несколько параллельных целей с изолированным прогрессом и нативное десктоп-окно с картой тем и встроенным 0-token тренажёром FSRS-карточек.

![CogniTutor Dashboard](docs/screenshot-dark.png)

Подробная архитектура — в [SPEC.md](SPEC.md), правила агента — в [AGENTS.md](AGENTS.md), компактная шпаргалка — в [docs/pedagogy_lite.md](docs/pedagogy_lite.md), полный справочник педагогики — в [docs/pedagogy_rules.md](docs/pedagogy_rules.md).

## Посмотреть за 5 секунд (1 команда)

Запусти демо-режим полностью в памяти (11 тем на 4 уровнях, 2 примера ошибок, 3 FSRS-карточки, переключатель `RU / EN`, тёмная и светлая темы) — файлы в `goals/` и `state/` не создаются и не изменяются:

```bash
python scripts/dashboard.py --demo
```

- **Windows (без чёрного окна консоли):** `python scripts/dashboard.pyw --demo` (или двойной клик по `scripts/dashboard.pyw`).
- **Без `pywebview` / headless:** автоматически открывается автономный офлайн HTML-снимок во временной папке ОС без traceback.

## Установка за 3 шага

### 1. Подготовь окружение

Зависимости лёгкие (без CUDA и тяжёлых ML-пакетов), версии зафиксированы в `requirements.txt`.

**Windows (PowerShell):**

```powershell
python scripts/setup.py
```

**macOS / Linux:**

```bash
python3 scripts/setup.py
```

Скрипт проверит Python 3.10+, создаст `.venv`, установит пакеты, подготовит `goals/`, `sources/`, `state/`, создаст стартовый `state/profile.json` (существующий профиль никогда не перезаписывается) и проверит работу трекера. Проверка без изменений: `--check-only`.

Ручная альтернатива:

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

### 2. Открой папку в своём AI-агенте

Запусти любой поддерживаемый агент из корня репозитория `cogni-tutor`.

### 3. Напиши первую цель

- *«Хочу подготовиться к экзамену по линейной алгебре к 15 июня — вот программа.»*
- *«Хочу выучить Python для бэкенда с нуля, занимаюсь по вечерам.»*
- *«Положил конспект в `sources/user/my_notes.pdf`, хочу учить тему и проверять себя по ней.»*
- Не знаешь, с чего начать? Просто напиши: *«привет, с чего начать?»*

Карту тем можно открыть в любой момент: `.venv\Scripts\python.exe scripts/dashboard.py` (Windows) / `.venv/bin/python scripts/dashboard.py` (macOS/Linux), либо `scripts/dashboard.pyw` на Windows для запуска без окна терминала.

## Поддерживаемые AI-агенты

| Агент / IDE | Точка входа |
|---|---|
| Claude Code | `CLAUDE.md` |
| Cursor | `.cursor/rules/cogni-tutor.mdc` |
| Antigravity | `AGENTS.md` |
| Gemini CLI | `GEMINI.md` |
| VS Code Copilot | `.github/copilot-instructions.md` |
| Codex (и OpenCode) | `AGENTS.md` |

Единый источник правил — `AGENTS.md`; остальные файлы лишь подключают его без дублирования.

## Как устроено обучение

- **Граф тем с зависимостями (DAG):** цель раскладывается на шаги — нельзя перепрыгнуть базу, пока не закрыты нужные основы.
- **Адаптивная поддержка:** новичкам — краткая модель и разобранные примеры с постепенным снятием подсказок; среднему уровню — сначала попытка и контрастный разбор; продвинутым — смешанные задачи без названия темы.
- **«Сырые мысли» и уверенность `1–3`:** перед ответом фиксируется логика выбора метода и уверенность (1 — сомневаюсь, 2 — средне, 3 — уверен). Уверенная ошибка сразу опровергается и возвращается на повтор через 7 дней.
- **Инструментальная проверка вместо счёта «в уме»:** математика проверяется через `sympy` (`scripts/math_check.py`), код — реальным запуском и тестами.
- **Шлюз мастерства (6 критериев):** субъективное «я понял» не засчитывается — тема закрывается только после отсроченной проверки (≥ 24 ч), серии/порога BKT, смешанного переноса, объяснения принципа, уверенности `3` и соблюдения требований формата.

## Экономия токенов и выбор модели

- **Компактные CLI-брифы:** агент читает короткие срезы через `tracker.py brief` и `context <node_id>`, а состояние обновляет одной командой `record-step` без чтения полных JSON-файлов.
- **0-token повторение карточек:** повторяй FSRS-карточки локально в десктоп-окне (вкладка **Карточки**, кнопка **Разобрать с ИИ** или клавиша `F`) или в консоли через `scripts/flashcards_cli.py`. Агенту передавай только карточки с оценкой `1` (Снова) или флагом `f`.
- **Выбор модели:** быстрые и дешёвые модели подходят для `diagnose`, `review`, `map-source` и типовой практики; сильные модели лучше оставлять для `goal-init` (проектирование графа), глубоких сессий `learn` и `mock-audit`.
- **Гигиена контекста:** отключай лишние MCP-серверы на время учёбы и делай `/clear` (новый чат) после каждой завершённой темы.

## Управление данными и приватность

Встроенные команды для безопасной работы с прогрессом (без ручной правки JSON):

```bash
# Бэкап state/ и goals/ (исключает *.bak, *.tmp, *.html; по умолчанию cognitutor-backup-YYYYMMDD-HHMMSS.zip)
.venv/bin/python scripts/tracker.py backup
.venv/bin/python scripts/tracker.py backup -o my-backup.zip

# Восстановление с защитой от zip-slip (--force предварительно делает страховочный бэкап)
.venv/bin/python scripts/tracker.py restore my-backup.zip
.venv/bin/python scripts/tracker.py restore my-backup.zip --force

# Безопасное удаление цели (без --yes — только предпросмотр; автоматически переключает active_goal)
.venv/bin/python scripts/tracker.py delete-goal <goal_id>
.venv/bin/python scripts/tracker.py delete-goal <goal_id> --yes
```

*(На Windows замени `.venv/bin/python` на `.venv\Scripts\python.exe`.)*

Через `.gitignore` из git исключены `goals/*`, `sources/user/*`, `sources/auto/*`, `state/profile.json`, `state/goals/*`, `state/*.html`, `cognitutor-backup-*.zip`, `*.pdf` и `.env`. Исходные файлы в `sources/user/` используются строго в режиме только чтение.

## Справочник Python-утилит

| Утилита | Назначение |
|---|---|
| `scripts/setup.py` | Кроссплатформенная настройка и проверка (`--check-only`, `--skip-install`, `--root`) |
| `scripts/dashboard.py` | Нативное десктоп-окно на `pywebview` (`--demo`, `--html`, `--open`, `--no-open`, `--goal`, `-o`) |
| `scripts/dashboard.pyw` | Тихий Windows-лаунчер через `pythonw.exe` (без окна консоли, пробрасывает все флаги) |
| `scripts/tracker.py` | CLI для `brief`, `context`, `record-step`, `add-card`, `review-card`, `goals`, `switch-goal`, `due`, `outer-fringe`, `validate-roadmap`, `backup`, `restore`, `delete-goal` |
| `scripts/flashcards_cli.py` | Офлайн-тренажёр FSRS в терминале (`--goal`, `--all-goals`, `--limit`, `--today`) |
| `scripts/ingest_pdf.py` | Конвертер PDF → Markdown + `.toc.md` в режиме чтения с очисткой колонтитулов и выгрузкой схем |
| `scripts/math_check.py` | Безопасная проверка через AST + SymPy (`eval`, `equiv`, `check-eq`, `solve-eq`) |

## Тесты

Запуск полного набора автотестов (stdlib `unittest`):

```bash
python -m unittest discover -s tests
```

## Лицензия

Распространяется под лицензией [MIT](LICENSE).
