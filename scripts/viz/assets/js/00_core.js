/* 00_core.js — state, i18n, DOM helpers, js_api bridge, popovers, chrome & empty state */


  const SVG_NS = "http://www.w3.org/2000/svg";
  const STATUS_ORDER = ["mastered", "provisional", "in_progress", "available", "needs_review", "locked"];
  const GATE_KEYS = [
    "delayed_24h",
    "serial_3_or_bkt",
    "interleaved_transfer",
    "solo_depth",
    "cbm_c3",
    "format_ok"
  ];
  const RATING_CLASSES = { 1: "again", 2: "hard", 3: "good", 4: "easy" };
  const DAILY_CARD_LIMIT = 20;
  const POLL_INTERVAL_MS = 3000;
  const TOAST_AUTO_HIDE_MS = 8000;
  const NOTES_DEBOUNCE_MS = 700;
  const LANG_STORAGE_KEY = "cognitutor_lang";
  const THEME_STORAGE_KEY = "cognitutor_theme";

  const I18N = {
    ru: {
      pageTitle: "CogniTutor — Карта тем",
      windowControls: {
        close: "Закрыть",
        minimize: "Свернуть",
        maximize: "Развернуть / восстановить"
      },
      tabs: {
        today: "Сегодня",
        structure: "Структура",
        cards: "Карточки"
      },
      today: {
        examDaysLeft: "до экзамена {n} дн.",
        examToday: "экзамен сегодня",
        examPassed: "экзамен прошёл",
        setExamDate: "задать дату",
        examConfigTitle: "Параметры экзамена",
        examDateLabel: "Дата экзамена",
        dailyLimitLabel: "Дневной лимит",
        save: "Сохранить",
        clearDate: "Сбросить дату",
        modeNormal: "ШТАТНЫЙ",
        modeCatchUp: "ДОГОНЯЕМ",
        modeTriage: "ТРИАЖ К ЭКЗАМЕНУ",
        burden: "НАГРУЗКА: {val}/{limit}",
        newLimit: "НОВЫХ СЕГОДНЯ: ДО {n}",
        hwProgress: "HIGH WEIGHT: {done}/{total}",
        paceOnTrack: "ПРОГНОЗ: В ГРАФИКЕ",
        paceTight: "ПРОГНОЗ: НА ПРЕДЕЛЕ",
        paceBehind: "ПРОГНОЗ: ТЕМП НИЗКИЙ",
        card01Eyebrow: "01 · ПОВТОРЕНИЕ · 0 TOKENS",
        cardsCount: "{n} карт. · ~{min} мин",
        orderNormal: "Сначала пограничные карточки, чтобы остановить забывание.",
        orderCatchUp: "Режим догоняния: спасаем пограничные карточки (~80–89%) без выгорания.",
        orderTriage: "Триаж: максимум баллов по ключевым темам до экзамена.",
        startReview: "Начать повторение",
        allReviewedTitle: "На сегодня всё повторено",
        allReviewedSub: "Можно перейти к одной фокус-теме или отдохнуть.",
        pullForwardBadge: "ДОТЯГИВАНИЕ",
        card02Eyebrow: "02 · СЛЕДУЮЩИЙ ШАГ",
        card02RepairEyebrow: "02 · СРОЧНЫЙ РЕМОНТ",
        openInStructure: "Открыть в структуре",
        allMasteredTitle: "Все темы освоены",
        allMasteredSub: "Поддерживайте форму плановыми повторениями.",
        baseEff: "База (EFF): {pct}%",
        card03Eyebrow: "03 · СЕССИЯ С ИИ-АГЕНТОМ",
        flaggedSummary: "Карточек с флагом F: {n}",
        urgentSummary: "Срочных узлов (ремонт/повтор): {n}",
        nextLearnSummary: "Для изучения (/learn): {title}",
        copyHandoff: "Скопировать старт сессии",
        handoffCopied: "Промт для старта сессии скопирован",
        handoffHint: "Вставьте в новый чат."
      },
      statuses: {
        mastered: "Освоено",
        provisional: "На проверке",
        in_progress: "В работе",
        available: "Доступно",
        needs_review: "Повторить",
        locked: "Не начато"
      },
      levels: {
        novice: "Новичок",
        intermediate: "Средний",
        advanced: "Продвинутый"
      },
      weights: {
        high: "высокий вес",
        medium: "средний вес",
        low: "низкий вес"
      },
      highBadge: "HIGH",
      flagBadge: "FLAG",
      gates: {
        delayed_24h: "Повтор через 24 ч после сна",
        serial_3_or_bkt: "3 верных подряд или порог усвоения",
        interleaved_transfer: "Смешанный набор без названия темы",
        solo_depth: "Фейнман-проверка и поиск ошибки",
        cbm_c3: "Уверенность 3 на верных ответах",
        format_ok: "Соблюдён формат цели"
      },
      errorTypes: {
        slip: "Описка",
        lapse: "Провал памяти",
        rule: "Неверный метод",
        knowledge: "Пробел / модель"
      },
      cardStates: {
        new: "Новая",
        learning: "Изучение",
        review: "Повтор",
        relearning: "Переучивание"
      },
      ratings: {
        1: "Снова",
        2: "Трудно",
        3: "Хорошо",
        4: "Легко"
      },
      intervals: {
        today: "сегодня",
        days: "{n} дн"
      },
      topbar: {
        search: "Поиск",
        moreMenu: "Ещё действия",
        demoBadge: "DEMO",
        goalsSection: "Цели",
        goalParams: "Параметры цели",
        requirements: "Требования к формату",
        domain: "Домен",
        deadline: "Дедлайн",
        retention: "Удержание",
        cardsTotal: "Карточек",
        notSet: "не задан",
        daysShort: "дн.",
        overdue: "проср.",
        exitDemo: "Выйти из Demo",
        noGoals: "Целей пока нет"
      },
      menu: {
        refresh: "Обновить данные",
        obsidianExport: "Экспорт в Obsidian",
        obsidianFolder: "Сменить папку Obsidian",
        openErrors: "Открытые ошибки ({count})",
        toggleTheme: "Тема: {next}",
        themeLight: "светлая",
        themeDark: "тёмная",
        switchLang: "Язык: {next}"
      },
      statusbar: {
        offline: "OFFLINE · 0 TOKENS",
        nodesProgress: "{done}/{total} УЗЛОВ",
        dueCount: "НА СЕГОДНЯ: {count}",
        obsidian: "OBSIDIAN ↗",
        exporting: "ЭКСПОРТ…",
        syncAuto: "СИНК {time}",
        syncDemo: "DEMO",
        syncSnapshot: "СНИМОК {date}",
        syncError: "ОШИБКА СИНКА",
        lightTitle: "Переключить на светлую тему",
        darkTitle: "Переключить на тёмную тему",
        langTitle: "Переключить язык интерфейса"
      },
      canvas: {
        filters: "Фильтры",
        antiStupor: "С чего начать",
        antiStuporDone: "Все темы освоены",
        compassLabel: "Компас → {title}",
        searchPlaceholder: "Найти тему на карте…",
        highWeight: "Высокий вес",
        redFlag: "Красный флаг",
        flaggedF: "Флаг F",
        stale14d: "> 14 дн. без повтора",
        statusSection: "Статус",
        allStatuses: "Все статусы",
        resetFilters: "Сбросить фильтры",
        emptyNodes: "В этой цели пока нет тем.",
        zoomFit: "Вписать карту",
        zoomOut: "Уменьшить",
        zoomIn: "Увеличить"
      },
      obsidian: {
        done: "Экспортировано тем: {count}",
        hint: "Открой папку как Vault в Obsidian — граф и цвета настроены.",
        notRegistered: "Папка ещё не добавлена в Obsidian. Открой Obsidian → «Открыть папку как хранилище» → выбери её 1 раз, после чего кнопка заработает напрямую.",
        error: "Ошибка экспорта: {msg}",
        openApp: "Открыть в Obsidian",
        openFolder: "Папка",
        changeFolder: "Сменить",
        close: "Закрыть"
      },
      antiStuporReasons: {
        due_review: "нужно повторение или разбор",
        due_cards: "есть карточки к повторению",
        in_progress: "тема уже начата",
        ready_high_weight: "важная тема, база готова",
        ready_next: "база готова к старту",
        least_blocked: "меньше всего пробелов в базе"
      },
      redFlagReasons: {
        wheel_spinning: "Сработало стоп-правило пробуксовки — смени объяснение или проверь базу.",
        needs_review: "Узел требует повторной проверки.",
        remedial: "Срочный ремонт: критическое падение готовности или серия провалов.",
        leech_card: "Есть трудная карточка (6+ провалов памяти) — стоит переформулировать.",
        open_errors: "Две или более открытых ошибок.",
        high_confidence_error: "Есть открытая уверенная ошибка (C=3).",
        card_repeated_lapses: "Есть карточка с 2+ провалами памяти.",
        card_high_lapse_rate: "Высокая доля провалов по карточкам (≥ 35%)."
      },
      inspector: {
        tier: "УРОВЕНЬ {tier}",
        redFlag: "КРАСНЫЙ ФЛАГ",
        remedialBadge: "РЕМОНТ",
        readinessLine: "R: {r}% · Q20: {q20}% · БАЗА (EFF): {eff}%",
        close: "Закрыть",
        statusAria: "Статус узла",
        statusError: "Не удалось обновить статус.",
        compass: "Компас",
        compassActive: "Сбросить Компас",
        compassSteps: "МАРШРУТ КОМПАСА ({count})",
        compassReady: "База закрыта — можно начинать сразу.",
        focusStep: "1 посильный шаг: {reason}",
        why: "Зачем это нужно",
        base: "Рекомендуемая база ({count})",
        softHint: "Мягкая рекомендация: тему можно открыть сразу, но закрытая база сделает шаг проще.",
        mentalModel: "Ментальная модель",
        misconceptions: "Выявленные ловушки и заблуждения",
        sources: "Источники",
        pagePrefix: "стр. {page}",
        sourceOpened: "Открыто: {path}",
        sourceDemoHint: "В демо-режиме локальные файлы не открываются.",
        sourceError: "Не удалось открыть файл.",
        notes: "Мои заметки",
        notesPlaceholder: "Личные пометки, ловушки, ссылки…",
        notesSaving: "Сохранение…",
        notesSaved: "Сохранено ✓",
        notesError: "Ошибка сохранения",
        detailsToggle: "Шлюз мастерства ({done}/{total}) и детали",
        statBkt: "BKT",
        statStreak: "Серия",
        statLast: "Изучено",
        statNext: "Повтор",
        unlocks: "Открывает дальше",
        errors: "Ошибки узла ({count})",
        resolved: "закрыто",
        open: "открыто",
        benchmarks: "Эталоны",
        srcUser: "свой",
        srcAuto: "авто"
      },
      cardsTab: {
        sessionProgress: "{done} / {target}",
        dueRemaining: "Осталось: {count}",
        statsToggle: "Статистика",
        allCardsToggle: "Все карточки ({count})",
        staticNote: "Статический снимок (только чтение). Запусти scripts/dashboard.py для интерактивного повторения.",
        allDoneTitle: "Все карточки на сегодня повторены",
        noneDueTitle: "На сегодня карточек нет",
        capReachedTitle: "Дневной лимит ({cap}) выполнен",
        capReachedSub: "Осталось к повторению: {left}. Можно остановиться или продолжить.",
        continueBtn: "Продолжить (+{step})",
        aiReviewList: "Для разбора с ИИ (1/F): {ids}",
        showAnswer: "Показать ответ",
        flaggedBadge: "Флаг ИИ",
        flagToggle: "Разобрать с ИИ",
        flagActive: "Помечена для ИИ",
        keysHint: "1–4 оценка · F флаг · Space ответ",
        demoHint: "Демо: оценки живут в памяти сессии",
        feedbackSaved: "{label} → {due} (+{days} дн.)",
        feedbackSavedFallback: "Оценка сохранена",
        feedbackUndone: "Ответ отменён",
        undoBtn: "Отменить",
        fireCreditToast: "FIRe: {verb} {n} {topicWord} ({c} {cardWord})",
        firePenaltyToast: "FIRe: обновлена срочность для {n} {relWord}",
        calTitle: "Калибровка уверенности",
        calConfident: "Уверен",
        calUnsure: "Сомневаюсь",
        calGuessed: "Угадал",
        calFalseConf: "Ложных уверенностей: {n}",
        feedbackFlagged: "{id} помечена для ИИ (FSRS не изменён).",
        feedbackError: "Не удалось сохранить изменение.",
        cardUpdated: "Карточка обновлена.",
        cardDeleted: "Карточка удалена.",
        editTitle: "Редактировать",
        deleteTitle: "Удалить",
        confirmDelete: "Удалить эту карточку?",
        confirmYes: "Удалить",
        cancel: "Отмена",
        save: "Сохранить",
        front: "Вопрос",
        back: "Ответ",
        cardSaveError: "Заполни вопрос и ответ.",
        emptyCards: "Карточек для этой цели пока нет.",
        colNode: "Узел",
        colFront: "Вопрос",
        colBack: "Ответ",
        colState: "Статус",
        colDue: "Срок",
        colActions: "",
        copyCode: "Copy",
        copiedCode: "Copied",
        imageUnavailable: "Изображение недоступно",
        overdueBadge: "просрочено: {count}",
        forecastTitle: "Прогноз нагрузки на 7 дней",
        forecastTotal: "Всего: {count}",
        todayShort: "сег",
        activity7d: "За 7 дней",
        activity14d: "За 14 дней",
        activityCards: "{count} карт.",
        activityNodes: "тем: {studied} · осв.: {mastered}",
        redFlagLink: "Красный флаг: {count}"
      },
      duePopover: {
        title: "Очередь на сегодня",
        empty: "На сегодня ничего не запланировано.",
        misconception: "Заблуждение C={cbm}",
        node: "Узел · {status}",
        card: "Карточка · {type}"
      },
      errorsPopover: {
        title: "Ошибки цели",
        empty: "Журнал ошибок пуст."
      },
      palette: {
        title: "Командная палитра",
        placeholder: "Поиск узлов, карточек или команд…",
        sectionNodes: "УЗЛЫ",
        sectionCards: "КАРТОЧКИ",
        sectionActions: "ДЕЙСТВИЯ",
        empty: "Ничего не найдено.",
        dueBadge: "сегодня",
        kindError: "ошибка",
        footerHint: "↑↓ навигация  ↵ открыть  esc закрыть",
        actAntiStupor: "С чего начать (Анти-ступор)",
        actObsidian: "Экспорт в Obsidian",
        actObsidianFolder: "Сменить папку Obsidian",
        actResetFilters: "Сбросить фильтры карты",
        actRefresh: "Обновить данные",
        actTheme: "Переключить тему",
        actLang: "Сменить язык (RU / EN)",
        actTabStructure: "Открыть: Структура",
        actTabCards: "Открыть: Карточки",
        actTabToday: "Открыть: Сегодня",
        actCopyHandoff: "Скопировать старт сессии"
      },
      emptyState: {
        title: "CogniTutor",
        subtitle: "Локальный офлайн-репетитор с графом тем и 0-token FSRS-тренажёром.",
        step1Title: "Открой репозиторий в своём ИИ-агенте",
        step1Desc: "Cursor, Claude Code, Gemini CLI, VS Code Copilot, Antigravity или Codex.",
        step2Title: "Напиши первую учебную цель",
        step2Desc: "Или попроси собрать «Живую карту» из 3–5 текущих тем:",
        promptExample: "Привет, создай учебную цель: <что изучить> (или Живую карту из 3–5 тем)",
        step3Title: "Карта появится автоматически",
        step3Desc: "Окно следит за state/ и goals/ локально — без сети и ключей.",
        copy: "Копировать",
        copied: "Скопировано",
        openDemo: "Открыть Demo",
        demoCmd: "python scripts/dashboard.py --demo",
        profileMissing: "state/profile.json ещё не создан — это нормально для первого запуска."
      }
    },
    en: {
      pageTitle: "CogniTutor — Topic Map",
      windowControls: {
        close: "Close",
        minimize: "Minimize",
        maximize: "Maximize / Restore"
      },
      tabs: {
        today: "Today",
        structure: "Structure",
        cards: "Cards"
      },
      today: {
        examDaysLeft: "exam in {n}d",
        examToday: "exam today",
        examPassed: "exam passed",
        setExamDate: "set date",
        examConfigTitle: "Exam settings",
        examDateLabel: "Exam date",
        dailyLimitLabel: "Daily limit",
        save: "Save",
        clearDate: "Clear date",
        modeNormal: "NORMAL",
        modeCatchUp: "CATCH-UP",
        modeTriage: "EXAM TRIAGE",
        burden: "LOAD: {val}/{limit}",
        newLimit: "NEW TODAY: UP TO {n}",
        hwProgress: "HIGH WEIGHT: {done}/{total}",
        paceOnTrack: "PACE: ON TRACK",
        paceTight: "PACE: TIGHT",
        paceBehind: "PACE: BEHIND",
        card01Eyebrow: "01 · REVIEW · 0 TOKENS",
        cardsCount: "{n} cards · ~{min} min",
        orderNormal: "Borderline cards first to prevent forgetting.",
        orderCatchUp: "Catch-up mode: rescue borderline cards (~80–89%) without burnout.",
        orderTriage: "Exam triage: maximize expected exam score on high-weight topics.",
        startReview: "Start review",
        allReviewedTitle: "All caught up for today",
        allReviewedSub: "Move to one focus topic or wrap up for the day.",
        pullForwardBadge: "PULL-FORWARD",
        card02Eyebrow: "02 · NEXT STEP",
        card02RepairEyebrow: "02 · URGENT REPAIR",
        openInStructure: "Open in structure",
        allMasteredTitle: "All topics mastered",
        allMasteredSub: "Maintain mastery with scheduled reviews.",
        baseEff: "Base (EFF): {pct}%",
        card03Eyebrow: "03 · AI TUTOR SESSION",
        flaggedSummary: "Flagged cards (F): {n}",
        urgentSummary: "Urgent nodes (review/repair): {n}",
        nextLearnSummary: "Next to learn (/learn): {title}",
        copyHandoff: "Copy session starter",
        handoffCopied: "Session starter prompt copied",
        handoffHint: "Paste into a new chat."
      },
      statuses: {
        mastered: "Mastered",
        provisional: "Provisional",
        in_progress: "In progress",
        available: "Available",
        needs_review: "Needs review",
        locked: "Not started"
      },
      levels: {
        novice: "Novice",
        intermediate: "Intermediate",
        advanced: "Advanced"
      },
      weights: {
        high: "high weight",
        medium: "medium weight",
        low: "low weight"
      },
      highBadge: "HIGH",
      flagBadge: "FLAG",
      gates: {
        delayed_24h: "Delayed check 24h after sleep",
        serial_3_or_bkt: "3-streak or mastery threshold",
        interleaved_transfer: "Unlabelled interleaved set",
        solo_depth: "Feynman check & error spotting",
        cbm_c3: "Confidence 3 on correct answers",
        format_ok: "Follows goal format rules"
      },
      errorTypes: {
        slip: "Slip",
        lapse: "Memory lapse",
        rule: "Wrong method",
        knowledge: "Gap / model"
      },
      cardStates: {
        new: "New",
        learning: "Learning",
        review: "Review",
        relearning: "Relearning"
      },
      ratings: {
        1: "Again",
        2: "Hard",
        3: "Good",
        4: "Easy"
      },
      intervals: {
        today: "today",
        days: "{n} d"
      },
      topbar: {
        search: "Search",
        moreMenu: "More actions",
        demoBadge: "DEMO",
        goalsSection: "Goals",
        goalParams: "Goal settings",
        requirements: "Format requirements",
        domain: "Domain",
        deadline: "Deadline",
        retention: "Retention",
        cardsTotal: "Cards",
        notSet: "not set",
        daysShort: "d",
        overdue: "overdue",
        exitDemo: "Exit Demo",
        noGoals: "No goals yet"
      },
      menu: {
        refresh: "Refresh data",
        obsidianExport: "Export to Obsidian",
        obsidianFolder: "Change Obsidian folder",
        openErrors: "Open errors ({count})",
        toggleTheme: "Theme: {next}",
        themeLight: "light",
        themeDark: "dark",
        switchLang: "Language: {next}"
      },
      statusbar: {
        offline: "OFFLINE · 0 TOKENS",
        nodesProgress: "{done}/{total} NODES",
        dueCount: "DUE: {count}",
        obsidian: "OBSIDIAN ↗",
        exporting: "EXPORTING…",
        syncAuto: "SYNC {time}",
        syncDemo: "DEMO",
        syncSnapshot: "SNAPSHOT {date}",
        syncError: "SYNC ERROR",
        lightTitle: "Switch to light theme",
        darkTitle: "Switch to dark theme",
        langTitle: "Switch interface language"
      },
      canvas: {
        filters: "Filters",
        antiStupor: "Where to start",
        antiStuporDone: "All topics mastered",
        compassLabel: "Compass → {title}",
        searchPlaceholder: "Find topic on map…",
        highWeight: "High weight",
        redFlag: "Red flag",
        flaggedF: "Flagged F",
        stale14d: "> 14d stale",
        statusSection: "Status",
        allStatuses: "All statuses",
        resetFilters: "Reset filters",
        emptyNodes: "This goal has no topics yet.",
        zoomFit: "Fit map",
        zoomOut: "Zoom out",
        zoomIn: "Zoom in"
      },
      obsidian: {
        done: "Exported {count} topics",
        hint: "Open folder as a Vault in Obsidian — graph view and colors are ready.",
        notRegistered: "Folder is not registered in Obsidian yet. Open Obsidian → \"Open folder as vault\" → select it once, then this button opens it directly.",
        error: "Export failed: {msg}",
        openApp: "Open in Obsidian",
        openFolder: "Folder",
        changeFolder: "Change",
        close: "Close"
      },
      antiStuporReasons: {
        due_review: "review or error follow-up due",
        due_cards: "flashcards due today",
        in_progress: "already in progress",
        ready_high_weight: "high-weight topic, base ready",
        ready_next: "base ready to start",
        least_blocked: "fewest missing prerequisites"
      },
      redFlagReasons: {
        wheel_spinning: "Wheel-spinning guard triggered — change explanation or revisit base.",
        needs_review: "Topic needs review.",
        remedial: "Urgent repair: critical readiness drop or repeated failures.",
        leech_card: "Contains a leech card (6+ memory lapses) — consider rephrasing.",
        open_errors: "Two or more open errors.",
        high_confidence_error: "Contains an open high-confidence error (C=3).",
        card_repeated_lapses: "At least one card has 2+ memory lapses.",
        card_high_lapse_rate: "High card lapse rate on this topic (≥ 35%)."
      },
      inspector: {
        tier: "TIER {tier}",
        redFlag: "RED FLAG",
        remedialBadge: "REPAIR",
        readinessLine: "R: {r}% · Q20: {q20}% · BASE (EFF): {eff}%",
        close: "Close",
        statusAria: "Topic status",
        statusError: "Could not update status.",
        compass: "Compass",
        compassActive: "Clear Compass",
        compassSteps: "COMPASS ROUTE ({count})",
        compassReady: "All prerequisites mastered — ready now.",
        focusStep: "Next manageable step: {reason}",
        why: "Why this matters",
        base: "Recommended base ({count})",
        softHint: "Soft recommendation: you can start anytime, though closing unmastered base topics helps.",
        mentalModel: "Mental model",
        misconceptions: "Known pitfalls & misconceptions",
        sources: "Sources",
        pagePrefix: "p. {page}",
        sourceOpened: "Opened: {path}",
        sourceDemoHint: "Local files are disabled in demo mode.",
        sourceError: "Could not open file.",
        notes: "My notes",
        notesPlaceholder: "Personal notes, pitfalls, hints…",
        notesSaving: "Saving…",
        notesSaved: "Saved ✓",
        notesError: "Save failed",
        detailsToggle: "Mastery gate ({done}/{total}) & details",
        statBkt: "BKT",
        statStreak: "Streak",
        statLast: "Studied",
        statNext: "Review",
        unlocks: "Unlocks next",
        errors: "Node errors ({count})",
        resolved: "resolved",
        open: "open",
        benchmarks: "Benchmarks",
        srcUser: "user",
        srcAuto: "auto"
      },
      cardsTab: {
        sessionProgress: "{done} / {target}",
        dueRemaining: "Remaining: {count}",
        statsToggle: "Stats",
        allCardsToggle: "All cards ({count})",
        staticNote: "Static snapshot (read-only). Run scripts/dashboard.py for interactive reviews.",
        allDoneTitle: "All due cards for today are done",
        noneDueTitle: "No cards due today",
        capReachedTitle: "Daily cap ({cap}) reached",
        capReachedSub: "Remaining due: {left}. Stop here or continue.",
        continueBtn: "Continue (+{step})",
        aiReviewList: "Flagged for AI tutor (1/F): {ids}",
        showAnswer: "Show answer",
        flaggedBadge: "Flagged",
        flagToggle: "Flag for tutor",
        flagActive: "Flagged for tutor",
        keysHint: "1–4 rate · F flag · Space reveal",
        demoHint: "Demo: ratings stay in session memory",
        feedbackSaved: "{label} → {due} (+{days} d)",
        feedbackSavedFallback: "Rating saved",
        feedbackUndone: "Review undone",
        undoBtn: "Undo",
        fireCreditToast: "FIRe: credited {n} base {topicWord} ({c} {cardWord})",
        firePenaltyToast: "FIRe: updated urgency for {n} related {topicWord}",
        calTitle: "Confidence calibration",
        calConfident: "Confident",
        calUnsure: "Unsure",
        calGuessed: "Guessed",
        calFalseConf: "False confidences: {n}",
        feedbackFlagged: "{id} flagged for tutor (FSRS unchanged).",
        feedbackError: "Could not save change.",
        cardUpdated: "Card updated.",
        cardDeleted: "Card deleted.",
        editTitle: "Edit",
        deleteTitle: "Delete",
        confirmDelete: "Delete this card?",
        confirmYes: "Delete",
        cancel: "Cancel",
        save: "Save",
        front: "Question",
        back: "Answer",
        cardSaveError: "Fill in both question and answer.",
        emptyCards: "No cards for this goal yet.",
        colNode: "Node",
        colFront: "Front",
        colBack: "Back",
        colState: "State",
        colDue: "Due",
        colActions: "",
        copyCode: "Copy",
        copiedCode: "Copied",
        imageUnavailable: "Image unavailable",
        overdueBadge: "overdue: {count}",
        forecastTitle: "7-day workload forecast",
        forecastTotal: "Total: {count}",
        todayShort: "tdy",
        activity7d: "Last 7 days",
        activity14d: "Last 14 days",
        activityCards: "{count} cards",
        activityNodes: "studied: {studied} · mast.: {mastered}",
        redFlagLink: "Red flag: {count}"
      },
      duePopover: {
        title: "Due today",
        empty: "Nothing due today.",
        misconception: "Misconception C={cbm}",
        node: "Node · {status}",
        card: "Card · {type}"
      },
      errorsPopover: {
        title: "Goal errors",
        empty: "The error log is empty."
      },
      palette: {
        title: "Command palette",
        placeholder: "Search nodes, cards, or actions…",
        sectionNodes: "NODES",
        sectionCards: "CARDS",
        sectionActions: "ACTIONS",
        empty: "No matches found.",
        dueBadge: "due",
        kindError: "error",
        footerHint: "↑↓ navigate  ↵ open  esc close",
        actAntiStupor: "Where to start (Anti-stupor)",
        actObsidian: "Export to Obsidian",
        actObsidianFolder: "Change Obsidian folder",
        actResetFilters: "Reset map filters",
        actRefresh: "Refresh data",
        actTheme: "Toggle theme",
        actLang: "Switch language (RU / EN)",
        actTabStructure: "Open: Structure",
        actTabCards: "Open: Cards",
        actTabToday: "Open: Today",
        actCopyHandoff: "Copy session starter"
      },
      emptyState: {
        title: "CogniTutor",
        subtitle: "Local offline AI tutor with a soft topic map and 0-token FSRS trainer.",
        step1Title: "Open this folder in your AI agent",
        step1Desc: "Cursor, Claude Code, Gemini CLI, VS Code Copilot, Antigravity, or Codex.",
        step2Title: "Send your first learning goal",
        step2Desc: "Or start a Live Map with 3–5 current topics:",
        promptExample: "Hi, create a learning goal: <what to learn> (or a Live Map of 3–5 topics)",
        step3Title: "The map updates automatically",
        step3Desc: "Watches local state/ and goals/ with zero external requests.",
        copy: "Copy",
        copied: "Copied",
        openDemo: "Open Demo",
        demoCmd: "python scripts/dashboard.py --demo",
        profileMissing: "state/profile.json does not exist yet — expected on first launch."
      }
    }
  };

  let payload = JSON.parse(document.getElementById("cogni-data").textContent);
  let lastStateStamp = payload.state_stamp || null;
  let isRefreshing = false;
  let cardBusy = false;
  let lastSyncLabel = "";
  let syncError = "";
  let pollTimerId = null;
  let toastTimerId = null;
  let notesSaveTimer = null;
  let notesIndicatorTimer = null;
  let commandPalette = null;
  let activePopoverEl = null;

  function safeStorageGet(key) {
    try { return window.localStorage ? window.localStorage.getItem(key) : null; } catch (_err) { return null; }
  }
  function safeStorageSet(key, value) {
    try { if (window.localStorage) window.localStorage.setItem(key, value); } catch (_err) {}
  }

  function payloadHasCyrillic(data) {
    const re = /[А-Яа-яЁё]/;
    const goals = data && Array.isArray(data.goals) ? data.goals : [];
    for (let i = 0; i < goals.length; i += 1) {
      const g = goals[i];
      if (!g) continue;
      if (re.test(String(g.title || "")) || re.test(String(g.why || ""))) return true;
      if ((g.nodes || []).some(function (n) { return n && re.test(String(n.title || "")); })) return true;
      if ((g.cards || []).some(function (c) { return c && re.test(String(c.front || "")); })) return true;
    }
    return false;
  }

  function detectInitialLang() {
    const saved = safeStorageGet(LANG_STORAGE_KEY);
    if (saved === "ru" || saved === "en") return saved;
    if (payloadHasCyrillic(payload)) return "ru";
    const nav = window.navigator;
    if (nav) {
      const list = Array.isArray(nav.languages) && nav.languages.length ? nav.languages : (nav.language ? [nav.language] : []);
      if (list.some(function (loc) { return /^ru\b/i.test(String(loc || "")); })) return "ru";
    }
    return "en";
  }

  function detectInitialTheme() {
    const saved = safeStorageGet(THEME_STORAGE_KEY);
    return (saved === "light" || saved === "dark") ? saved : "dark";
  }

  const state = {
    goalId: payload.selected_goal,
    activeTab: "today",
    selectedNodeId: null,
    statusFilter: "all",
    highWeightOnly: false,
    redFlagOnly: false,
    flaggedOnly: false,
    stale14dOnly: false,
    search: "",
    compassTargetId: null,
    antiStuporFocusNodeId: null,
    antiStuporDoneFlash: false,
    theme: detectInitialTheme(),
    lang: detectInitialLang(),
    panX: 0,
    panY: 0,
    zoom: 1,
    hasManualView: false,
    popover: null, // null | "goal" | "more" | "filters" | "due" | "errors"
    inspectorDetailsOpen: false,
    notesNodeId: null,
    notesDraft: "",
    notesServerValue: "",
    notesDirty: false,
    notesStatus: "", // "" | "saving" | "saved" | "error"
    statusBusy: false,
    statusError: "",
    sourceFeedback: "",
    sourceFeedbackError: false,
    obsidianBusy: false,
    obsidianToast: null,
    infoToast: null,
    cardsStatsOpen: false,
    cardsTableOpen: false,
    editingCardId: null,
    editCardFront: "",
    editCardBack: "",
    editCardError: "",
    confirmDeleteCardId: null,
    highlightedCardId: null,
    highlightedErrorId: null,
    cardSessions: {}
  };


  function getDict() {
    return Object.prototype.hasOwnProperty.call(I18N, state.lang) ? I18N[state.lang] : I18N.en;
  }

  function t(path, vars) {
    const parts = path.split(".");
    let cur = getDict();
    for (let i = 0; i < parts.length; i += 1) {
      if (cur && typeof cur === "object" && Object.prototype.hasOwnProperty.call(cur, parts[i])) cur = cur[parts[i]];
      else { cur = undefined; break; }
    }
    if (typeof cur !== "string") {
      cur = I18N.en;
      for (let i = 0; i < parts.length; i += 1) {
        if (cur && typeof cur === "object" && Object.prototype.hasOwnProperty.call(cur, parts[i])) cur = cur[parts[i]];
        else return path;
      }
      if (typeof cur !== "string") return path;
    }
    if (!vars) return cur;
    return cur.replace(/\{([A-Za-z0-9_]+)\}/g, function (_m, key) {
      return Object.prototype.hasOwnProperty.call(vars, key) ? String(vars[key]) : "";
    });
  }

  function ownGet(map, key, fb) {
    return Object.prototype.hasOwnProperty.call(map, key) ? map[key] : fb;
  }

  function statusLabel(st) { return ownGet(getDict().statuses, st, st); }

  function weightLabel(w) { return ownGet(getDict().weights, w, w); }

  function errorTypeLabel(et) { return ownGet(getDict().errorTypes, et, et || "—"); }

  function cardStateLabel(cs) { return ownGet(getDict().cardStates, cs, cs || "new"); }

  function ratingLabel(val) { return ownGet(getDict().ratings, String(val), String(val)); }

  function tierCode(num) { return num < 10 ? "0" + num : String(num); }

  function statusColorVar(status) {
    if (status === "mastered") return "var(--status-mastered)";
    if (status === "provisional") return "var(--status-priority)";
    if (status === "in_progress") return "var(--status-progress)";
    if (status === "needs_review") return "var(--status-danger)";
    if (status === "available") return "var(--text-primary)";
    return "var(--status-idle)";
  }

  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const key of Object.keys(attrs)) {
        if (key === "className") node.className = attrs[key];
        else if (key.startsWith("on") && typeof attrs[key] === "function") node.addEventListener(key.slice(2).toLowerCase(), attrs[key]);
        else if (attrs[key] !== null && attrs[key] !== undefined) node.setAttribute(key, String(attrs[key]));
      }
    }
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function svgEl(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const key of Object.keys(attrs)) {
        if (attrs[key] !== null && attrs[key] !== undefined) node.setAttribute(key, String(attrs[key]));
      }
    }
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function makeIcon(kind, cls) {
    const svg = svgEl("svg", {
      class: cls ? "icon-svg " + cls : "icon-svg",
      viewBox: "0 0 16 16",
      fill: "none",
      stroke: "currentColor",
      "stroke-width": 1.5,
      "stroke-linecap": "round",
      "stroke-linejoin": "round"
    });
    if (kind === "chevron-down") svg.appendChild(svgEl("path", { d: "M4 6l4 4 4-4" }));
    else if (kind === "chevron-right") svg.appendChild(svgEl("path", { d: "M6 4l4 4-4 4" }));
    else if (kind === "search") { svg.appendChild(svgEl("circle", { cx: 7, cy: 7, r: 4 })); svg.appendChild(svgEl("path", { d: "M10.2 10.2L13.5 13.5" })); }
    else if (kind === "more") { svg.appendChild(svgEl("circle", { cx: 3.5, cy: 8, r: 1, fill: "currentColor", stroke: "none" })); svg.appendChild(svgEl("circle", { cx: 8, cy: 8, r: 1, fill: "currentColor", stroke: "none" })); svg.appendChild(svgEl("circle", { cx: 12.5, cy: 8, r: 1, fill: "currentColor", stroke: "none" })); }
    else if (kind === "close") svg.appendChild(svgEl("path", { d: "M4 4l8 8M12 4l-8 8" }));
    else if (kind === "filter") svg.appendChild(svgEl("path", { d: "M2.5 4h11M4.5 8h7M6.5 12h3" }));
    else if (kind === "compass") { svg.appendChild(svgEl("circle", { cx: 8, cy: 8, r: 5.5 })); svg.appendChild(svgEl("path", { d: "M10.5 5.5L9 9l-3.5 1.5L7 7l3.5-1.5z" })); }
    else if (kind === "doc") { svg.appendChild(svgEl("path", { d: "M4 2.5h5.5L12 5v8.5H4z" })); svg.appendChild(svgEl("path", { d: "M9.5 2.5V5H12" })); }
    else if (kind === "edit") svg.appendChild(svgEl("path", { d: "M11.2 2.8l2 2L5.5 12.5l-2.5.5.5-2.5 7.7-7.7z" }));
    else if (kind === "trash") { svg.appendChild(svgEl("path", { d: "M3 4.5h10M6 4.5V3h4v1.5M4.5 4.5l.6 8.5h5.8l.6-8.5" })); }
    else if (kind === "flag") svg.appendChild(svgEl("path", { d: "M3.5 13.5V2.5M3.5 3h8l-1.6 2.8 1.6 2.7h-8" }));
    else if (kind === "check") svg.appendChild(svgEl("path", { d: "M3.2 8.2l3 3 6.6-6.6" }));
    else if (kind === "theme") { svg.appendChild(svgEl("circle", { cx: 8, cy: 8, r: 5.2 })); svg.appendChild(svgEl("path", { d: "M8 2.8a5.2 5.2 0 0 1 0 10.4z", fill: "currentColor", stroke: "none" })); }
    return svg;
  }

  function makeTrafficIcon(kind) {
    const svg = svgEl("svg", { viewBox: "0 0 8 8", fill: "none", stroke: "currentColor", "stroke-width": 1.3, "stroke-linecap": "round" });
    if (kind === "close") svg.appendChild(svgEl("path", { d: "M1.7 1.7L6.3 6.3M6.3 1.7L1.7 6.3" }));
    else if (kind === "minimize") svg.appendChild(svgEl("path", { d: "M1.4 4H6.6" }));
    else svg.appendChild(svgEl("path", { d: "M4 1.4V6.6M1.4 4H6.6" }));
    return svg;
  }

  function getDesktopApi() {
    return (window.pywebview && window.pywebview.api) ? window.pywebview.api : null;
  }

  function isDesktopRuntime() { return Boolean(getDesktopApi() || payload.desktop_mode); }

  function isFramelessRuntime() { return Boolean(isDesktopRuntime() && payload.frameless); }

  function syncDocumentPrefs() {
    document.documentElement.setAttribute("data-theme", state.theme);
    document.documentElement.setAttribute("lang", state.lang);
    document.title = t("pageTitle");
    if (isDesktopRuntime()) document.documentElement.setAttribute("data-desktop", "true");
    else document.documentElement.removeAttribute("data-desktop");
    if (isFramelessRuntime()) document.documentElement.setAttribute("data-frameless", "true");
    else document.documentElement.removeAttribute("data-frameless");
  }

  function setLang(nextLang) {
    if (nextLang !== "ru" && nextLang !== "en") return;
    state.lang = nextLang;
    safeStorageSet(LANG_STORAGE_KEY, nextLang);
    syncDocumentPrefs();
    render();
  }

  function setTheme(nextTheme) {
    if (nextTheme !== "light" && nextTheme !== "dark") return;
    state.theme = nextTheme;
    safeStorageSet(THEME_STORAGE_KEY, nextTheme);
    syncDocumentPrefs();
    render();
  }

  function callWindowAction(methodName, arg) {
    const api = getDesktopApi();
    if (!api || typeof api[methodName] !== "function") return;
    try {
      const p = arg === undefined ? api[methodName]() : api[methodName](arg);
      if (p && typeof p.catch === "function") p.catch(function () {});
    } catch (_err) {}
  }

  function getActiveGoal() {
    if (!payload.goals || !payload.goals.length) return null;
    return payload.goals.find(function (g) { return g.goal_id === state.goalId; }) || payload.goals[0];
  }

  function hasActiveFilters() {
    return Boolean(
      state.statusFilter !== "all" ||
      state.highWeightOnly ||
      state.redFlagOnly ||
      state.flaggedOnly ||
      state.stale14dOnly ||
      state.search.trim()
    );
  }

  function resetAllFilters() {
    state.statusFilter = "all";
    state.highWeightOnly = false;
    state.redFlagOnly = false;
    state.flaggedOnly = false;
    state.stale14dOnly = false;
    state.search = "";
  }

  function isEditingUi() {
    const active = document.activeElement;
    const typingNotes = Boolean(active && active.id === "node-notes-input");
    return Boolean(
      typingNotes ||
      state.notesStatus === "saving" ||
      state.editingCardId ||
      state.confirmDeleteCardId ||
      state.popover ||
      (commandPalette && commandPalette.isOpen())
    );
  }

  function isEditableTarget(target) {
    if (!target || typeof target !== "object") return false;
    const tag = String(target.tagName || "").toUpperCase();
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(target.isContentEditable);
  }

  function renderRichBlock(container, text, goal) {
    const api = getDesktopApi();
    const inlineAssets = goal && goal.inline_assets && typeof goal.inline_assets === "object" ? goal.inline_assets : {};
    const resolveAsset = api && goal && typeof api.read_local_asset === "function"
      ? function (relPath) {
        return api.read_local_asset(goal.goal_id, relPath).then(function (res) {
          return res && res.data_uri ? res.data_uri : null;
        });
      }
      : null;
    renderRichContent(container, text, {
      inlineAssets: inlineAssets,
      resolveAsset: resolveAsset,
      copyLabel: t("cardsTab.copyCode"),
      copiedLabel: t("cardsTab.copiedCode"),
      imageUnavailableLabel: t("cardsTab.imageUnavailable")
    });
  }

  function clearToastTimer() {
    if (toastTimerId !== null) {
      window.clearTimeout(toastTimerId);
      toastTimerId = null;
    }
  }

  function scheduleToastAutoHide() {
    clearToastTimer();
    const toast = state.obsidianToast;
    if (toast && (!toast.ok || toast.unregisteredHint)) return;
    if (!toast && !state.infoToast) return;
    const hideMs = toast ? TOAST_AUTO_HIDE_MS : (state.infoToast && state.infoToast.durationMs ? state.infoToast.durationMs : 4000);
    toastTimerId = window.setTimeout(function () {
      state.obsidianToast = null;
      state.infoToast = null;
      toastTimerId = null;
      renderToastSlot();
    }, hideMs);
  }

  function showInfoToast(message, hint, durationMs) {
    state.obsidianToast = null;
    state.infoToast = { message: String(message || ""), hint: String(hint || ""), durationMs: Number(durationMs || 4000) };
    renderToastSlot();
    scheduleToastAutoHide();
  }

  function ruPlural(n, one, few, many) {
    const abs = Math.abs(Number(n || 0)) % 100;
    const mod10 = abs % 10;
    if (abs >= 11 && abs <= 19) return many;
    if (mod10 === 1) return one;
    if (mod10 >= 2 && mod10 <= 4) return few;
    return many;
  }

  function formatFireToastMessage(fireSummary) {
    if (!fireSummary || Number(fireSummary.total_affected_cards || 0) < 1) return "";
    const creditNodes = Number(fireSummary.down_credit_nodes || 0);
    const creditCards = Number(fireSummary.down_credit_cards || 0);
    const penaltyNodes = Number(fireSummary.up_penalty_nodes || 0) + Number(fireSummary.down_diagnostic_nodes || 0);
    if (creditCards > 0 && creditNodes > 0) {
      if (state.lang === "ru") {
        const verb = ruPlural(creditNodes, "зачтена", "зачтено", "зачтено");
        const topicWord = ruPlural(creditNodes, "базовая тема", "базовых темы", "базовых тем");
        const cardWord = ruPlural(creditCards, "карточка", "карточки", "карточек");
        return t("cardsTab.fireCreditToast", { verb: verb, n: creditNodes, topicWord: topicWord, c: creditCards, cardWord: cardWord });
      }
      return t("cardsTab.fireCreditToast", {
        n: creditNodes,
        topicWord: creditNodes === 1 ? "topic" : "topics",
        c: creditCards,
        cardWord: creditCards === 1 ? "card" : "cards"
      });
    }
    if (penaltyNodes > 0) {
      if (state.lang === "ru") {
        const relWord = ruPlural(penaltyNodes, "связанной темы", "связанных тем", "связанных тем");
        return t("cardsTab.firePenaltyToast", { n: penaltyNodes, relWord: relWord });
      }
      return t("cardsTab.firePenaltyToast", {
        n: penaltyNodes,
        topicWord: penaltyNodes === 1 ? "topic" : "topics"
      });
    }
    return "";
  }

  function setObsidianToast(nextToast) {
    state.obsidianToast = nextToast;
    renderToastSlot();
    scheduleToastAutoHide();
  }

  function formatClockNow() {
    const d = new Date();
    return [d.getHours(), d.getMinutes(), d.getSeconds()].map(function (v) { return String(v).padStart(2, "0"); }).join(":");
  }

  function applyLivePayload(nextPayload) {
    if (!nextPayload || typeof nextPayload !== "object") return;
    payload = nextPayload;
    lastStateStamp = payload.state_stamp || lastStateStamp;
    lastSyncLabel = formatClockNow();
    syncError = "";

    const goals = Array.isArray(payload.goals) ? payload.goals : [];
    const keepGoal = goals.find(function (g) { return g.goal_id === state.goalId; });
    state.goalId = keepGoal ? keepGoal.goal_id : (payload.selected_goal || (goals.length ? goals[0].goal_id : null));
    const activeGoal = getActiveGoal();
    if (!activeGoal || !activeGoal.nodes.some(function (n) { return n.id === state.selectedNodeId; })) {
      state.selectedNodeId = null;
    }
    if (!activeGoal || !activeGoal.nodes.some(function (n) { return n.id === state.compassTargetId; })) {
      state.compassTargetId = null;
    }
    if (!activeGoal || !activeGoal.nodes.some(function (n) { return n.id === state.antiStuporFocusNodeId; })) {
      state.antiStuporFocusNodeId = null;
    }
    if (activeGoal) {
      ensureCardSession(activeGoal);
      if (state.selectedNodeId) {
        const node = activeGoal.nodes.find(function (n) { return n.id === state.selectedNodeId; });
        const serverNotes = node ? (node.notes || "") : "";
        if (state.notesNodeId !== state.selectedNodeId) {
          state.notesNodeId = state.selectedNodeId;
          state.notesDraft = serverNotes;
          state.notesServerValue = serverNotes;
          state.notesDirty = false;
          state.notesStatus = "";
        } else if (!state.notesDirty) {
          state.notesDraft = serverNotes;
          state.notesServerValue = serverNotes;
        }
      }
    }
    if (commandPalette) commandPalette.refresh();
  }

  function updateStatusSyncDom() {
    const syncEl = document.getElementById("sync-status");
    if (!syncEl) return;
    if (syncError) {
      syncEl.className = "status-metric error";
      syncEl.textContent = t("statusbar.syncError");
      syncEl.title = syncError;
    } else if (payload.demo_mode) {
      syncEl.className = "status-metric";
      syncEl.textContent = t("statusbar.syncDemo");
      syncEl.title = "";
    } else if (getDesktopApi()) {
      syncEl.className = "status-metric";
      syncEl.textContent = t("statusbar.syncAuto", { time: lastSyncLabel || "—" });
      syncEl.title = "";
    } else {
      syncEl.className = "status-metric";
      syncEl.textContent = t("statusbar.syncSnapshot", { date: payload.generated_at });
      syncEl.title = "";
    }
  }

  async function triggerRefresh(opts) {
    const manual = Boolean(opts && opts.manual);
    const api = getDesktopApi();
    if (!api) {
      if (manual) window.location.reload();
      return;
    }
    if (isRefreshing) return;
    isRefreshing = true;
    try {
      const nextPayload = await api.get_payload(state.goalId);
      applyLivePayload(nextPayload);
      render();
    } catch (err) {
      syncError = err && err.message ? String(err.message) : "refresh failed";
      updateStatusSyncDom();
    } finally {
      isRefreshing = false;
    }
  }

  async function pollStateStamp() {
    const api = getDesktopApi();
    if (!api || payload.demo_mode || isRefreshing || cardBusy || isEditingUi() || document.visibilityState === "hidden") return;
    try {
      const res = await api.get_state_stamp();
      if (res && typeof res.stamp === "string" && res.stamp !== lastStateStamp) {
        await triggerRefresh({ manual: false });
      }
    } catch (_err) {}
  }

  function startAutoPolling() {
    if (pollTimerId !== null || payload.demo_mode) return;
    pollTimerId = window.setInterval(pollStateStamp, POLL_INTERVAL_MS);
  }

  async function runObsidianExport(goal, outDirOverride) {
    const api = getDesktopApi();
    if (!api || !goal || typeof api.export_obsidian !== "function" || state.obsidianBusy) return;
    state.obsidianBusy = true;
    closePopover();
    renderStatusbarOnly();
    try {
      const res = await api.export_obsidian(goal.goal_id, outDirOverride || null, false);
      setObsidianToast({
        goalId: goal.goal_id,
        ok: true,
        outputDir: res.output_dir || "",
        mocPath: res.moc_path || "",
        exportedNodes: Number(res.exported_nodes || 0),
        unregisteredHint: false
      });
    } catch (err) {
      setObsidianToast({
        goalId: goal.goal_id,
        ok: false,
        message: err && err.message ? String(err.message) : String(err)
      });
    } finally {
      state.obsidianBusy = false;
      renderStatusbarOnly();
    }
  }

  async function chooseFolderAndExportObsidian(goal) {
    const api = getDesktopApi();
    if (!api || !goal || typeof api.choose_obsidian_folder !== "function" || state.obsidianBusy) return;
    closePopover();
    try {
      const chosen = await api.choose_obsidian_folder(goal.goal_id);
      if (chosen && chosen.ok && !chosen.cancelled && chosen.path) {
        await runObsidianExport(goal, chosen.path);
      }
    } catch (err) {
      setObsidianToast({
        goalId: goal.goal_id,
        ok: false,
        message: err && err.message ? String(err.message) : String(err)
      });
    }
  }

  async function enterDemoPreview() {
    const api = getDesktopApi();
    if (!api || typeof api.enter_demo_mode !== "function") return;
    try {
      const nextPayload = await api.enter_demo_mode();
      applyLivePayload(nextPayload);
      state.activeTab = "today";
      state.selectedNodeId = null;
      state.compassTargetId = null;
      state.hasManualView = false;
      setObsidianToast(null);
      render();
    } catch (_err) {}
  }

  async function exitDemoPreview() {
    const api = getDesktopApi();
    if (!api || typeof api.exit_demo_mode !== "function") return;
    closePopover();
    try {
      const nextPayload = await api.exit_demo_mode();
      applyLivePayload(nextPayload);
      state.activeTab = "today";
      state.selectedNodeId = null;
      state.compassTargetId = null;
      state.hasManualView = false;
      setObsidianToast(null);
      render();
    } catch (_err) {}
  }

  function closePopover() {
    if (activePopoverEl && activePopoverEl.parentNode) activePopoverEl.parentNode.removeChild(activePopoverEl);
    activePopoverEl = null;
    if (state.popover !== null) {
      state.popover = null;
      document.querySelectorAll("[aria-expanded='true']").forEach(function (btn) {
        btn.setAttribute("aria-expanded", "false");
      });
    }
  }

  function positionPopover(pop, anchorEl, alignRight) {
    const rect = anchorEl.getBoundingClientRect();
    pop.style.visibility = "hidden";
    document.body.appendChild(pop);
    const popRect = pop.getBoundingClientRect();
    let top = rect.bottom + 6;
    if (top + popRect.height > window.innerHeight - 36 && rect.top - popRect.height - 6 > 8) {
      top = rect.top - popRect.height - 6;
    }
    let left = alignRight ? rect.right - popRect.width : rect.left;
    left = Math.max(8, Math.min(window.innerWidth - popRect.width - 8, left));
    pop.style.top = Math.round(top) + "px";
    pop.style.left = Math.round(left) + "px";
    pop.style.visibility = "visible";
  }

  function openPopover(kind, anchorEl, alignRight) {
    if (state.popover === kind) { closePopover(); return; }
    closePopover();
    const goal = getActiveGoal();
    const pop = el("div", { className: "popover-menu no-drag", role: "menu" });

    if (kind === "goal") {
      pop.appendChild(el("div", { className: "popover-section-label" }, t("topbar.goalsSection")));
      if (!payload.goals.length) {
        pop.appendChild(el("div", { className: "popover-meta-grid" }, t("topbar.noGoals")));
      } else {
        payload.goals.forEach(function (g) {
          const isCur = goal && g.goal_id === goal.goal_id;
          const item = el("button", {
            type: "button",
            className: "popover-item" + (isCur ? " active" : ""),
            role: "menuitem",
            onClick: function () {
              closePopover();
              state.goalId = g.goal_id;
              state.selectedNodeId = null;
              state.compassTargetId = null;
              state.antiStuporFocusNodeId = null;
              state.hasManualView = false;
              resetAllFilters();
              setObsidianToast(null);
              render();
            }
          });
          const left = el("span", { className: "popover-item-left" });
          left.appendChild(el("span", { className: "popover-item-label" }, g.title));
          item.appendChild(left);
          item.appendChild(el("span", { className: "eyebrow" }, g.status_counts.mastered + "/" + g.status_counts.total));
          pop.appendChild(item);
        });
      }
      if (goal) {
        pop.appendChild(el("div", { className: "popover-divider" }));
        pop.appendChild(el("div", { className: "popover-section-label" }, t("topbar.goalParams")));
        const meta = el("div", { className: "popover-meta-grid" });
        const deadlineText = goal.deadline
          ? goal.deadline + " (" + (goal.days_left >= 0 ? goal.days_left + " " + t("topbar.daysShort") : t("topbar.overdue")) + ")"
          : t("topbar.notSet");
        [
          [t("topbar.domain"), goal.domain],
          [t("topbar.deadline"), deadlineText],
          [t("topbar.retention"), Math.round(goal.desired_retention * 100) + "%"],
          [t("topbar.cardsTotal"), String(goal.cards_total)]
        ].forEach(function (pair) {
          const row = el("div", { className: "popover-meta-row" });
          row.appendChild(el("span", null, pair[0]));
          row.appendChild(el("span", { className: "mono" }, pair[1]));
          meta.appendChild(row);
        });
        pop.appendChild(meta);
        if (goal.format_constraints && goal.format_constraints.length) {
          pop.appendChild(el("div", { className: "popover-divider" }));
          pop.appendChild(el("div", { className: "popover-section-label" }, t("topbar.requirements")));
          const ul = el("ul", { className: "popover-constraints" });
          goal.format_constraints.forEach(function (c) { ul.appendChild(el("li", null, c)); });
          pop.appendChild(ul);
        }
      }
      if (payload.can_exit_demo && getDesktopApi() && typeof getDesktopApi().exit_demo_mode === "function") {
        pop.appendChild(el("div", { className: "popover-divider" }));
        pop.appendChild(el("button", {
          type: "button",
          className: "popover-item",
          id: "exit-demo-btn",
          role: "menuitem",
          onClick: function () { exitDemoPreview(); }
        }, t("topbar.exitDemo")));
      }
    } else if (kind === "more") {
      const api = getDesktopApi();
      if (api) {
        const refItem = el("button", {
          type: "button",
          className: "popover-item",
          role: "menuitem",
          onClick: function () { closePopover(); triggerRefresh({ manual: true }); }
        });
        refItem.appendChild(el("span", null, t("menu.refresh")));
        refItem.appendChild(el("span", { className: "kbd-key" }, "R"));
        pop.appendChild(refItem);
      }
      if (goal && api && typeof api.export_obsidian === "function") {
        pop.appendChild(el("button", {
          type: "button",
          className: "popover-item",
          role: "menuitem",
          onClick: function () { runObsidianExport(goal, null); }
        }, t("menu.obsidianExport")));
        if (typeof api.choose_obsidian_folder === "function") {
          pop.appendChild(el("button", {
            type: "button",
            className: "popover-item",
            role: "menuitem",
            onClick: function () { chooseFolderAndExportObsidian(goal); }
          }, t("menu.obsidianFolder")));
        }
      }
      if (goal && goal.error_summary && goal.error_summary.open > 0) {
        pop.appendChild(el("button", {
          type: "button",
          className: "popover-item",
          role: "menuitem",
          onClick: function () { openPopover("errors", anchorEl, true); }
        }, t("menu.openErrors", { count: goal.error_summary.open })));
      }
      if (pop.childNodes.length > 0) pop.appendChild(el("div", { className: "popover-divider" }));
      pop.appendChild(el("button", {
        type: "button",
        className: "popover-item",
        role: "menuitem",
        onClick: function () { closePopover(); setTheme(state.theme === "dark" ? "light" : "dark"); }
      }, t("menu.toggleTheme", { next: state.theme === "dark" ? t("menu.themeLight") : t("menu.themeDark") })));
      pop.appendChild(el("button", {
        type: "button",
        className: "popover-item",
        role: "menuitem",
        onClick: function () { closePopover(); setLang(state.lang === "ru" ? "en" : "ru"); }
      }, t("menu.switchLang", { next: state.lang === "ru" ? "EN" : "RU" })));
    } else if (kind === "filters" && goal) {
      const searchInput = el("input", {
        type: "text",
        id: "topic-search",
        className: "popover-search-input",
        placeholder: t("canvas.searchPlaceholder"),
        value: state.search,
        onInput: function (ev) {
          state.search = ev.target.value;
          refreshGraphSvgOnly(goal);
          renderFilterChipsOnly(goal);
        }
      });
      pop.appendChild(searchInput);

      const rfCount = goal.nodes.filter(function (n) { return Boolean(n.red_flag); }).length;
      const flCount = goal.nodes.filter(function (n) { return Boolean(n.has_flagged_cards); }).length;
      const stCount = goal.nodes.filter(function (n) { return Boolean(n.stale_14d); }).length;
      const hwCount = goal.nodes.filter(function (n) { return Boolean(n.high_weight || n.exam_weight === "high"); }).length;

      [
        { id: "filter-hw-btn", label: t("canvas.highWeight"), count: hwCount, active: state.highWeightOnly, toggle: function () { state.highWeightOnly = !state.highWeightOnly; } },
        { id: "filter-red-flag-btn", label: t("canvas.redFlag"), count: rfCount, active: state.redFlagOnly, toggle: function () { state.redFlagOnly = !state.redFlagOnly; } },
        { id: "filter-flagged-btn", label: t("canvas.flaggedF"), count: flCount, active: state.flaggedOnly, toggle: function () { state.flaggedOnly = !state.flaggedOnly; } },
        { id: "filter-stale-btn", label: t("canvas.stale14d"), count: stCount, active: state.stale14dOnly, toggle: function () { state.stale14dOnly = !state.stale14dOnly; } }
      ].forEach(function (f) {
        const btn = el("button", {
          type: "button",
          id: f.id,
          className: "popover-item" + (f.active ? " active" : ""),
          role: "menuitemcheckbox",
          "aria-checked": f.active ? "true" : "false",
          onClick: function () {
            f.toggle();
            refreshGraphSvgOnly(goal);
            renderFilterChipsOnly(goal);
            btn.classList.toggle("active", !btn.classList.contains("active"));
            btn.setAttribute("aria-checked", btn.classList.contains("active") ? "true" : "false");
          }
        });
        btn.appendChild(el("span", null, f.label));
        btn.appendChild(el("span", { className: "eyebrow" }, String(f.count)));
        pop.appendChild(btn);
      });

      pop.appendChild(el("div", { className: "popover-divider" }));
      pop.appendChild(el("div", { className: "popover-section-label" }, t("canvas.statusSection")));
      const allBtn = el("button", {
        type: "button",
        className: "popover-item" + (state.statusFilter === "all" ? " active" : ""),
        onClick: function () { state.statusFilter = "all"; closePopover(); render(); }
      });
      allBtn.appendChild(el("span", null, t("canvas.allStatuses")));
      allBtn.appendChild(el("span", { className: "eyebrow" }, String(goal.nodes.length)));
      pop.appendChild(allBtn);
      STATUS_ORDER.forEach(function (st) {
        const cnt = goal.status_counts[st] || 0;
        if (!cnt) return;
        const b = el("button", {
          type: "button",
          className: "popover-item" + (state.statusFilter === st ? " active" : ""),
          onClick: function () { state.statusFilter = st; closePopover(); render(); }
        });
        const left = el("span", { className: "popover-item-left" });
        const d = el("span", { className: "status-dot" });
        d.style.background = statusColorVar(st);
        left.appendChild(d);
        left.appendChild(el("span", null, statusLabel(st)));
        b.appendChild(left);
        b.appendChild(el("span", { className: "eyebrow" }, String(cnt)));
        pop.appendChild(b);
      });

      if (hasActiveFilters()) {
        pop.appendChild(el("div", { className: "popover-divider" }));
        pop.appendChild(el("button", {
          type: "button",
          className: "popover-item",
          onClick: function () { resetAllFilters(); closePopover(); render(); }
        }, t("canvas.resetFilters")));
      }
      requestAnimationFrame(function () { searchInput.focus(); });
    } else if (kind === "due" && goal) {
      pop.appendChild(el("div", { className: "popover-section-label" }, t("duePopover.title")));
      const errs = goal.due.errors || [];
      const nodes = goal.due.nodes || [];
      const cards = goal.due.cards || [];
      if (!errs.length && !nodes.length && !cards.length) {
        pop.appendChild(el("div", { className: "popover-meta-grid" }, t("duePopover.empty")));
      } else {
        errs.forEach(function (e) {
          const item = el("button", {
            type: "button",
            className: "popover-item",
            onClick: function () { closePopover(); state.highlightedErrorId = e.id; state.inspectorDetailsOpen = true; selectNode(goal, e.node_id, true); }
          });
          item.appendChild(el("span", { className: "popover-item-label" }, t("duePopover.misconception", { cbm: e.cbm_confidence || "?" })));
          item.appendChild(el("span", { className: "eyebrow" }, e.hypercorrection_due || ""));
          pop.appendChild(item);
        });
        nodes.forEach(function (n) {
          const item = el("button", {
            type: "button",
            className: "popover-item",
            onClick: function () { closePopover(); selectNode(goal, n.id, true); }
          });
          item.appendChild(el("span", { className: "popover-item-label" }, t("duePopover.node", { status: statusLabel(n.status) })));
          item.appendChild(el("span", { className: "eyebrow" }, n.id));
          pop.appendChild(item);
        });
        cards.slice(0, 8).forEach(function (c) {
          const item = el("button", {
            type: "button",
            className: "popover-item",
            onClick: function () { closePopover(); state.activeTab = "cards"; state.highlightedCardId = c.id; render(); }
          });
          item.appendChild(el("span", { className: "popover-item-label" }, t("duePopover.card", { type: c.type || "concept" })));
          item.appendChild(el("span", { className: "eyebrow" }, c.due || ""));
          pop.appendChild(item);
        });
      }
    } else if (kind === "exam" && goal) {
      buildExamPopoverContent(pop, goal);
    } else if (kind === "errors" && goal) {
      pop.appendChild(el("div", { className: "popover-section-label" }, t("errorsPopover.title")));
      const errs = goal.errors || [];
      if (!errs.length) {
        pop.appendChild(el("div", { className: "popover-meta-grid" }, t("errorsPopover.empty")));
      } else {
        errs.slice(0, 12).forEach(function (e) {
          const item = el("button", {
            type: "button",
            className: "popover-item",
            onClick: function () {
              closePopover();
              state.highlightedErrorId = e.id;
              state.inspectorDetailsOpen = true;
              selectNode(goal, e.node_id, true);
            }
          });
          item.appendChild(el("span", { className: "popover-item-label" }, e.what_happened || e.root_cause || e.id));
          item.appendChild(el("span", { className: "eyebrow" }, e.resolved ? t("inspector.resolved") : errorTypeLabel(e.type)));
          pop.appendChild(item);
        });
      }
    }

    state.popover = kind;
    anchorEl.setAttribute("aria-expanded", "true");
    activePopoverEl = pop;
    positionPopover(pop, anchorEl, Boolean(alignRight));
  }

  function buildTopbar(goal) {
    const bar = el("header", {
      className: "topbar",
      onMousedown: function (ev) {
        if (!isFramelessRuntime() || ev.button !== 0 || ev.detail >= 2) return;
        if (ev.target && ev.target.closest && ev.target.closest("button, a, input, select, textarea, [role='menu'], [role='menuitem'], .traffic-lights, .no-drag")) return;
        ev.preventDefault();
        callWindowAction("window_start_drag");
      },
      onDblclick: function (ev) {
        if (!isFramelessRuntime()) return;
        if (ev.target && ev.target.closest && ev.target.closest("button, a, input, select, textarea, .traffic-lights, .no-drag")) return;
        callWindowAction("window_toggle_maximize");
      }
    });

    const left = el("div", { className: "topbar-left" });
    const lights = el("div", { className: "traffic-lights" });
    [
      { cls: "close", kind: "close", title: t("windowControls.close"), method: "window_close" },
      { cls: "minimize", kind: "minimize", title: t("windowControls.minimize"), method: "window_minimize" },
      { cls: "maximize", kind: "maximize", title: t("windowControls.maximize"), method: "window_toggle_maximize" }
    ].forEach(function (ctrl) {
      const btn = el("button", {
        type: "button",
        className: "traffic-btn " + ctrl.cls,
        title: ctrl.title,
        "aria-label": ctrl.title,
        onClick: function (ev) { ev.stopPropagation(); callWindowAction(ctrl.method); }
      });
      btn.appendChild(makeTrafficIcon(ctrl.kind));
      lights.appendChild(btn);
    });
    left.appendChild(lights);

    if (goal) {
      const goalBtn = el("button", {
        type: "button",
        id: "goal-selector-btn",
        className: "goal-trigger no-drag",
        "aria-haspopup": "menu",
        "aria-expanded": state.popover === "goal" ? "true" : "false",
        onClick: function (ev) { ev.stopPropagation(); openPopover("goal", goalBtn, false); }
      });
      goalBtn.appendChild(el("span", { className: "goal-trigger-label" }, goal.title));
      goalBtn.appendChild(makeIcon("chevron-down", "sm"));
      left.appendChild(goalBtn);
      if (payload.demo_mode) left.appendChild(el("span", { className: "demo-tag" }, t("topbar.demoBadge")));
    } else {
      left.appendChild(el("span", { className: "brand-inline" }, "CogniTutor"));
    }
    bar.appendChild(left);

    const center = el("div", { className: "topbar-center" });
    if (goal) {
      const seg = el("nav", { className: "seg-tabs no-drag", role: "tablist" });
      const planQueueCount = (goal.daily_plan && Array.isArray(goal.daily_plan.queue))
        ? goal.daily_plan.queue.length
        : ((goal.due && Array.isArray(goal.due.cards)) ? goal.due.cards.length : 0);

      seg.appendChild(el("button", {
        type: "button",
        id: "tab-today-btn",
        className: "seg-tab" + (state.activeTab === "today" ? " active" : ""),
        role: "tab",
        "aria-selected": state.activeTab === "today" ? "true" : "false",
        onClick: function () {
          closePopover();
          if (state.notesNodeId) flushNotesSave(goal, state.notesNodeId, state.notesDraft);
          state.activeTab = "today";
          render();
        }
      }, t("tabs.today")));

      seg.appendChild(el("button", {
        type: "button",
        id: "tab-structure-btn",
        className: "seg-tab" + (state.activeTab === "structure" ? " active" : ""),
        role: "tab",
        "aria-selected": state.activeTab === "structure" ? "true" : "false",
        onClick: function () {
          closePopover();
          state.activeTab = "structure";
          render();
        }
      }, t("tabs.structure")));

      const cardsTabBtn = el("button", {
        type: "button",
        id: "tab-cards-btn",
        className: "seg-tab" + (state.activeTab === "cards" ? " active" : ""),
        role: "tab",
        "aria-selected": state.activeTab === "cards" ? "true" : "false",
        onClick: function () {
          closePopover();
          if (state.notesNodeId) flushNotesSave(goal, state.notesNodeId, state.notesDraft);
          state.activeTab = "cards";
          render();
        }
      });
      cardsTabBtn.appendChild(document.createTextNode(t("tabs.cards")));
      if (planQueueCount > 0) cardsTabBtn.appendChild(el("span", { className: "seg-count" }, String(planQueueCount)));
      seg.appendChild(cardsTabBtn);
      center.appendChild(seg);
    }
    bar.appendChild(center);

    const right = el("div", { className: "topbar-right" });
    const searchBtn = el("button", {
      type: "button",
      id: "cmdk-open-btn",
      className: "search-trigger no-drag",
      onClick: function () { closePopover(); if (commandPalette) commandPalette.open(); }
    });
    const searchLeft = el("span", { className: "search-trigger-left" });
    searchLeft.appendChild(makeIcon("search", "sm"));
    searchLeft.appendChild(el("span", null, t("topbar.search")));
    searchBtn.appendChild(searchLeft);
    searchBtn.appendChild(el("span", { className: "kbd-key" }, "Ctrl+K"));
    right.appendChild(searchBtn);

    const moreBtn = el("button", {
      type: "button",
      id: "more-menu-btn",
      className: "topbar-icon-btn no-drag",
      title: t("topbar.moreMenu"),
      "aria-label": t("topbar.moreMenu"),
      "aria-haspopup": "menu",
      "aria-expanded": state.popover === "more" ? "true" : "false",
      onClick: function (ev) { ev.stopPropagation(); openPopover("more", moreBtn, true); }
    });
    moreBtn.appendChild(makeIcon("more"));
    right.appendChild(moreBtn);
    bar.appendChild(right);

    return bar;
  }

  function buildStatusbar(goal) {
    const bar = el("footer", { className: "statusbar", id: "statusbar" });
    const left = el("div", { className: "statusbar-group" });
    left.appendChild(el("span", { className: "status-metric" }, t("statusbar.offline")));

    if (goal) {
      const done = goal.status_counts.mastered || 0;
      const total = goal.status_counts.total || 0;
      const dueTotal = (goal.due.errors.length || 0) + (goal.due.nodes.length || 0) + (goal.due.cards.length || 0);
      left.appendChild(el("span", { className: "status-sep" }, "·"));
      left.appendChild(el("span", { className: "status-metric" }, t("statusbar.nodesProgress", { done: done, total: total })));
      left.appendChild(el("span", { className: "status-sep" }, "·"));
      const dueBtn = el("button", {
        type: "button",
        className: "status-action" + (dueTotal > 0 ? " active" : ""),
        "aria-haspopup": "menu",
        "aria-expanded": state.popover === "due" ? "true" : "false",
        onClick: function (ev) { ev.stopPropagation(); openPopover("due", dueBtn, false); }
      }, t("statusbar.dueCount", { count: dueTotal }));
      left.appendChild(dueBtn);
    }

    left.appendChild(el("span", { className: "status-sep" }, "·"));
    left.appendChild(el("span", { id: "sync-status", className: "status-metric" }));
    bar.appendChild(left);

    const right = el("div", { className: "statusbar-group" });
    const api = getDesktopApi();
    if (goal && api && typeof api.export_obsidian === "function") {
      const obsBtn = el("button", {
        type: "button",
        id: "obsidian-export-btn",
        className: "status-action",
        onClick: function () { runObsidianExport(goal, null); },
        onContextmenu: function (ev) {
          if (typeof api.choose_obsidian_folder === "function") {
            ev.preventDefault();
            chooseFolderAndExportObsidian(goal);
          }
        }
      }, state.obsidianBusy ? t("statusbar.exporting") : t("statusbar.obsidian"));
      obsBtn.disabled = state.obsidianBusy;
      right.appendChild(obsBtn);
      right.appendChild(el("span", { className: "status-sep" }, "·"));
    }

    const langBtn = el("button", {
      type: "button",
      id: "lang-toggle-btn",
      className: "status-action",
      title: t("statusbar.langTitle"),
      onClick: function () { setLang(state.lang === "ru" ? "en" : "ru"); }
    }, state.lang === "ru" ? "RU" : "EN");
    right.appendChild(langBtn);

    const themeBtn = el("button", {
      type: "button",
      id: "theme-toggle-btn",
      className: "status-action",
      title: state.theme === "dark" ? t("statusbar.lightTitle") : t("statusbar.darkTitle"),
      "aria-label": state.theme === "dark" ? t("statusbar.lightTitle") : t("statusbar.darkTitle"),
      onClick: function () { setTheme(state.theme === "dark" ? "light" : "dark"); }
    });
    themeBtn.appendChild(makeIcon("theme", "sm"));
    right.appendChild(themeBtn);
    bar.appendChild(right);

    requestAnimationFrame(updateStatusSyncDom);
    return bar;
  }

  function renderStatusbarOnly() {
    const oldBar = document.getElementById("statusbar");
    if (!oldBar || !oldBar.parentNode) return;
    oldBar.parentNode.replaceChild(buildStatusbar(getActiveGoal()), oldBar);
  }

  function renderToastSlot() {
    const existing = document.getElementById("obsidian-toast");
    if (existing && existing.parentNode) existing.parentNode.removeChild(existing);
    const toast = state.obsidianToast;
    const info = state.infoToast;
    const goal = getActiveGoal();
    if (!toast && info) {
      const infoBox = el("div", {
        id: "obsidian-toast",
        className: "floating-toast",
        role: "status",
        onMouseenter: function () { clearToastTimer(); },
        onMouseleave: function () { scheduleToastAutoHide(); }
      });
      const ih = el("div", { className: "toast-head" });
      ih.appendChild(el("div", { className: "toast-title" }, info.message));
      const icb = el("button", {
        type: "button",
        className: "inspector-close",
        "aria-label": t("obsidian.close"),
        onClick: function () { clearToastTimer(); state.infoToast = null; renderToastSlot(); }
      });
      icb.appendChild(makeIcon("close", "sm"));
      ih.appendChild(icb);
      infoBox.appendChild(ih);
      if (info.hint) infoBox.appendChild(el("div", { className: "toast-hint" }, info.hint));
      document.body.appendChild(infoBox);
      return;
    }
    if (!toast || !goal || toast.goalId !== goal.goal_id) return;

    const api = getDesktopApi();
    const cls = "floating-toast" + (toast.ok ? (toast.unregisteredHint ? " warn" : "") : " error");
    const box = el("div", {
      id: "obsidian-toast",
      className: cls,
      role: "status",
      onMouseenter: function () { clearToastTimer(); },
      onMouseleave: function () { scheduleToastAutoHide(); }
    });

    const head = el("div", { className: "toast-head" });
    head.appendChild(el("div", { className: "toast-title" }, toast.ok ? t("obsidian.done", { count: toast.exportedNodes }) : t("obsidian.error", { msg: toast.message || "" })));
    const cb = el("button", {
      type: "button",
      className: "inspector-close",
      "aria-label": t("obsidian.close"),
      onClick: function () { clearToastTimer(); state.obsidianToast = null; renderToastSlot(); }
    });
    cb.appendChild(makeIcon("close", "sm"));
    head.appendChild(cb);
    box.appendChild(head);

    if (toast.ok && toast.outputDir) box.appendChild(el("div", { className: "toast-path" }, toast.outputDir));
    if (toast.ok) box.appendChild(el("div", { className: "toast-hint" }, toast.unregisteredHint ? t("obsidian.notRegistered") : t("obsidian.hint")));

    if (toast.ok && api) {
      const acts = el("div", { className: "toast-actions" });
      if (typeof api.open_in_obsidian === "function" && (toast.mocPath || toast.outputDir)) {
        acts.appendChild(el("button", {
          type: "button",
          className: "toast-link",
          onClick: function () {
            api.open_in_obsidian(toast.mocPath || toast.outputDir).then(function (res) {
              if (res && res.registered === false) setObsidianToast(Object.assign({}, toast, { unregisteredHint: true }));
              else if (res && res.registered === true && toast.unregisteredHint) setObsidianToast(Object.assign({}, toast, { unregisteredHint: false }));
            }).catch(function (err) {
              setObsidianToast({ goalId: goal.goal_id, ok: false, message: err && err.message ? String(err.message) : String(err) });
            });
          }
        }, t("obsidian.openApp")));
      }
      if (typeof api.open_export_folder === "function" && toast.outputDir) {
        acts.appendChild(el("button", {
          type: "button",
          className: "toast-link",
          onClick: function () {
            api.open_export_folder(toast.outputDir).catch(function (err) {
              setObsidianToast({ goalId: goal.goal_id, ok: false, message: err && err.message ? String(err.message) : String(err) });
            });
          }
        }, t("obsidian.openFolder")));
      }
      if (typeof api.choose_obsidian_folder === "function") {
        acts.appendChild(el("button", {
          type: "button",
          className: "toast-link",
          onClick: function () { chooseFolderAndExportObsidian(goal); }
        }, t("obsidian.changeFolder")));
      }
      if (acts.childNodes.length) box.appendChild(acts);
    }

    document.body.appendChild(box);
  }

  function buildEmptyStage() {
    const stage = el("div", { className: "empty-stage" });
    const wrap = el("div", { className: "empty-journal" });

    const hero = el("div");
    hero.appendChild(el("h1", { className: "empty-brand-title" }, t("emptyState.title")));
    hero.appendChild(el("p", { className: "empty-desc" }, t("emptyState.subtitle")));
    wrap.appendChild(hero);

    const steps = el("div", { className: "empty-steps" });
    [
      ["01", t("emptyState.step1Title"), t("emptyState.step1Desc"), false],
      ["02", t("emptyState.step2Title"), t("emptyState.step2Desc"), true],
      ["03", t("emptyState.step3Title"), t("emptyState.step3Desc"), false]
    ].forEach(function (s) {
      const row = el("div", { className: "empty-step" });
      row.appendChild(el("span", { className: "empty-step-num" }, s[0]));
      const body = el("div");
      body.appendChild(el("div", { className: "empty-step-title" }, s[1]));
      body.appendChild(el("div", { className: "empty-step-desc" }, s[2]));
      if (s[3]) {
        const pr = el("div", { className: "empty-prompt" });
        pr.appendChild(el("code", null, t("emptyState.promptExample")));
        const cp = el("button", {
          type: "button",
          className: "btn-key",
          onClick: function () {
            copyTextWithFallback(t("emptyState.promptExample")).then(function () {
              cp.textContent = t("emptyState.copied");
              window.setTimeout(function () { cp.textContent = t("emptyState.copy"); }, 1400);
            });
          }
        }, t("emptyState.copy"));
        pr.appendChild(cp);
        body.appendChild(pr);
      }
      row.appendChild(body);
      steps.appendChild(row);
    });
    wrap.appendChild(steps);

    const cta = el("div", { className: "empty-cta-row" });
    const api = getDesktopApi();
    if (api && typeof api.enter_demo_mode === "function") {
      cta.appendChild(el("button", {
        type: "button",
        id: "open-demo-btn",
        className: "btn-key primary",
        onClick: function () { enterDemoPreview(); }
      }, t("emptyState.openDemo")));
    } else {
      cta.appendChild(el("code", { className: "inline-code" }, t("emptyState.demoCmd")));
    }
    wrap.appendChild(cta);
    if (payload.profile_missing) wrap.appendChild(el("p", { className: "empty-note" }, t("emptyState.profileMissing")));

    stage.appendChild(wrap);
    return stage;
  }
