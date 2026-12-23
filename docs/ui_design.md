# CogniTutor UI Design System

Concept: **Academic Journal × Engineering Instrument** — bookish clarity for knowledge (`serif`) paired with drafting precision for structure, telemetry, and shortcuts (`mono`), built strictly offline with zero external CDNs.

## 1. Color Tokens

### Dark — Deep Editorial Slate (`[data-theme="dark"]`)
| Token | Value | Role |
|---|---|---|
| `--bg-canvas` | `#0e1013` | Main canvas (drafting sheet, never `#000`) |
| `--bg-surface` | `#14171c` | Topbar, Statusbar, Inspector, popovers |
| `--bg-card` | `#181c22` | Node cards, FSRS exam sheet |
| `--bg-hover` | `#1f242c` | Subtle hover & active menu row |
| `--border-hairline` | `rgba(235, 233, 228, 0.08)` | Default `1px` structural divider |
| `--border-strong` | `rgba(235, 233, 228, 0.16)` | Focus, active card, popovers |
| `--text-primary` | `#ebe9e4` | Warm paper white |
| `--text-secondary` | `#969aa3` | Descriptions, secondary labels |
| `--text-muted` | `#5f646f` | Metadata, tier indices, keycaps |
| `--accent` | `#42b893` | Cold sage / verdigris (brand accent) |
| `--accent-soft` | `rgba(66, 184, 147, 0.12)` | Active route & selection tint |
| `--status-mastered` | `#42b893` | Mastered / Good |
| `--status-progress` | `#c99b52` | In progress / Hard / Flagged `F` |
| `--status-danger` | `#d1655e` | Red Flag / `needs_review` / Again |
| `--status-priority` | `#7ba4df` | `high_weight` / Easy / Provisional |
| `--status-idle` | `#5f646f` | Not started / available |

### Light — Warm Book Paper (`[data-theme="light"]`)
| Token | Value | Role |
|---|---|---|
| `--bg-canvas` | `#f5f2eb` | Warm paper canvas (never sterile `#fff`) |
| `--bg-surface` | `#fbf9f4` | Topbar, Statusbar, Inspector |
| `--bg-card` | `#ffffff` | Cards with hairline border |
| `--bg-hover` | `#eeeae0` | Subtle hover |
| `--border-hairline` | `rgba(27, 26, 23, 0.10)` | Default `1px` divider |
| `--border-strong` | `rgba(27, 26, 23, 0.22)` | Focus / popovers |
| `--text-primary` | `#1b1a17` | Deep typographic ink |
| `--text-secondary` | `#5c5a54` | Body copy & descriptions |
| `--text-muted` | `#8e8a80` | Metadata & indices |
| `--accent` | `#1f7a5c` | Deep forest sage (contrast >= 4.5:1 WCAG AA on `#f5f2eb` / `#fbf9f4`; never use `#42b893` in light theme) |
| `--accent-soft` | `rgba(31, 122, 92, 0.09)` | Active route tint |
| `--status-mastered` | `#1f7a5c` | Mastered / Good |
| `--status-progress` | `#a16c1c` | In progress / Hard / Flagged `F` |
| `--status-danger` | `#b53d37` | Red Flag / `needs_review` / Again |
| `--status-priority` | `#2f5fa3` | `high_weight` / Easy / Provisional |
| `--status-idle` | `#8e8a80` | Not started / available |

## 2. Typography (100% Offline, Cyrillic-safe)
- `--font-serif`: `'Charter', 'Georgia', 'Cambria', 'Times New Roman', serif` — inspector node titles, `why` quote, FSRS question/answer sheet, Empty State title.
- `--font-sans`: `'Segoe UI Variable', 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif` — roadmap node titles, menus, notes, tables.
- `--font-mono`: `'JetBrains Mono', 'Cascadia Mono', 'SF Mono', 'Consolas', monospace` — `10px ALL CAPS` (`letter-spacing: 0.08em`) eyebrows, tier indices (`00`, `01`), percentages, FSRS dates/intervals, `kbd` keycaps, statusbar. Always enable `font-variant-numeric: tabular-nums`.

