# SPEC.md — Архитектура универсального AI-тьютора (CogniTutor)

## 1. Назначение
Локальный фреймворк скиллов, правил и лёгких Python-утилит для терминальных AI-агентов (Antigravity, Claude Code, Codex, OpenCode).
Позволяет:
1. Задать **большую учебную цель** (экзамен, поступление, освоение стека технологий, книги/курсы) и построить маршрут **от нуля к цели** в виде графа пререквизитов (DAG).
2. Подключать собственные PDF-материалы курсов, программы экзаменов и эталонные варианты.
3. Автоматически искать и верифицировать теорию для пустых узлов маршрута, если PDF ещё нет.
4. Вести обучение строго по доказательной методике из `docs/pedagogy_rules.md` с локальным трекингом прогресса, ошибок и интервальных повторений.

---

## 2. Структура репозитория

```text
cogni-tutor/
├── AGENTS.md                       # Главные инструкции агента (точка входа)
├── SPEC.md                         # Эта спецификация
├── trusted_sources.yaml            # Лестница доверия к источникам для автопоиска
├── docs/
│   ├── pedagogy_rules.md           # Операционные педагогические правила
│   └── research_base.docx          # Архивный отчёт Deep Research
├── skills/                         # Инструкции-скиллы (Markdown)
│   ├── goal-init/SKILL.md          # Построение roadmap.json от цели и эталонов
│   ├── map-source/SKILL.md         # Привязка PDF/конспектов к узлам и gap_report
│   ├── diagnose/SKILL.md           # Входная диагностика (пре-тест + CBM)
│   ├── learn/SKILL.md              # Обучение по узлу на внешней границе (outer fringe)
│   ├── review/SKILL.md             # Интервальные повторения (FSRS) и смешанные сеты
│   ├── fetch-source/SKILL.md       # Автопоиск и проверка теории для пустых узлов
│   └── mock-audit/SKILL.md         # Экзаменационные прогоны + аудит оформления
├── goals/
│   └── <goal_id>/                  # Например: math-exam
│       ├── goal_spec/              # Программа экзамена / спецификация цели (PDF/MD)
│       ├── benchmarks/             # Реальные варианты прошлых лет / эталонные задачи
│       ├── roadmap.json            # Граф узлов (DAG)
│       └── gap_report.md           # Покрытие узлов источниками + разрывы по формату
├── sources/
│   ├── user/                       # Конспекты пользователя (PDF + конвертированные MD + assets/)
│   └── auto/                       # Автоматически найденные и проверенные конспекты (.md)
├── state/
│   ├── profile.json                # Активная цель, default_desired_retention и реестр goals.<goal_id>
│   └── goals/
│       └── <goal_id>/              # Изолированное состояние каждой цели
│           ├── mastery.json        # Состояние каждого узла (BKT, FSRS, Mastery Gate)
│           ├── cards.json          # Атомарные карточки для FSRS
│           ├── errors.json         # Журнал ошибок (Reason taxonomy)
│           └── sessions/           # Краткие логи завершённых учебных сессий
└── scripts/                        # Python CLI-утилиты (добавляются на Этапах 2–3)
    ├── ingest_pdf.py               # PDF -> Markdown + LaTeX + PNG-рисунки
    ├── math_check.py               # Проверка математики через sympy
    └── tracker.py                  # Расчёт BKT, FSRS (через пакет fsrs) и outer fringe
```

---

## 3. Форматы данных (JSON-схемы)

### state/profile.json
- active_goal: string | null (например, "math-exam")
- default_desired_retention: number (по умолчанию 0.88)
- goals: object (ключ = goal_id), где значение содержит:
  - deadline: string | null (YYYY-MM-DD)
  - desired_retention: number (по умолчанию 0.88, никогда не выше 0.95)
  - why: string | null (опционально: личная цель/мотивация — зачем нужна эта цель)

### goals/<goal_id>/roadmap.json
- goal_id: string
- title: string
- domain: string (например, "stem_math", "programming", "theory_texts", "universal")
- format_constraints: array of strings (требования формата цели, например: "Счёт строго без калькулятора", "Полное логически последовательное письменное решение с обоснованиями", "Факты вне школьной программы допустимы только с письменным доказательством")
- nodes: array of objects, где каждый узел содержит:
  - id: string (например, "alg_quadratics")
  - title: string
  - tier: integer (0 — база, далее по нарастающей сложности)
  - prerequisites: array of node ids
  - exam_weight: "high" | "medium" | "low"
  - target_bloom: "remember" | "understand" | "apply" | "analyze" | "evaluate" | "create"
  - sources_user: array of file paths
  - sources_auto: array of file paths
  - benchmark_refs: array of strings (ссылки на задачи из benchmarks, например "VAR-1#5")

### state/goals/<goal_id>/mastery.json
- goal_id: string | null
- nodes: object (ключ = node_id), где значение содержит:
  - status: "locked" | "available" | "in_progress" | "provisional" | "mastered" | "needs_review"
  - level: "novice" | "intermediate" | "advanced"
  - bkt_p_mastery: number (0.0..1.0)
  - attempts_in_window: integer
  - consecutive_correct: integer
  - wheel_spinning: boolean
  - last_studied: string | null (YYYY-MM-DD)
  - next_review: string | null (YYYY-MM-DD)
  - gate: object с 6 boolean-флагами:
    - delayed_24h
    - serial_3_or_bkt
    - interleaved_transfer
    - solo_depth
    - cbm_c3
    - format_ok

### state/goals/<goal_id>/cards.json
- cards: array of objects, где карточка содержит:
  - id: string
  - node_id: string
  - type: "concept" | "cloze" | "contrast"
  - front: string
  - back: string
  - fsrs: object (поля планировщика FSRS: stability, difficulty, due, state, reps, lapses)

### state/goals/<goal_id>/errors.json
- errors: array of objects, где ошибка содержит:
  - id: string
  - date: string (YYYY-MM-DD)
  - node_id: string
  - type: "slip" | "lapse" | "rule" | "knowledge"
  - cbm_confidence: 1 | 2 | 3 | null
  - hypercorrection_due: string | null (YYYY-MM-DD)
  - what_happened: string
  - root_cause: string
  - fix_action: string
  - resolved: boolean

---

## 4. Лестница доверия к источникам (trusted_sources.yaml)
1. sources/user/ — файлы пользователя (высший приоритет, никогда не перезаписываются).
2. Доверенные открытые базы по домену (ФИПИ, архивы ДВИ МГУ, классические задачники и справочники; для IT — официальная документация и RFC).
3. Веб-поиск со сверкой минимум по 2 независимым источникам.
4. Память модели — только как временный резерв с явной пометкой status: unverified.

Любой математический пример или код в sources/auto/ обязан проходить верификацию через scripts/math_check.py / запуск кода (начиная с Этапа 3).

---

## 5. Поэтапная сборка
- Этап 1 (MVP без кода): структура папок, AGENTS.md, trusted_sources.yaml, скиллы goal-init, map-source, diagnose, learn, стартовые state/*.json.
- Этап 2 (Парсер PDF): scripts/ingest_pdf.py (PDF -> Markdown + LaTeX + PNG-рисунки в assets/ + очистка водяных знаков).
- Этап 3 (Память и верификация): scripts/tracker.py (пакет fsrs + BKT + outer_fringe) и scripts/math_check.py (sympy), скилл review.
- Этап 4 (Автопоиск и пробники): скиллы fetch-source и mock-audit.
- Этап 5 (Упаковка): скрипт-установщик под разные агенты и опциональный локальный дашборд.