## 3. Geometry, Motion & Elevation
- **Spacing grid:** multiples of `4px` (`4, 8, 12, 16, 20, 24, 32`).
- **Radii:** `4px` (buttons, badges, inputs), `6px` (node cards, inspector blocks, popovers), `8px` (`Ctrl+K` modal, FSRS sheet).
- **Elevation:** `1px solid var(--border-hairline)` separates surfaces; decorative `box-shadow` on cards is forbidden. Shadows apply ONLY to floating layers (popovers, toast, `Ctrl+K` modal, `<1050px` slide-over inspector).
- **Motion:** dry & fast `120–160ms cubic-bezier(0.2, 0, 0, 1)`; tactile `transform: scale(0.985)` on button press.
- **Scrollbars:** `6px`, transparent track, `--border-strong` thumb.
- **Focus:** `:focus-visible { outline: 1px solid var(--accent); outline-offset: 2px; }`.

## 4. Layout (4 Zones) & Button Budget (Progressive Disclosure)
1. **Topbar (`40px`, 1 row):** Win frameless traffic lights (left, Win32 only) + `Goal ▾` popover · segmented `[ Структура | Карточки · N ]` · `Поиск  Ctrl+K` + `⋯` overflow menu. Generous blank area kept as Win32 drag region.
2. **Stage (main canvas):**
   - *Structure:* dot-grid SVG map; top-left floating pill `[ Фильтры ▾ ] [ С чего начать ]` + transient `Компас` pill + removable active-filter chips; bottom-right `[ − | 100% | + ]`.
   - *Cards:* centered `660px` exam sheet, `2px` progress hairline, collapsible `Статистика ▾` (auto-open on `0 due`) and `Все карточки (N) ▾`, hover-only `✎` / `🗑`, 4 equal rating keys with live FSRS intervals, `[F]` toggle.
3. **Collapsible Inspector (`392px`, hidden when unselected; slide-over `< 1050px`):** eyebrow, serif title, status dropdown + `Компас`, `why` quote, soft prerequisites, non-empty `mental_model` & `misconceptions`, `source_ref`, auto-saving `notes` (`blur`/`Ctrl+Enter`/debounce), collapsible `Шлюз мастерства (N/6) и детали`.
4. **Micro-Statusbar (`26px`, mono `11px`):** left telemetry (`OFFLINE · 0 TOKENS · M/TOTAL · НА СЕГОДНЯ: N`); right quiet toggles (`OBSIDIAN ↗`, `RU / EN`, `◐`).
5. **Floating Toast:** bottom-right above statusbar (`340–400px`, 8s auto-hide paused on hover; never shifts layout).
6. **`Ctrl+K` Palette:** `560px`, `УЗЛЫ`, `КАРТОЧКИ` (incl. errors), `ДЕЙСТВИЯ`.

## 5. Strict Anti-Slop Rules & Platform Guarantees
- NO gradients on cards or buttons (only subtle `radial-gradient` dot-grid on canvas).
- NO neon glows or colored `box-shadow`.
- NO traffic-light saturated filled buttons (at most one subtle primary action inside a form/modal/empty state).
- NO emojis in UI chrome — use monochrome `14–16px` stroke SVG icons (`stroke-width: 1.5`, `currentColor`) and typographic marks (`·`, `→`, `↗`, `×`).
- NO `innerHTML`, `window.confirm`, `window.prompt`, or external URLs.
- Graceful `--html` fallback: hide `js_api`-only actions cleanly with no orphaned separators or console errors.
- Global shortcuts (`1–4`, `Space`, `F`, `R`) MUST ignore `<input>`, `<textarea>`, `<select>`, and `contentEditable`.
