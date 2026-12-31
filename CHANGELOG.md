# Changelog

All notable changes to QuizForge are recorded here, one release or patch per entry.
Every patch is a single git commit, so it can be reverted on its own.

Format: `## Patch N — title (date)` or `## Version X.Y — title (date)`, then **Added / Changed / Fixed / Tests**.

Entries are ordered **newest first** — the latest release is at the top and the oldest patch is at the bottom.

---

## Version 3.2.0 — Big bug-fix batch, motion layer, safe self-update (2026-12-31)

Major quality-of-life release: security and reliability fixes across the backend, a new motion system, cleaner AuTron links, and an update script that pulls from GitHub without touching user data.

### Added

- **Motion Layer 3** (`website/static/css/app.css`, `website/static/js/app.js`): kinetic gradient hero heading, floating hero orbs, 3D tilt on the product preview, gradient page-change sweep, button click ripples, correct-answer confetti/ring celebration, animated scroll progress bar, smoother eased stat count-ups, deeper scroll reveals, and staggered answer-option entrances. All decorative motion is disabled under `prefers-reduced-motion`.
- **Safe GitHub self-update** (`update.sh`): runs `git fetch` + `git pull --ff-only` from the configured remote, backs up the SQLite database first, and never touches `.env`, `data/`, uploads, backups or accounts. Refuses to overwrite uncommitted tracked edits. Legacy `--source` import mode is preserved.
- Homepage install button hides when the PWA is already installed; PWA install prompt captured early.

### Changed

- **AuTron links** in About/footer now read naturally: `autron.me` is described as the home for all AuTron apps, with the company site linked as "AuTron company site". Removed the raw URL labels and the outdated "coming soon" wording.
- Removed the "An AuTron app" top banner from the homepage.
- Version bumped to `3.2.0`.

### Fixed

- Security, CSRF/rate-limit, SSRF, extraction-limit, body-size and auth hardening across the API (see `tests/test_security_fixes.py`).
- Leaving Cert / Junior Cycle past-paper links point at the live State Examinations Commission site (`examinations.ie`).
- Voice preview button works with Pocket TTS; tutorial Finish closes on the last step; Create starts without a pre-placed question and has visible remove (✕) buttons.
- Accounts, `.env` and active login sessions survive updates because the database and config are preserved.

## Version 3.1.3 — Full cloud sync & working examination links (2026-12-29)

Patch release fixing examination entry points and extending cloud sync to all local study state. Version bumped to `3.1.3`.

### Added

- **Full cloud sync for all local-first state** (`app/api/sync.py`, `app/services/quizzes.py`, `website/static/js/app.js`):
  - New `kv` map stored inside the existing `UserStorage.data` JSON blob (no schema migration): every syncable `qf3_*` / `qf_*` localStorage key (streak, notes, SRS decks, mind maps, flowcharts, tables, whiteboards, focus sessions, Learn Anything sheets, exam drafts, tutor chats, essays, presentations, roadmaps, dailies, speed-read stats, preferences, etc.) syncs with per-key timestamps and last-write-wins merge.
  - Deletions propagate as tombstones (`v: null`); streak days/rewards/freezes merge additively before last-write-wins.
  - Auth token/profile, live-quiz ephemeral keys, offline retry queue, and relationally-synced stats (quizzes, attempts, scores, activity, progress, likes) stay excluded from `kv`; progress and likes are now sent explicitly with `/api/v1/sync`.
  - Direct `localStorage.setItem` / `removeItem` calls are wrapped so every tool's saves mark the key dirty and schedule a debounced sync; boot/session restore now sends the auth header so private cloud state is fetched and merged.
  - Server sanitises keys/values, enforces size and count caps, rejects blocked keys, and never exposes `kv` on public/anonymous profile views.
- **Exam picker empty state** for `/exam` and Exam tools: instead of bouncing to Explore, the exam view lists available quizzes (local + public) and links to Explore / Exam Gallery.

### Changed

- **Exam board links repaired** (`app/services/exam_catalog.py`): replaced dead or generic archive links with official archive pages where verified (FIPI for EGE, SNPMB UTBK, IAVE archive, Qiyas, Malaysia MOE, CEEC, AQA, SQA, WJEC, Pearson BTEC, College Board SAT/AP, ACT, HSC, VCE, WAEC, NSC, Cambridge IGCSE/A-Level/Lower Secondary, IB, etc.).
- Exam Gallery’s **Past papers** button now opens the in-app Past Papers browser pre-filtered to that board; official archive links remain on each paper card.
- PWA cache renamed `quizforge-pwa-v3.1.3`; assets cache-busted to `app.css?v=26`, `app.js?v=33`, `core/tools.js?v=33`, `i18n-data.js?v=1`, `i18n.js?v=3`.

### Fixed

- Examination deep links (`/exam`, `/tools/exams`) no longer show a toast and silently redirect to Explore; users get a usable quiz picker or resume saved draft.
- External past-paper links no longer point at dead domains or board homepages where a real archive page exists.
- Cloud sync now restores streak and all other local study data after sign-in or reload on another device.

### Tests

- Added sync `kv` roundtrip/merge/tombstone/blocked-key/privacy and progress/likes tests (`tests/test_sync.py`).
- Added exam picker, gallery/past-paper routing, URL repair, and cloud-sync wiring regression tests (`tests/test_exam_sync_fixes.py`).

---

## Version 3.1.2 — Repository reorganisation, migration tools, localisation, PWA & bug fixes (2026-12-27)

Bug-fix and polish release. Version bumped to `3.1.2`.

### Added

- **`upgrade.sh` — old QuizForge exporter** (`app/accounts/migration.py`):
  - Searches likely Version 2 / legacy locations and accepts a folder or `.db` path.
  - Exports users, password hashes, quizzes, questions, attempts/results, likes, activity, scores, progress, reset tokens, settings and uploaded/avatar files.
  - Creates a portable backup package with `manifest.json`, structured JSON exports (`exports/users.json`, `quizzes.json`, `results.json`, `settings.json`, `reset_tokens.json`), raw legacy tree (when present), optional SQLite snapshot and `uploads/`.
  - Validates the package (manifest, JSON, database integrity, counts, uploads) and reports missing/unsupported data. Opens source databases read-only and never modifies the original installation.
- **`update.sh` — new QuizForge importer**:
  - Accepts an old folder, `.db` file, JSON export or backup package; detects legacy V2, SQLite and package formats automatically.
  - Backs up the destination database to `data/backups/quizforge-pre-import-<timestamp>.db` before importing.
  - Imports legacy V2 accounts/quizzes/attempts/settings/uploads via the idempotent legacy importer; merges SQLite backups preserving IDs and remapping conflicts; handles duplicates safely without overwriting existing data.
  - Verifies destination records/totals and reports success/errors; uploads never overwrite existing files (identical skipped, conflicts renamed).
- **`tests/test_reorg_migration.py`** covering the new layout, legacy export/import, direct `.db` merge/duplicate handling, JSON import and Alembic path.
- **Play-counter and duplicate-attempt regression tests** (`tests/test_play_counts.py`).
- **Full UI localisation dictionary** (`website/static/js/i18n-data.js`, `website/static/js/i18n.js`):
  - Expanded the translation catalogue from 36 hand-written strings to **2,374 UI keys across all 24 languages** (Spanish, French, Italian, German, Irish, Portuguese, Dutch, Polish, Russian, Ukrainian, Arabic, Urdu, Pashto, Persian, Hindi, Bengali, Chinese, Japanese, Korean, Indonesian, Malay, Turkish, Vietnamese).
  - Extracted strings from the full SPA template (landing, tools, forms, modals, legal/info pages, tutorial, settings) and JS UI messages/tool registry, with curated overrides for core navigation/settings labels.
  - Technical/maths tokens (`sin`, `cos`, `tan`, `PNG`, `qf_*`, etc.) are excluded so they stay untranslated.

### Changed

- **New folder structure**:
  - `templates/` + `static/` → `website/templates/` + `website/static/` (URLs stay `/static/...`).
  - `migrations/` + `alembic.ini` → `database-updates/` (Alembic remains the migration system; run with `python3 -m alembic -c database-updates/alembic.ini upgrade head`).
  - Account/auth/OAuth code moved into `app/accounts/` (`auth.py`, `oauth.py`, `api_auth.py`, `api_oauth.py`, plus `migration.py`); all imports and tests updated.
  - Runtime data `var/` → `data/` (`data/database/`, `data/uploads/`, `data/backups/`, `data/logs/`, plus preserved `data/legacy-data/`). Existing users, quizzes, results, backups and legacy data were moved without deletion; a pre-reorg backup was added to `data/backups/`.
  - `improvements pdfs/` → `improvement-list/ideas/`; screenshots → `improvement-list/ui-bugs-and-screenshots/`; added tracked `improvement-list/` folders (`ideas/`, `requested-features/`, `completed/`, `ui-bugs-and-screenshots/`) and README.
- `.env`/`.env.example`, `run.sh`, `app/config.py`, `app/db.py`, Pocket TTS log path and docs updated for `data/`; `.gitignore` now excludes private `data/` and tracks `improvement-list/`.
- README updated with the new project layout, upgrade/update workflow and Alembic command.
- **Translation engine now translates everything visible**:
  - Translates text nodes and `placeholder`, `title`, `aria-label`, `alt`, input button values, `<option>` labels, document title and meta description.
  - Covers all views, modals, toasts, custom dropdown menus and landing preview content (removed old `.lp-preview` exclusion).
  - Normalises whitespace when matching, handles dynamic DOM insertions/changes, re-translates open controls on language switch, and refreshes dropdown labels.
  - RTL (`dir="rtl"`) continues for Arabic, Urdu, Pashto and Persian.
- PWA cache renamed `quizforge-pwa-v3.1.2`; assets cache-busted to `app.css?v=25`, `app.js?v=32`, `core/tools.js?v=32`, `i18n-data.js?v=1`, `i18n.js?v=3`.

### Fixed

- **Pocket TTS startup crash** (`run.sh`, `VOICE.md`, `.env.example`):
  - `tokenizers` 1.x removed `Tokenizer.get_vocab_size()`, which pocket-tts 4.x still calls while loading its model (`AttributeError` in `pocket_tts/modules/text_conditioner.py`).
  - Install commands now pin `tokenizers<1` alongside `pocket-tts` (CPU PyTorch index) and `uvx`/`uv` use `--with "tokenizers<1"`.
  - `run.sh` detects an incompatible installed tokenizers version and automatically installs `tokenizers<1` before starting Pocket TTS; if startup still fails, the log hint points to the fix.
- **Quiz play counts were wildly inflated** (`app/services/quizzes.py`, `website/static/js/app.js`):
  - Attempt sync (`record_attempt`) no longer increments `quiz.plays`; plays are counted exactly once by `POST /api/v1/quizzes/{id}/play`.
  - Frontend `startPlay` calls the play endpoint once and applies the authoritative server count; offline/private plays fall back to one local increment synced with `max()` (never additive).
  - Attempts created in the browser now include a stable `id`; attempts synced without an id get a deterministic hash id on the server, so repeated syncs no longer duplicate attempts or inflate play counts.
- **Dashboard Edit/Delete buttons were squashed into overlapping circles** (`website/static/css/app.css`, `website/templates/index.html`):
  - Icon-only back-arrow styling was scoped from `.btn-icon` to `.btn-back`; the six back buttons now use `.btn-back`, leaving text buttons like Edit/Delete normal.
- **Study tab could show stale tools list**: `core/tools.js` is now cache-busted (`?v=32`) alongside the other assets, ensuring the HOT **Learn Anything** tool appears.
- **Localisation test coverage** added in `tests/test_phase5.py` (2,000+ keys, all 24 languages, core labels, excluded maths/code tokens, script wiring).

### Tests

- Full pytest suite: **323 passed**.
- `upgrade.sh` / `update.sh` verified end-to-end: legacy export, package import, direct SQLite merge with ID preservation, JSON import, duplicate-safe re-import and destination backup creation.
- Pocket TTS/play-counter/UI/cache/localisation tests updated and passing.

---

## Version 3.1 — Learn Anything (HOT), study streaks & days-off rewards (2026-12-27)

Major feature update. Version bumped to `3.1.0`.

### Added

- **Learn Anything — top HOT tool** (`static/js/core/tools.js`, `templates/index.html`, `static/js/app.js`, `app/api/learning.py`, `app/services/learning_tools.py`):
  - Pinned first in the Tools launcher with a highlighted **HOT** card, custom icon, and `/tools/learn-anything` route.
  - Type any topic — languages, coding, maths, science, music, business, exam prep — choose a level and optional goal, and generate a cheat sheet.
  - Result includes an overview, structured cheat-sheet sections, key terms, worked examples, practice questions with answers, memory hooks, next steps, and provider badge.
  - Actions: copy Markdown, download `.md`, save sheets locally (up to 30), reopen/delete saved sheets.
  - New `POST /api/v1/tools/learn-anything` endpoint with AI generation plus a deterministic local starter sheet for coding, languages, and general subjects.
- **Study streak + non-expiring rewards** (`templates/index.html`, `static/js/app.js`, `static/css/app.css`):
  - Tracks consecutive **days studied** (any recorded study activity, backfilled from existing activity/attempt history) and shows a dashboard streak panel with an animated coloured fire.
  - **54 milestone tiers** every 7 days from 7 through 364, then 365 and 366.
  - Days-off rewards: 7→3, 14→7, 21→10, then +3 days off every 7-day milestone through 364→157; 365→160; 366→163.
  - Fire colours progress through Normal fire, Orange-red, Red, Red-purple, Purple, Dark purple, Royal blue, Cyan, White/Ice, Gold, Platinum, Diamond, Neon blue, Cosmic purple, Rainbow/prismatic, Electric blue, Emerald green, Neon green, Turquoise, Silver, Rose gold, Crimson, Violet, Midnight purple, Arctic blue, Glacier cyan, Emerald blue, Aurora green, Solar orange, Molten red, Cosmic pink, Nebula purple, Starlight silver, Celestial blue, Royal gold, Aurora purple, Plasma cyan, Hyper red, Obsidian purple, Diamond white, Solar gold, Cosmic blue, Spectral green, Nebula pink, Infinity purple, Celestial gold, Quantum blue, Supernova red, Galaxy purple, Legendary rainbow, Prismatic, Ultimate rainbow/prismatic, Eternal rainbow and Immortal prismatic.
  - Every milestone reward is stored in **Dashboard → Streak rewards**, never expires, and is optional to use.
  - Using a reward books days off without breaking the streak; the streak count stays at the days actually studied, and covered days bridge the gap until the next study day.
  - Reward cards show colour swatch, milestone, earned date, used date and a **Use** button; dashboard shows current tier, best streak, next milestone and active days-off status.
  - Reduced-motion safe flame animation.
- **`tests/test_phase31.py`** covering Learn Anything local/AI-parser/API/HOT placement and all streak tier, reward, colour, dashboard and freeze-bridge rules.

### Changed

- App version `3.1.0`; README version and tool count (54 tools) updated.
- PWA service-worker cache renamed `quizforge-pwa-v3.1.0`.
- Assets cache-busted to `app.css?v=24`, `app.js?v=31`.
- Dashboard now renders the streak panel above My Quizzes / Activity.
- `addActivity` records the current day for the global study streak.

### Tests

- Full pytest suite: **315 passed**.
- `node --check` passed for `app.js`, `i18n.js`, `core/tools.js`, `sw.js`.
- jsdom harness: 63/63 custom dropdowns enhanced; streak logic verified for 7/14-day rewards, 3/7/10/13/16/157/160/163 days-off values, freeze bridging, reward use and tier colours; no JS errors.

---

## Version 3.0.7 — Major UI revamp, Pocket TTS, whisper.cpp STT, PWA & bug fixes (2026-12-27)

Major release focused on reliability, polish, and the complete voice/study
experience. Version bumped to `3.0.7`.

### Added

- **Pocket TTS voice system** (`app/api/tts.py`, `run.sh`, `VOICE.md`, `static/js/app.js`):
  - Server-proxied Pocket TTS voices on the paired port (QuizForge `:8000` → Pocket TTS `:8001`; dev `:3001` → `:3002`).
  - CPU-only install path documented and wired into `run.sh` (`--extra-index-url https://download.pytorch.org/whl/cpu`; `uvx --index ...`).
  - Health-gated voice catalogue, custom dropdown voice picker, default English (US) voice, and playback rate/pause/resume.
  - **Browser TTS removed completely**: all read-aloud paths (Tutor, Visual Tutor, Mock Oral, OTranslator, Podcasts, flashcards, exams) now use Pocket TTS only; legacy saved browser voices are cleared.
- **whisper.cpp speech-to-text** (`app/services/stt.py`, `app/api/stt.py`, `STT.md`, `.env.example`):
  - New `GET /api/v1/stt/status` and `POST /api/v1/stt/transcribe` endpoints.
  - Browser records 16 kHz mono 16-bit WAV via Web Audio and uploads it for server-side transcription; validated, size/duration capped, rate-limited, temp files deleted.
  - Wired into Lecture transcription (12-second chunks), OTranslator oral exam, and Mock Oral dictation, replacing browser speech recognition.
  - `Permissions-Policy` now allows same-origin microphone; CSP allows `blob:` media playback.
- **First-run onboarding tutorial** (`templates/index.html`, `static/js/app.js`, `static/css/app.css`):
  - 8-step guided tour explaining every app area and tool, shown once per browser.
  - Replayable from **Settings → Getting started → Replay tutorial** (first Settings option).
- **Landing footer info/legal pages**:
  - Resources (Help Center, Blogs, Tutorials), Legal (Terms of Service, Privacy Policy, Cookies Policy), Company (About, Contact).
  - **Links** column with TikTok `@adamtech2024`, YouTube `@adamtech2024-2`, GitHub Quizforge, and GitHub Adamtech2024.
- **Expanded exam catalogue and Past Papers browser** (`app/services/exam_catalog.py`, `/api/v1/public/exams`, `/api/v1/public/past-papers`):
  - 65 exam boards across 12 regions, ~2,720 indexed board/subject/year past-paper entries linking to official archives.
  - Filters for region, board, subject, year, and search; launch practice or analysis from each card.
- **Whiteboard AI** (`/api/v1/tools/whiteboard-ai`, `app/services/converse.py`, whiteboard UI):
  - Chat with a teacher that draws and writes on the whiteboard with animated actions, persisted chat, and local fallbacks for equations/geometry/general prompts.
- **Localisation** (`static/js/i18n.js`, Settings → Appearance):
  - 24 interface languages including Spanish, French, Italian, German, Irish, Portuguese, Arabic, Urdu, Pashto, Hindi, Bengali, Chinese, Japanese, Korean, Indonesian, Malay, Turkish, Russian, Ukrainian and Vietnamese.
  - RTL support (`dir="rtl"`) for Arabic, Urdu, Pashto and Persian; language persists locally.
- **Polished PWA** (`static/manifest.json`, `static/sw.js`, `static/icons/*`, `templates/index.html`, `static/js/app.js`):
  - Installable by default with manifest link, theme/apple meta tags, 192/512/maskable PNG icons, apple-touch icon, new lime brand favicon, app shortcuts, and install prompt handling (`beforeinstallprompt`, `appinstalled`).
  - Network-first service worker with cached shell, branded offline page, offline quiz-attempt queue and auto-sync.
  - Settings “App & Offline” card with install status/button, replacing the old Unstable Dev opt-in toggle.

### Changed

- **Major UI revamp**: Electric Lime (`#C6FF3D`) on `#0A0A0B` dark / `#F5F4EF` light, new landing page sections, motion/reveal layer, reduced-motion support, and refreshed tool views.
- **Custom dropdowns rewritten** (`static/js/app.js`, `static/css/app.css`):
  - Menus are portalled to `<body>` with fixed viewport positioning, flip upward when needed, clamp inside the viewport, and reposition on scroll/resize.
  - Fixed clipping inside overflow/stacked containers; added ARIA states, keyboard navigation, dynamic option refresh, and orphan-menu cleanup.
- Landing page only lists exam boards with real content; Study launcher provider-disclosure block removed.
- Assets cache-busted to `app.css?v=23`, `app.js?v=30`, `i18n.js?v=2`.

### Fixed

- **Tutorial and modal X buttons were invisible** — `.modal-close` was an empty button with no icon; added a CSS-drawn X.
- **Blank back buttons** on flashcards, quiz play, exam, match, speed and memory screens — added a visible back-arrow icon and accessible labels.
- **Flashcard answer/options overlapped the Again/Hard/Good/Easy rating buttons** — front/back faces now share a CSS grid cell so tall cards grow instead of overflowing.
- Other empty buttons: custom question count now says **Custom**; community composer close button shows **×**.
- Speaker/read-aloud icons now visible; Pocket TTS audio playback respects CSP `media-src blob:`.
- Settings language/voice dropdown widths fixed across mobile and tablet.
- `run.sh` Pocket TTS startup now uses CPU PyTorch index, detects project/user local binaries, and reports clear install instructions when unavailable.

### Tests

- Added `tests/test_phase5.py` (phase 5 features), `tests/test_tts.py` (Pocket TTS proxy/health/run.sh CPU install), `tests/test_stt.py` (whisper.cpp service/API/frontend), and `tests/test_phase307.py` (version, PWA, icons, footer links).
- Full pytest suite: **310 passed**.
- `node --check` passed for `app.js`, `i18n.js`, `core/tools.js`, and `sw.js`; `run.sh` syntax checked under both `sh` and `/system/bin/sh`.

---

## Version 3.0 — Bold Gold UI, Custom Dropdowns, Explore Search, Mobile Consistency & Runner Flags (2026-12-26)

Major UI and usability release. Most known usability bugs fixed, with a bolder
gold-on-obsidian identity, fully custom form controls, responsive consistency
across every view, and a more reliable launcher. Version 3.1 polish follows.

### Added

- **Bold Gold 2026 UI layer** (`static/css/app.css`, `templates/index.html`, `static/js/app.js`):
  - Stronger hierarchy while preserving the dark obsidian + gold identity, Playfair Display / DM Sans typography, and restrained palette.
  - Gold highlight block in the hero title, gold-accented eyebrow, quiet gold marquee band, firmer card borders, pill navigation, gold active pills, and calmer hover states across all 41 tool views.
  - Scroll-reveal sections with `prefers-reduced-motion` support, skip-to-content link, `:focus-visible` gold outlines, `aria-live` toasts and search counts.
- **Explore search, sort, count and empty state** (`templates/index.html`, `static/js/app.js`, `static/css/app.css`):
  - Search across title, description, author, category and tags.
  - Sort by Newest, Most played, Most liked, or Title A–Z.
  - Live result count, extra category pills (Programming, Geography, Business, Medicine), and an empty state with **Clear search & filters** and **+ Create quiz** actions.
- **Custom themed dropdowns** (`static/js/app.js`, `static/css/app.css`):
  - Replaces every native `<select>` (static templates and dynamically rendered selects via `MutationObserver`) with a dark gold button + menu, checkmarked selection, and full keyboard navigation (`↑/↓`, `Home/End`, `Enter/Space`, `Esc`).
  - Keeps the original `<select>` hidden in the DOM as the value holder and fires `change`, so all existing `onchange` handlers and tool logic keep working. `.qf-no-custom` opts out; a styled native fallback is included.
- **Mobile consistency pass** (`static/css/app.css`):
  - One responsive ruleset for grids (including inline-style grids), 44px touch targets, 16px inputs (no iOS zoom), horizontally scrollable tables and filter/pill rows, bottom-sheet modals, and a floating card-style mobile menu.
  - Fixed the mobile hamburger button: previously an unstyled native white button; now a 44×44 dark/gold bordered button with gold bars that animate into an **X** when open.
- **Accessible interactions** (`templates/index.html`, `static/js/app.js`):
  - Semantic `<button>` elements for category pills and the burger menu, keyboard-activatable quiz cards, ARIA menu/card state, and `Escape` closes modals, custom dropdowns and the mobile menu.
- **Runner CLI flags** (`run.sh`):
  - `--port <n>` / `-p <n>` and `--host <addr>` / `-H <addr>` overrides (also `--port=` / `--host=`), `--help`, and validation for invalid ports/unknown arguments.

### Changed

- `run.sh` shebang changed to POSIX `#!/bin/sh` (`set -eu`) so `./run.sh` works on both Termux (no `/usr/bin/env`) and Linux; `APP_HOST=0.0.0.0` exposes the app to the LAN and tunnel.
- Cache-busting updated: `app.css?v=6`, `app.js?v=10`.
- App version bumped to `3.0.0`; README version updated.

### Fixed

- Mobile hamburger rendered as a browser-default white button with low-contrast lines.
- Native `<select>` controls clashed with the dark/gold UI across tool views and dynamic panels.
- Explore had no search, sort, count or useful empty state; filter pills now scroll cleanly on narrow screens and support additional categories.
- Tool views broke or cramped on mobile (grids, settings/admin rows, tables, modals, tabs) — now governed by a consistent responsive layer.
- `./run.sh` failed to execute directly on Termux and could not override host/port for LAN or alternate-port deployments.

### Deployment Notes

- App and site connector were verified live: LAN `http://192.168.0.10:3001/health` → 200 and `https://quizforge-dev.tunnelmy.app/health` → 200 after updating the DietPi Pangolin CLI to 0.24.3 and restarting `pangolin-site.service`.
- For the dev tunnel deployment, set `APP_BASE_URL=https://quizforge-dev.tunnelmy.app` and an online Pangolin site target pointing at the running app (for example `http://127.0.0.1:3001` on the same host).

### Tests

- `python3 -m pytest -q` → **260 passed**.
- `node --check static/js/app.js` → clean.
- Live smoke on the LAN app: home, CSS and JS assets 200, with custom dropdown and mobile styles served.

---

## Version 2.3 — Study Hub, AuTron Horizon, Exam Gallery, Feynman Lab & AI Tutor Voice (2026-12-20)

### Added

- **AuTron Study Hub (`study-hub`)** (`static/js/core/tools.js`, `templates/index.html`, `static/css/app.css`, `static/js/app.js`):
  - One-upload study workspace where pasted notes, extracted files (`/api/v1/ai/upload`), or fetched web/YouTube URLs (`/api/v1/tools/summarize`) are saved as study packs (`localStorage`) and launched directly into **Notes**, **Summary**, **Feynman Lab**, **AI Tutor**, **Visual Tutor**, **AI Mindmap**, **Presentation**, **Podcast**, **Study Roadmap**, **AuTron Horizon**, **Lecture**, or **Quiz / Cards**.
- **AuTron Horizon (`horizon`)** (`app/schemas.py`, `app/services/tools.py`, `app/api/ai.py`, `static/js/core/tools.js`, `templates/index.html`, `static/css/app.css`, `static/js/app.js`):
  - Mastery ladder and guided worksheet generator across 6 themed worlds (`Foundations`, `Core Rules`, `Connections`, `Analysis`, `Synthesis`, `Mastery`) and 4 stages (`First encounter`, `Build the rule`, `Mixed practice`, `Fluent recall`), supporting Grade 1–12 and exam pathways with expandable hints, model answers, level progression, and local mastery tracking.
  - New endpoint: `POST /api/v1/tools/worksheet` (`WorksheetIn`, `local_worksheet`, `worksheet_prompt`, `parse_worksheet`) with full local fallback.
- **AuTron Exam Gallery (`exam-gallery`)** (`static/js/core/tools.js`, `templates/index.html`, `static/css/app.css`, `static/js/app.js`):
  - Searchable, region-filterable catalogue of 12 major exam boards (`GCSE`, `A-Level`, `IB Diploma`, `AP`, `SAT`, `ACT`, `Leaving Cert`, `Junior Cycle`, `JEE`, `NEET`, `Abitur`, `Baccalauréat`) with one-click launches into **AuTron Horizon** worksheets, **Study Roadmaps**, and **AI Tutor** exam-coach mode.
- **Feynman Lab (`feynman`)** (`app/schemas.py`, `app/services/tools.py`, `app/api/ai.py`, `static/js/core/tools.js`, `templates/index.html`, `static/css/app.css`, `static/js/app.js`):
  - Plain-English explanation auditor that scores Clarity, Simplicity, and Completeness, flags unexplained jargon and missing concepts (with optional reference-note grounding), suggests analogies, provides a tightened plain-English rewrite, and keeps saved review history.
  - New endpoint: `POST /api/v1/tools/feynman` (`FeynmanIn`, `local_feynman`, `feynman_prompt`, `parse_feynman`) with full local fallback.
- **YouTube Summariser directory alias (`youtube-summarizer`)** (`static/js/core/tools.js`):
  - Added a dedicated registry entry routing to `summarize` so YouTube summarisation is directly discoverable in the Tools directory.
- **AI Tutor voice read-aloud & pace control** (`templates/index.html`, `static/js/app.js`):
  - Added a **Read reply** button and speaking pace selector (`0.75×`, `0.85×`, `1.0×`, `1.2×`, `1.4×`, persisted to `qf_tutor_voice_rate`) using browser `speechSynthesis`.

### Tests

- Added `tests/test_study_improvements.py` covering `local_feynman`, `parse_feynman`, `POST /api/v1/tools/feynman`, `local_worksheet`, `parse_worksheet`, `POST /api/v1/tools/worksheet`, tool registry entries, and view/control IDs.
- Verified with `node --check static/js/core/tools.js && node --check static/js/app.js`, `python3 -m py_compile`, and direct smoke assertions on the local services and parsers. Full `pytest` requires the Pydantic v2 environment (this Termux Python has Pydantic v1).

---

## Version 2.2 — Gemini 3.1 default, Classroom push-back, Bulk I/O, Question Bank, Rich Math, Ops & Unstable Dev PWA (2026-12-19)

### Changed

- **Single AI engine chain** (`app/config.py`, `app/services/ai.py`, `app/main.py`, `templates/index.html`, `static/js/app.js`):
  - Removed the two-option OpenRouter/Gemini picker and `qf_ai_provider` cookie override (including the old boot-time `selectProvider('openrouter')`).
  - Default provider order is now **Gemini → OpenRouter → Ollama**, with default Gemini model switched to **`gemini-3.1-flash-lite`**.

### Added

- **Google Classroom grade push-back** (`app/services/gclass.py`, `app/api/gclass.py`, `static/js/app.js`):
  - Added `scale_local_to_google`, `patch_student_submission_grade`, and `POST /api/v1/gclass/classrooms/{classroom_id}/assignments/{assignment_id}/push-grades` to push locally graded scores back to Google Classroom (with optional `draftOnly` mode).
  - Added **⬆️ Push grades** button on posted assignments in the teacher Classroom view.
- **Student "My assignments" dashboard** (`app/api/classrooms.py`, `templates/index.html`, `static/js/app.js`):
  - Added `GET /api/v1/classrooms/my-assignments` across all joined classrooms with due dates, overdue flags, grades, feedback, and summary counts.
  - Added **📋 My assignments** tab in Classrooms with one-click **Start quiz** action.
- **PWA & offline quiz queue — Unstable Dev** (`static/manifest.json`, `static/sw.js`, `templates/index.html`, `static/js/app.js`):
  - Marked explicitly as **Unstable Dev** and **off by default** (opt-in toggle in Settings); service worker is not auto-registered unless opted in.
  - Adds `localStorage`-backed offline attempt queue (`qf_offline_queue`) with auto-flush on reconnect and manual **Sync queue** button.
- **Bulk import/export** (`app/services/bulk_io.py`, `app/api/bulk_io.py`):
  - Zero-dependency stdlib exporters & importers for **JSON**, **CSV**, **Quizlet TSV**, **Anki TSV**, and **Anki `.apkg`** (`GET /api/v1/quizzes/{quiz_id}/export`, `POST /api/v1/quizzes/import-bulk`, `POST /api/v1/quizzes/import-file`).
- **Question bank, tags & weak-spots quiz builder** (`app/api/bank.py`):
  - Added `GET /api/v1/bank/tags`, `GET /api/v1/bank/questions`, and `POST /api/v1/bank/weak-spots-quiz` to reuse questions across quizzes and generate randomized review quizzes from missed attempts.
- **Lightweight Markdown + KaTeX rendering** (`templates/index.html`, `static/js/app.js`):
  - Added deferred KaTeX assets and XSS-safe `renderRichText()` supporting inline code, bold/italic, line breaks, `$...$`, and `$$...$$` with graceful fallback.
- **Ops health & automated SQLite backups** (`app/services/backups.py`, `app/api/admin.py`, `app/main.py`, `templates/index.html`, `static/js/app.js`):
  - Safe online daily SQLite backup via `sqlite3.backup()` with rotation (`keep=14`) in `var/backups/`.
  - Added `GET /api/v1/admin/health` (DB size, disk free space, active sessions, totals, AI provider chain status, backup summary) and `POST /api/v1/admin/backup`.
  - Added **Server Health & Backups** card in the Admin Panel.

### Note on Security & Polish

- Items 1–3 (encrypting Classroom tokens at rest, tightening CSRF header requirement, and Alembic migrations for `gclass_*`) were intentionally left untouched for the owner to implement separately.

---

## Patch 18 — Conversion landing, OG share cards, Google Classroom (2026-12-18)

### Added

- **Conversion-focused landing page** (`templates/index.html`,
  `static/js/app.js`, `static/css/app.css`): rewritten hero, no-signup
  interactive demo with sample questions and instant scoring, 41-tool showcase
  with category filters, how-it-works flow, and separate student/teacher
  tracks. Keeps the flat dark-obsidian/gold design system (1px borders, no
  glow, no lift). Inline SVG favicon `static/favicon.svg`; meta/OG tags in the
  shell.
- **OG share/result cards** (`app/services/og.py`, `app/api/og.py`):
  - `GET /api/v1/og/quiz/{quiz_id}.png` — public quiz card (id or share slug).
  - `GET /api/v1/og/result.png?quiz=&score=&total=&player=` — result card.
  - `GET /api/v1/og/brand.png` — default brand card.
  - Rendered with Pillow using bundled OFL fonts in `static/fonts/`
    (Playfair Display + DM Sans with license texts), cached PNGs, ETag/304,
    long `Cache-Control`, rate-limited under the `og` bucket. Returns 503 when
    Pillow is unavailable. `pillow>=10,<14` added to `requirements.txt`.
- **Per-quiz share pages + meta injection** (`app/services/meta.py`,
  `app/main.py`): `GET /quiz/{quiz_id}` renders the SPA with quiz-specific
  title/description/OG image; `_render_index` injects escaped meta tags.
  Results screen has **📸 Share Result Card** (Web Share API on mobile, image
  URL fallback).
- **Two-way Google Classroom integration** (`app/services/gclass.py`,
  `app/api/gclass.py`, `app/api/classrooms.py`, models, `app/oauth.py`):
  - Separate offline OAuth grant with Classroom scopes, PKCE, signed
    `qf_gclass` state cookie, callback at `/api/v1/gclass/callback`; gated by
    `GOOGLE_CLASSROOM_ENABLED` (default `false`).
  - Link/unlink a local class to a Google course; import Google students
    (matched to local accounts by email, otherwise manual members); post/update
    assignments as Google coursework (title, description with quiz link + join
    code, due date, points, `PUBLISHED`/`DRAFT`); sync completion state, late
    flags, and grades back into `ClassroomSubmission` without downgrading
    locally graded work.
  - New tables only: `gclass_connections`, `gclass_course_links`,
    `gclass_roster_links`, `gclass_coursework`, `gclass_submissions`.
    Disconnect/unlink deletes only Google mappings — local classes, rosters,
    assignments, and grades survive.
  - Teacher classroom detail exposes `gclass` link + per-assignment mapping;
    Classrooms UI adds a Google Classroom bar, course link panel, Import
    Google roster, Post to Google Classroom, Update post, and Sync grades
    actions.

### Changed

- `app/auth.py` / `app/oauth.py`: token exchange refactored to return the full
  token payload (`exchange_code_full`), plus `refresh_access_token` and
  Classroom provider/scopes/authorize URL helpers.
- `templates/index.html` asset cache-busting (`app.css?v=4`, `app.js?v=8`).
- `.env.example`, `OAUTH.md` §12, and `README.md` document Google Classroom
  setup, scopes, redirect URI, and share-card requirements.

### Fixed

- Resolved pre-existing API-v1 regressions surfaced by running the full suite
  on the i7:
  - `app/api/ai.py`: restored the `_check_rate` alias used by 29 call sites in
    surveys, converse, research, media, mailings, courses, parent, community,
    study rooms, and live quiz (was raising `AttributeError`/500).
  - `app/main.py`: CSRF middleware now guards ambient cookie sessions only;
    explicit valid `Authorization: Bearer` requests and anonymous public
    endpoints (tools, survey responses, live-quiz joins, note shares, public
    course enrolment) are no longer rejected with 401, while cookie sessions
    still require a matching CSRF token. A valid bearer is no longer tripped
    by a stale/other-user CSRF cookie.
  - `app/auth.py`: explicit bearer sessions take precedence over ambient
    cookies (cookie remains fallback), so per-request identity cannot be
    masked by another user's cookie jar entry.
  - `tests/test_oauth.py`, `tests/test_courses.py`, `tests/test_auth.py`,
    `tests/test_sync.py`: updated stale `/auth/...` test URLs, redirect-URI
    expectations, router-prefix assertion, skipped-quiz sync expectation, and
    cleared refreshed cookies before checking a revoked bearer token.
  - `.env.example` and `OAUTH.md` redirect URIs now point at
    `/api/v1/auth/{provider}/callback`.

### Tests

- `tests/test_gclass.py` (10 tests) covers pure payload/grade mapping,
  OAuth connect/callback, token refresh + reauth, link permissions, roster
  import idempotency, post/update/repost, grade sync/downgrade protection, and
  relink/unlink/disconnect.
- Google Classroom router integration exercised end-to-end in the sandbox via
  a mini FastAPI app with a mocked Classroom service (passed); landing demo
  Node test harness 11/11 passed; `node --check static/js/app.js` and
  `python3 -m py_compile` clean. Full `pytest` run happens on the target i7
  (sandbox has Pydantic 1.10 while `requirements.txt` requires 2.x).

---

## Patch 17 — Study Rooms, Live Quiz (2026-11-12)

Tag: `patch-17`

The last two realtime tools are live, using plain HTTP polling persisted in
SQLite — no WebSocket server, no Redis, no external service. **👥 Study Rooms**
gives any signed-in user a co-study space with chat, shared notes, a group
timer, and shared goals. **🎯 Live Quiz** gives a host a join-code game with a
live leaderboard that even guests can play without an account. Both work with
no AI key.

### Added

- **Study Room data** (`study_rooms`, `study_room_members`,
  `study_room_messages`, `study_room_tasks`): new tables only, so users,
  quizzes, attempts, classrooms, courses, community posts, and mailings are
  untouched. Join codes are 6 characters, messages and goals are ordered, and
  presence is a heartbeat timestamp refreshed on every state poll.
- **Study Room API** (`app/api/study_rooms.py`, `app/services/study_rooms.py`):
  - `GET /api/study-rooms` — open rooms plus the rooms you belong to, with
    member/online counts and the latest message preview.
  - `POST /api/study-rooms`, `POST /join`, `POST /{id}/leave`,
    `PATCH /{id}`, `DELETE /{id}` — create, join by code, leave, rename /
    retopic / open-close, and host-only delete.
  - `GET /{id}/state?afterMessageId=N` — one poll returns the room, members,
    new messages, goals, timer, and server time. The cursor only returns
    messages newer than the last one the client saw.
  - `POST /{id}/messages`, `PATCH /{id}/notes`, `POST /{id}/tasks`,
    `PATCH/DELETE /{id}/tasks/{task_id}`, `POST /{id}/timer` — chat, shared
    notes with author/time, goals anyone can add and toggle, and a host-only
    30 s–2 h timer with start / pause / resume / reset.
  - Closed rooms reject new joins but stay readable to existing members;
    deleting a room removes its members, messages, and goals.
- **Live Quiz data** (`live_sessions`, `live_players`, `live_answers`): the
  host's questions are **snapshotted** into the session at creation, so editing
  or deleting the source quiz cannot break a running game.
- **Live Quiz API** (`app/api/live_quiz.py`, `app/services/live_quiz.py`):
  - `POST /api/live-quiz` — snapshot up to 100 questions
    (`mcq`, `tf`, `multiselect`, `fill`, `short`, `numeric`, `cloze`;
    `ordering`/`matching` are skipped) with a 5–300 s per-question timer.
  - `POST /join` — account or guest name; every player gets a secret token.
    Rejoining with a saved token restores the same player slot and score.
  - `GET /{code}/state?playerToken=...` — host lobby/active/final state with
    player and answer counts; players see their own answer and rank, while
    correct answers/explanations are only exposed after reveal or expiry.
  - `POST /{code}/answer` — server-measured speed scoring: 1000 points for a
    correct answer plus up to 500 speed bonus; wrong answers score 0.
    Answers are idempotent per player and question.
  - `PATCH /{code}`, `POST /{code}/start|next|reveal|finish`,
    `POST /{code}/players/{id}/remove`, `DELETE /{code}` — host controls,
    kick, and delete. Text answers are trimmed/casefolded; numeric answers
    compare as floats; multiselect is order-independent.
  - `GET /api/live-quiz/mine` — recent hosted and joined games.
- **Front end** (`templates/index.html`, `static/js/app.js`,
  `static/css/app.css`):
  - `view-study-rooms` — room browser, create/join panels, member presence,
    chat, autosaved shared notes, group timer, shared goals, copy-code,
    close/reopen, leave, and delete.
  - `view-live-quiz` — hosted-game list, quiz picker, timer selector, join by
    code with an optional name for guests, lobby player list, question stage
    with option locking and reveal/counts/explanation, host controls, live
    sidebar leaderboard, final podium, kick, and copy-code.
  - Study Rooms polls every 3 s and Live Quiz every 2 s while their view is
    open; both stop polling on leave/view change to keep the phone and the
    server idle when not in use.
  - Flipped `study-rooms` and `live-quiz` to `status: "live"` (live tools:
  39 → 41 of 41; 0 still “soon”).

### Fixed

- **Shared notes and goal edits sent POST to PATCH-only endpoints.** Saving
  notes or toggling a goal now uses `PATCH`, matching the API.
- **A live answer did not update the player's score until the next poll.** The
  answer response's score is applied immediately.
- **Kicked players kept polling a game they no longer belonged to.** A removed
  player token is cleared and the player is returned to the lobby with a
  message.
- **The live countdown trusted the server's absolute deadline**, so a phone
  whose clock was off could show the wrong time. The client now derives its
  deadline from `secondsRemaining` on each poll.
- **Study Room chat bubbles had no author name.** State and send responses now
  resolve display names for the messages they return.
- **The final leaderboard only appeared in the sidebar.** It now also renders
  in the final panel, and finished games stop polling.

### Tests

- `241 passed` backend tests (was 230): `tests/test_study_rooms.py` (5) covers
  create/join/closed rooms, chat cursors, notes, goals, timer permissions, and
  host-only delete; `tests/test_live_quiz.py` (6) covers guest tokens, question
  snapshotting, scoring/idempotent answers, reveal gating, host permissions,
  kicking, and final leaderboards.
- linkedom DOM harness (588 checks) and async harness (267 checks) both
  all-pass, including room lobby/room rendering, chat, notes, goals, timer,
  and the full live lobby → question → reveal → next → final flow.
- `node --check` clean on `app.js` and `tools.js`; `css-tree` parses
  `app.css`; 905 element ids, no duplicates; every inline handler resolves.
- Live smoke (uvicorn, Bearer tokens): two real accounts created a room,
  joined by code, exchanged chat, saved notes, added and completed a goal,
  started/paused the host timer (member got 403), closed the room (rejoin got
  400), hosted a 3-question game, a guest joined with a token and answered
  MCQ/TF/text correctly, duplicate answers were idempotent, reveal/next/finish
  worked, the final leaderboard and rank were correct, finished games rejected
  answers, non-hosts could not kick, and both room and game deleted. LAN
  `http://192.168.0.201:8000` returned 200. Smoke users and rows were deleted.

### Revert

```bash
git revert patch-17
```

Or reset to Patch 16:

```bash
git reset --hard patch-16
```

Reverting removes both tools, their endpoints, views, scripts, and styles, and
restores the registry entries to `"soon"`. The seven new tables remain until
dropped manually; existing users, quizzes, classrooms, courses, community
posts, and mailings are untouched.

---

## Patch 16 — Community (2026-11-12)

Tag: `patch-16`

One social space for the whole site, with no AI key and no external service:
**💬 Community** gives every visitor a public feed of discussions, links, images
and polls, signed-in posting and voting, one level of threaded replies, derived
badges, reports, and a moderator queue. Reading is public; writing is free for
any signed-in account.

### Added

- **Community data** (`community_posts`, `community_replies`,
  `community_likes`, `community_poll_votes`, `community_reports` tables):
  new tables only, so existing users, quizzes, attempts, classrooms, and courses
  are untouched. Likes and poll votes are unique per user; reply counts are
  recomputed from visible replies after every write.
- **Public reads** (`app/api/community.py`):
  - `GET /api/community/feed` — newest or top, optional `tag` and `kind`
    (`text` / `poll`) filters, offset/limit paging, pinned posts first.
  - `GET /api/community/tags` — top 20 tags with counts.
  - `GET /api/community/profile/{username}` — post/reply/like/poll stats,
    derived badges, and the five most recent posts.
  - `GET /api/community/posts/{id}` — the post plus every visible reply;
    authors and moderators can still open hidden or removed posts.
- **Writing**:
  - `POST /api/community/posts` — discussion or poll, title/body, up to 8
    normalised tags, optional link and image URL, and 2–6 poll options.
  - `PATCH/DELETE /api/community/posts/{id}` — author edit and soft delete;
    moderators can delete any post.
  - `POST .../like`, `POST .../vote` — toggle likes, one vote per user with
    vote changing; `POST .../replies`, `DELETE /api/community/replies/{id}`,
    `POST /api/community/replies/{id}/like` — one-level threads (a reply to a
    reply attaches to the top-level parent).
  - `POST /api/community/report` — report a post or reply with a reason and
    note; repeated open reports return `alreadyReported: true` instead of
    duplicating.
- **Moderation**:
  - `GET /api/community/moderation` — open reports with a target preview, plus
    hidden/removed posts.
  - `POST /api/community/moderation/{report_id}` — `hide`, `remove`, `restore`,
    or `dismiss`; resolves the report with who/when.
  - `POST /api/community/posts/{id}/pin` — toggle pinned (pinned posts sort
    first in every feed).
  - `POST /api/community/posts/{id}/status` — moderator `hide`/`remove`/
    `restore` for posts that have no open report (e.g. cleaned up directly
    from the hidden list).
- **Front end** (`templates/index.html`, `static/js/app.js`,
  `static/css/app.css`):
  - `view-community` — New/Top and All/Discussions/Polls toolbars, tag cloud
    and tag filter, composer with discussion/poll tabs, up to six poll options,
    tags, link and image fields, edit mode, and a load-more feed.
  - Post cards show author/profile links, relative time, pinned/status badges,
    tag chips, images, links, poll bars with live percentages, like/reply
    counts, report, edit/delete, and moderator pin controls.
  - Post detail with nested replies, reply-to targeting, reply likes, and a
    sign-in note for visitors.
  - Profile panel with derived badges and stats; moderator panel with report
    actions and a restore list for hidden posts.
  - Flipped `community` to `status: "live"` with `route: "community"` (live
    tools: 38 → 39 of 41; 2 still “soon” — Study Rooms, Live Quiz).
- **Safety**: tags are slugged (`#Bad Tag!` → `bad-tag`), duplicate tags and
  poll options are removed, text is length-capped, and media URLs accept only
  `http(s)` (no `javascript:`/`data:`). Posts 30/hour, replies 60/hour, and
  reports 30/hour per IP.

### Fixed

- **Deleting a parent reply left orphaned children.** Soft-deleting a reply
  now removes its one level of children too, so a thread never shows a nested
  reply whose parent has disappeared. The same cascade applies when a
  moderator hides or removes a reply; restore brings the branch back.
- **Reply counts lagged behind moderation.** The session has `autoflush=False`,
  so recomputing counts before a flush saw the old statuses. Reply create,
  delete, and moderation now flush before recounting.
- **Moderators could not restore a post with no open report.** The queue listed
  hidden posts but every action required a report id. Added the admin
  `POST /posts/{id}/status` endpoint and wired Restore/Remove in the hidden
  list.

### Tests

- `230 passed` backend tests (was 222): `tests/test_community.py` (8) covers
  public reads vs. auth writes, post/feed/tag/pagination, likes and reply
  threading (including parent deletion), poll creation/vote/change, edit and
  delete permissions, reports, duplicate reports, hide/restore/dismiss/pin,
  the direct status endpoint, profile badges, and media/tag cleanup.
- linkedom DOM harness (518 checks) and async harness (228 checks) both
  all-pass, including the new `com*` feed, poll, detail, profile, moderation,
  composer, and edit flows.
- `node --check` clean on `app.js` and `tools.js`; `css-tree` parses
  `app.css`; 834 element ids, no duplicates; every inline handler in
  `index.html` resolves.
- Live smoke (uvicorn): admin + user created text and poll posts, tags were
  cleaned, an unsafe image URL was dropped, public feed/tag/kind/pagination
  reads worked, anonymous writes returned 401, likes toggled, replies nested,
  poll votes changed, a report appeared in the admin queue, hide removed the
  post from public view (404) while the moderator could still read it, restore
  and pin worked, the direct status endpoint removed/restored a post, profile
  badges appeared, deletion returned 404 afterwards, and LAN
  `http://192.168.0.201:8000` returned 200. Smoke users and rows were deleted.

### Revert

```bash
git revert patch-16
```

Or reset to Patch 15:

```bash
git reset --hard patch-15
```

Reverting removes the feed, endpoints, views, and scripts, and restores the
registry entry to `"soon"`. The five new tables remain until dropped manually;
existing users, quizzes, classrooms, courses, and surveys are untouched.

---

## Patch 15 — Classrooms, Parent Portal (2026-11-12)

Tag: `patch-15`

Two linked Phase-4 tools, both entirely local — no AI key, no network calls:
**🧑‍🏫 Classrooms** gives every signed-in user a class with a join code,
roster, assignments, grading, attendance and report cards; **👨‍👩‍👧 Parent
Portal** lets a student invite a parent to follow their progress, pause access,
and share a message thread with the student and their teachers.

### Added

- **Classrooms** (`classrooms`, `classroom_members`,
  `classroom_assignments`, `classroom_submissions`, `attendance_records`
  tables, `app/services/classrooms.py`, `app/api/classrooms.py`):
  - `GET /api/classrooms` — classes I teach and classes I have joined;
    `POST /api/classrooms` — create with an unambiguous six-character code;
    `POST /api/classrooms/join` — join by code (idempotent); `GET
    /api/classrooms/joined` — joined-only list.
  - `GET /api/classrooms/{id}` — one response for both roles: teachers get the
    roster, per-assignment hand-in/grade counts and averages, per-member
    submission values for grading, today's attendance, and the join code;
    students get only their own submissions, report card, and attendance.
    Students never see the join code or another student's marks.
  - `PATCH/DELETE /api/classrooms/{id}`, `POST .../rotate-code` (old code stops
    working immediately), `POST/DELETE .../members` (manual roster entries
    with no account are supported).
  - `POST/PATCH/DELETE .../assignments` — optional due date, points, and an
    optional link to an existing quiz.
  - `POST .../assignments/{id}/submit` — student hand-in, marked `late` when
    past the due date; `POST .../grade` — teacher score, feedback, and status.
  - `GET/POST .../attendance` — daily upsert of present / late / absent /
    excused with a note; `GET .../report-cards` — per-student averages, letter
    grades, assignment rows, and attendance rates.
- **Parent Portal** (`parent_invites`, `parent_links`, `parent_messages`
  tables, `app/api/parent.py`):
  - Students: `GET/POST/DELETE /api/parent/invite` — one reusable active code
    (8 characters), returned unchanged until used or revoked.
  - Parents: `POST /api/parent/link` — redeem a code once (self-linking and
    re-use by another account are rejected; redeeming again as the same parent
    returns the existing link). `GET /api/parent/children` and `GET
    /api/parent/children/{id}` — quiz stats plus every classroom's report
    card. Pausing a link hides all grades from the parent while keeping the
    thread.
  - `PATCH /api/parent/children/{id}` — parents pause/resume; students revoke;
    teachers cannot change access.
  - `GET/POST /api/parent/children/{id}/messages` and `.../messages/read` — a
    thread visible to the parent, the student, and any teacher who owns a
    classroom the student belongs to. Opening the thread marks the other
    side's messages read.
  - Rate-limited code redemption (30/hour) through the existing AI rate-limit
    bucket helper.
- **Front end** (`templates/index.html`, `static/js/app.js`,
  `static/css/app.css`):
  - `view-classrooms` — Teaching / My classes tabs, create and join forms,
    class cards with join codes, and a full detail panel: roster stats, add /
    remove student, assignment builder, expandable grading rows, daily
    attendance grid, and a report-card loader. Students get a hand-in button
    and their own report card.
  - `view-parent-portal` — “As a student” (invite code, copy/revoke, linked
    parents) and “As a parent” (redeem code, children with class counts and
    quiz averages). The child detail shows quiz stats, classroom report cards,
    pause/resume or revoke, and the message thread.
  - Both tools flipped to `status: "live"` with `route: "classrooms"` /
    `route: "parent-portal"` (live tools: 36 → 38 of 41; 3 still “soon” —
    Community, Study Rooms, Live Quiz).
- New tables are created automatically by `init_db()`; no existing table was
  altered, so old users, quizzes, attempts, likes, and activity are untouched.

### Fixed

- **SQLite datetime comparison crash on hand-in.** `assignment.due_at` comes
  back naive from SQLite while `datetime.now(timezone.utc)` is aware, so
  submitting to a dated assignment raised `TypeError`. Added
  `classrooms.as_utc()` and used it for the late check and the attempt
  sort key.
- **Report cards could render into a detached panel.** A background attendance
  reload could re-render the detail while report cards were still loading;
  the loader now re-queries `#cls-reports` after the fetch.
- **Parent cards showed the wrong person.** The student-side “Linked parents”
  list displayed the student and the parent-side “My children” list displayed
  the parent. Both now show the other party, with the right role label.
- Parent report-card member metadata now includes the student's real username
  and display name instead of the anonymous roster fallback.
- **A revoked parent link stays revoked.** Parents can pause and resume, but
  once the student revokes a link the parent can no longer set it back to
  active; a fresh invite code is required. The UI hides Resume on revoked
  links and explains why.
- The parent-list “new” dot now counts only messages from the other side, so
  your own unread-by-them messages no longer flag your own list.

### Tests

- `222 passed` backend tests (was 207): `tests/test_classrooms.py` (9) and
  `tests/test_parent.py` (6) cover auth, create/join/duplicate/archived
  codes, code rotation, manual members, assignment submit → grade → report
  card, attendance upsert and summaries, permission isolation, deletion,
  invite lifecycle, one-time redemption, pause/resume/revoke, cross-role
  messaging, and unrelated-user 404s.
- linkedom DOM harness (462 checks) and async harness (192 checks) both
  all-pass, including the new `cls*` and `par*` flows and their fetch mocks.
- `node --check` clean on `app.js` and `tools.js`; `css-tree` parses
  `app.css`; 805 element ids, no duplicates; every inline handler in
  `index.html` resolves.
- Live smoke (uvicorn): teacher created a class, student joined with the code,
  student submitted, teacher graded (`90%`), report card average matched,
  attendance saved and re-read, parent redeemed an invite, saw the class
  average, messaged the thread (student and teacher both read it), paused
  access (grades disappeared), then the class was deleted; unauth returned
  401; new tables auto-created; LAN `http://192.168.0.201:8000` returned 200.
  Smoke users and rows were deleted.

### Revert

```bash
git revert patch-15
```

Or reset to Patch 14:

```bash
git reset --hard patch-14
```

Reverting removes both tools, their endpoints, views, and scripts, and restores
the two registry entries to `"soon"`. The eight new tables remain until dropped
manually; existing users, quizzes, attempts, courses, and surveys are untouched.

---

## Patch 14 — AuTron Academy Architect, Public Courses (2026-11-12)

Tag: `patch-14`

Two more Phase-4 tools, both with full local fallbacks so neither needs an AI
key: **🏛️ AuTron Academy Architect** turns a brief into a whole course
(outline, then per-lesson content + quiz), and **🏫 Public Courses** publishes
those courses, enrols learners by link, tracks progress, and issues verifiable
certificates. While auditing for this patch I also removed three dead
duplicate functions that had been shadowing their live replacements.

### Added

- **AuTron Academy Architect** (`app/services/academy.py`,
  `app/api/courses.py`):
  - `POST /api/tools/academy/generate` — anonymous, rate-limited (20/hour).
    Strict-JSON outline (title, description, level, category, tags, modules →
    lessons → objectives, minutes) with a deterministic local outline when no
    provider is set. Every response carries `stats`.
  - `POST /api/tools/academy/lesson` — anonymous, rate-limited (40/hour).
    Expands one lesson into `content`, `keyTerms`, `quiz`, and `practice`,
    with a local lesson writer as the fallback.
  - Both normalise the model output (sanitise ids/titles, coerce quiz shapes,
    clamp minutes) and **de-duplicate lesson ids**, so a sloppy model response
    can never collide with progress tracking.
- **Public Courses** (`courses` + `course_enrollments` tables):
  - `GET/POST /api/courses`, `GET/PATCH/DELETE /api/courses/{id}` —
    owner-scoped authoring with a public `slug`.
  - `POST /api/courses/{id}/publish` (requires ≥1 lesson, returns `learnUrl`)
    and `/unpublish`; `GET /api/courses/{id}/roster` — learners, percent done,
    and completion count.
  - `GET /api/courses/public` (catalog), `GET /api/courses/public/{slug}`
    (published only), `POST .../enroll` (anonymous `token`, `user_id` when
    signed in), `POST .../progress`, `GET .../progress/{token}` (resume on
    reload), and `POST .../certificate` (only at 100%).
  - `GET /api/courses/enrolled` (a signed-in learner's courses) and public
    `GET /api/courses/certificate/{code}` verification. Public routes are
    declared before `/{id}`.
  - Lessons are re-checked server-side on every progress write, so an unknown
    lesson id is rejected and progress is always recomputed from the stored
    course.
- **Front end** (`templates/index.html`, `static/js/app.js`,
  `static/css/app.css`):
  - `view-academy` — brief → outline, an editable module/lesson tree, and a
    per-lesson “✨ Write lesson” button; save or save-and-publish the course.
  - `view-courses` — a public catalog and a “My courses” manager
    (publish/unpublish, edit, roster, copy link, delete).
  - `view-course` — the learner page at `/c/{slug}`: accordion lessons, a
    progress bar, self-check quizzes with reveal, and a certificate card.
    `/c/{slug}` deep-links (boot + `popstate`).
  - Progress and the resume token persist in `localStorage`
    (`qf3_course_<slug>`), so a learner can close the tab and continue.
- Both tools flipped to `status: "live"` with `route: "academy"` /
  `route: "courses"` in `static/js/core/tools.js` (live tools: 34 → 36 of 41;
  5 still "soon" — Community, Study Rooms, Live Quiz, Classrooms, Parent
  Portal).

### Fixed

- **Removed three dead duplicate functions** in `static/js/app.js`:
  `quizCardHTML`, `loadDashboard`, and `openDetail` were each defined twice.
  The first (older) copies were unreachable — the later definitions always
  won — and their orphaned helpers `catEmoji` and `timeAgo` went with them.
  Behaviour is unchanged, but the file is now unambiguous.
- **Academy editor can no longer reuse an id.** Adding a module or lesson now
  generates an id that is unique across the whole course (it used to start at
  `m1`, colliding with a generated outline and silently attaching new lessons
  to the wrong module). The editor also re-syncs its counter when loading a
  saved course.

### Tests

- `207 passed` backend tests (was 186): `tests/test_academy.py` (10) and
  `tests/test_courses.py` (11) cover outline/lesson normalising + local
  fallbacks, AI-vs-local paths, authoring CRUD, ownership isolation,
  publish-requires-a-lesson, the catalog, the full enrol → progress → resume →
  certificate flow, roster reporting, `enrolled`, and disabled certificates.
- linkedom DOM harness (426 checks) and async harness (171 checks) both
  all-pass, incl. the new `aca*`, `cr*`, and `crs*` flows.
- `node --check` clean on `app.js` and `tools.js`; `css-tree` parses `app.css`;
  775 element ids, no duplicates; every inline handler in `index.html`
  resolves.
- Live smoke (uvicorn): `/health` → `2.0.0-beta.1`; generate + lesson fall back
  to `provider: "local"`; a course was created, published, listed in the
  catalog, enrolled anonymously, progressed (`50%` → `100%`), resumed, and
  certified (`QF-…` verified with the right name and `100%`); roster reported
  `1/1` finished; unauth writes returned 401; the course was unpublished and
  deleted; new tables `courses`, `course_enrollments` auto-created; LAN
  `http://192.168.0.201:8000` returned 200, then the server was stopped. Smoke
  user and rows were deleted.

### Revert

```bash
git revert patch-14
```

Or reset to Patch 13:

```bash
git reset --hard patch-13
```

Reverting removes both tools and their endpoints, restores the two registry
entries to `"soon"`, and restores the dead duplicate functions. The new tables
are dropped only if you also remove them manually; existing users, quizzes,
attempts, and surveys are untouched.

---

## Patch 13 — AuTron Mailings, Survey & Questions (2026-11-12)

Tag: `patch-13`

Two new Phase-4 tools, both with a full local fallback so neither needs an AI
key: **📬 AuTron Mailings** drafts, schedules, and sends study/class email and
weekly digests, and **📋 Survey & Questions** builds surveys, shares a public
fill link, and analyses responses. This also fixes a long-standing Speed Reader
bug found while auditing the view.

### Added

- **AuTron Mailings** (`app/services/mailings.py`, `app/api/mailings.py`,
  `mail_campaigns` table):
  - `POST /api/tools/mailings/draft` and `/api/tools/mailings/digest` —
    anonymous, rate-limited (30 / 20 per hour). Strict-JSON AI contract with a
    deterministic local composer when no provider is set.
  - `GET/POST /api/mailings/campaigns`, `PATCH/DELETE
    /api/mailings/campaigns/{id}` — owner-scoped CRUD. Recipients are
    validated and de-duplicated; a campaign becomes `scheduled` when a time is
    given, otherwise `draft`.
  - `POST /api/mailings/campaigns/{id}/send` and `POST /api/mailings/process`
    (send every due campaign) deliver through the existing
    `app.services.email.send_email`, so `EMAIL_PROVIDER=console` prints mail to
    the server log and nothing leaves the box until SMTP is configured.
  - Plain-text → safe HTML body (all user text escaped) for email clients.
- **Survey & Questions** (`app/services/surveys.py`, `app/api/surveys.py`,
  `surveys` + `survey_responses` tables):
  - `POST /api/tools/surveys/generate` — suggest a starter survey from a brief
    (anonymous, rate-limited, local fallback).
  - `GET/POST /api/surveys`, `GET/PATCH/DELETE /api/surveys/{id}` — owner CRUD
    with a public `slug` share link.
  - `POST /api/surveys/{id}/publish` (returns `respondUrl`) and `/close`.
  - `GET /api/surveys/{id}/results` — per-question aggregation: choice counts,
    rating/number averages + distribution, and free-text lists with keyword
    frequencies.
  - `POST /api/surveys/{id}/questions/{qid}/summarize` — AI or local summary of
    written answers.
  - Public routes (declared before `/{id}`): `GET /api/surveys/public/{slug}`
    and `POST /api/surveys/public/{slug}/respond`. Drafts are hidden, closed
    surveys reject responses, and required/typed answers are validated.
  - Seven question types: short, long, single, multi, rating, yes/no, number.
- **Front end** (`templates/index.html`, `static/js/app.js`,
  `static/css/app.css`): `view-mailings`, `view-surveys`, and a `view-survey-fill`
  page, all in the existing gold/obsidian style. `nav()` dispatches `mailings`
  and `surveys`; `/s/{slug}` deep-links the public fill page (boot + `popstate`).
  Every handler is defined; the shared `apiJSON(url, method, body)` helper was
  added for PATCH/DELETE.
- Both tools flipped to `status: "live"` in `static/js/core/tools.js` (live
  tools: 32 → 34 of 41; 7 still "soon" — Community, Public Courses, Study
  Rooms, Live Quiz, Classrooms, Parent Portal, Academy Architect).

### Fixed

- **Speed Reader buttons now work.** The `view-speed-read` controls called
  `srToggle()`, `srRestart()`, `srStep()`, `srSaveSettings()`, `srBuildCheck()`,
  `srGradeCheck()`, `srLoadSample()`, `srSaveText()`, `srOpenFile()` and
  `srUseCurrentNote()` — none of which exist. They now call the real
  `reader*` functions already defined in `app.js`. The view was inert before
  this patch.

### Tests

- `186 passed` backend tests (was 163): `tests/test_mailings.py` (12) and
  `tests/test_surveys.py` (11) cover drafting/digests, campaign lifecycle +
  send + ownership isolation, question normalisation, answer validation,
  aggregation, publish/respond/results/summarize, and the public flow.
- linkedom DOM harness (385 checks) and async harness (142 checks) both
  all-pass, incl. the new `mail*`, `sv*`, and `svf*` flows.
- `node --check` clean on `app.js` and `tools.js`; `css-tree` parses `app.css`;
  740 element ids, no duplicates; every `onclick`/`onchange`/`oninput` handler
  in `index.html` resolves to a defined function.
- Live smoke (uvicorn): `/health` → `2.0.0-beta.1`; index and `/s/{slug}`
  return 200; draft + generate fall back to `provider: "local"`; campaign
  created, listed and sent (`sent: 2, failed: 0`); survey published, answered
  anonymously, results aggregated (`q2` average `5.0`), `q3` summarised
  locally; new tables `mail_campaigns`, `surveys`, `survey_responses`
  auto-created; LAN `http://192.168.0.201:8000` returns 200, then the server
  was stopped.

### Revert

```bash
git revert patch-13
```

Or reset to Patch 12:

```bash
git reset --hard patch-12
```

Reverting removes both tools and their tables/endpoints, restores the two
registry entries to `"soon"`, and re-breaks the Speed Reader buttons. The new
tables are dropped only if you also remove them manually; existing users,
quizzes, and attempts are untouched.

---

## Patch 12 — Mobile fit, nav cleanup, version label (2026-11-12)

Tag: `patch-12`

A UI/UX polish pass: the page now fits phones without pinch-zooming, Logout
lives in the hamburger menu, and the hero CTA and Flashcards tool point where
they should.

### Changed

- **Logout moved into the menu.** The `Logout` button no longer sits beside the
  hamburger in the top bar; it is now the last item inside `#nav-links`, so it
  appears in the hamburger dropdown on mobile and as a normal nav item on
  desktop. It keeps the `logout-btn` id and `doLogout()` wiring, and gains a
  muted-red `.nav-lnk-logout` style.
- **Hero CTA retargeted.** The home hero button now reads `Explore Tools →` and
  opens the Tools page (`nav('tools')`) instead of Explore Quizzes.
- **Flashcards tool routes to Explore.** The `flashcards` entry in
  `static/js/core/tools.js` now uses `route: "explore"`, so clicking Flashcards
  in Tools opens the community quiz library to pick a deck from. The
  study-suite flashcard workspace is still reached from quiz play.
- **Version label is now dynamic.** Settings → About shows
  `Q.Ver {version} ({channel})` — for example `Q.Ver 2.0.0-beta.1 (beta)` —
  read from `/health` at boot. The channel is derived from the version string
  (`alpha` / `beta` / `preview` / `stable`). Replaces the old hardcoded
  `A.V5.1 BETA`.

### Fixed

- **Mobile fit-to-screen on every page.** The page no longer renders wider than
  the viewport on phones:
  - `html` gets `overflow-x:hidden` (matching `body`), so nothing forces a
    sideways scroll.
  - Auto-fill/auto-fit grids now use `minmax(min(Npx,100%),1fr)`
    (`.quiz-grid`, `.feat-grid`, `.stats-row`, `.settings-g`, `.mode-cards`,
    `.match-grid`, `.tools-grid`, `.trw-saved`, `.efb-saved`, `.tpl-grid`) so
    columns can never exceed the screen.
  - Dashboard inline grids are forced to stack: `#dash-grid` becomes one column
    and `#stats-summary` becomes two columns on small screens.
  - Smaller paddings, hero title scaling, and tighter play/dashboard headers on
    `≤768px` and `≤480px`; the user chip name ellipsizes instead of stretching
    the nav.
  - The hamburger dropdown scrolls if it is taller than the screen.

### Tests

- `163 passed` backend tests (unchanged).
- linkedom DOM harness and async harness both all-pass; `node --check` clean on
  `app.js` and `tools.js`; `css-tree` parses `app.css`; 691 element ids, no
  duplicates.
- Live smoke: `/health` → `{"status":"ok","version":"2.0.0-beta.1"}`; index,
  `/static/css/app.css`, and `/static/js/app.js` return 200; the served HTML
  contains `nav-lnk-logout`, `Q.Ver —`, and the `Explore Tools →` CTA; LAN
  `http://192.168.0.201:8000` returns 200.

### Revert

```bash
git revert patch-12
```

Or reset to Patch 11:

```bash
git reset --hard patch-11
```

Reverting restores Logout to the top bar, returns the hero CTA to Explore
Quizzes and the Flashcards tool to the flashcard workspace, restores the
`A.V5.1 BETA` label, and removes the mobile-fit CSS. No data or API changes.

---

## Patch 11 — Lecture, Podcast, OTranslator (2.0.0-beta.1) (2026-11-12)

Tag: `patch-11`

### Added

- **OTranslator** (`/otranslator`): `POST /api/tools/translate` translates text
  and documents across 40+ languages.
  - AI path returns the translation plus translator's notes and a bilingual
    glossary; the register can be neutral, formal, informal, academic, or plain.
  - A keyless fallback (MyMemory, no API key) machine-translates in paragraph
    and sentence-sized chunks when AI is unavailable, so translation still works
    everywhere. If the fallback is unreachable the original text is shown
    unchanged with a plain explanation.
  - Active-formality/glossary, `.txt`/`.md`/`.csv`/`.srt` import, clip/download,
    browser text-to-speech, and an **oral exam**: read a sentence aloud and it is
    scored word-by-word against the translation with the words to practise listed.
  - Saved translations live in `qf3_translations`.
- **Podcast** (`/podcast`): `POST /api/tools/podcast` turns a topic or notes
  into a two-host episode.
  - With AI it writes a title, summary, alternating `speaker`/`text` lines, and
    key points; without AI a ready-to-play script is assembled from the source
    sentences, so the tool never dead-ends.
  - Playback uses the free browser `speechSynthesis` API with a different voice
    and pitch per host, a progress bar, a timer, click-a-line-to-play, and a
    live "now playing" line. Length (3–12 min), style (conversation/interview/
    debate/story), and level (simple/standard/advanced) are selectable.
  - Copy, `.txt` export, and an auto-saved library in `qf3_podcasts`.
- **Lecture** (`/lecture`): `POST /api/tools/lecture` turns a transcript into
  study notes.
  - **Live** transcription uses the browser Web Speech API (continuous, with
    interim results and an auto-restart) or a pasted/imported transcript.
  - Produces a title, summary, markdown notes, highlights, key terms with their
    sentence definitions, and revision questions. Without AI an extractive
    scorer builds all of this from the transcript itself.
  - Saved lectures live in `qf3_lectures`.
- **Service** `app/services/media.py`: language table, prompts, strict JSON
  parsers, chunked keyless translator, two-host script builder, and the
  extractive lecture-notes fallback.
- **Router** `app/api/media.py` (registered in `app/main.py`) reusing the shared
  rate limiter (`ai_api._check_rate`); **schemas** `TranslateIn`, `PodcastIn`,
  `LectureIn`.
- **Beta docs**: `README.md` (install, run, LAN access, tools, tests) and
  `BETA.md` (release checklist and known limitations).

### Changed

- The tools registry marks Lecture, Podcast, and OTranslator live, bringing the
  live count to **33 of 41** tools.
- `ALLOWED_HOSTS` removed from `.env`, `.env.example`, and `app/config.py`. It
  was never enforced; reaching the app from any host on the LAN now works by
  binding `APP_HOST=0.0.0.0`.
- Version bumped to `2.0.0-beta.1`.

### Fixed

- Podcast fallback openers were rephrased so they read naturally before a
  capitalised source sentence, and the fallback summary no longer produces
  "A conversation two-host walkthrough".
- Lecture key-term extraction now prefers repeated and longer words, keeps short
  acronyms (e.g. DNA), and drops generic filler, so terms are examinable rather
  than just the first words seen.

### Fallbacks

- All three tools work with **no AI key configured**: OTranslator uses the
  keyless translator, Podcast builds a playable script from the source, and
  Lecture extracts notes from the transcript. Each local response carries a
  `note` saying how to enable the AI path.

### Tests

- `163 passed` backend tests, including 24 media tests covering the chunker,
  fenced/plain JSON parsing, host de-duplication, local podcast/lecture builders,
  both AI and fallback paths for all three endpoints, the same-language
  short-circuit, and empty-input 400/422 cases.
- linkedom DOM harness covers the three views end to end: OTranslator render/
  notes/glossary/oral-exam scoring/save/reopen/delete, Podcast script render/
  highlight/play/stop/save/reopen/delete, Lecture notes/highlights/terms/
  questions/save/reopen/delete plus the no-microphone fallback, and the three
  registry entries — all checks pass.
- Async harness covers the network paths for `POST /api/tools/translate`,
  `POST /api/tools/podcast`, and `POST /api/tools/lecture`.

### Revert

```bash
git revert patch-11
```

Or reset to Patch 10:

```bash
git reset --hard patch-10
```

Reverting removes the three workspaces, the `media` router, and
`app/services/media.py`. Local data (`qf3_translations`, `qf3_podcasts`,
`qf3_lectures`) is left untouched and simply unused until the patch is restored.
The removal of `ALLOWED_HOSTS` travels with this patch; if you want it back,
re-add the field in `app/config.py` and the line in `.env`.

---

## Patch 10 — AuTron Real Sources, AuTron Filing Sorter (2026-11-11)

Tag: `patch-10`

### Added

- **AuTron Real Sources** (`/real-sources`): `POST /api/tools/sources` searches
  real providers, reads the pages it actually finds, and answers only from what
  it read.
  - Keyless reputable providers — Wikipedia (MediaWiki API), DuckDuckGo Instant
    Answer, and OpenAlex — searched in parallel, plus optional SearXNG
    (`SEARXNG_URL`) and Tavily (`TAVILY_API_KEY`). An OpenAlex "polite pool"
    email can be set with `SOURCES_CONTACT_EMAIL`.
  - Candidates are deduplicated by DOI/URL and interleaved web → academic, then
    fetched concurrently behind the existing SSRF guard
    (`security.validate_external_url`), including a redirect re-check.
  - Answers cite only fetched sources. A citation guard strips any `[n]` marker
    that does not match a real source number and any URL that is not a listed
    source, reporting the removed links as `stray_urls`.
  - Metadata-only entries (PDFs, DOIs) are kept as sources with a "metadata
    only" badge and a weaker-evidence note rather than being dropped.
  - Depth presets (quick/standard/deep) map to 4/6/9 results; saved answers live
    in `qf3_sources` with reopen/delete.
- **AuTron Filing Sorter** (`/filing-sorter`): `POST /api/tools/filing` sorts
  notes and quizzes into folders and tags.
  - A local weighted keyword classifier over an 18-subject taxonomy
    (`FOLDER_KEYWORDS`) works fully offline; an AI pass refines folder names and
    tags when a provider is configured.
  - Word-prefix matching for keywords of 5+ characters and whole-word matching
    for shorter ones (so `ph` no longer matches "photosynthesis"); user-created
    folders are respected by the local classifier.
  - Nothing is applied without confirmation: the plan renders as a folder board
    with per-row and per-folder accept/reject, then "Apply & organise" writes
    note `folder`/`tags` and quiz `category`/`tags`. An Undo snapshot reverts
    the last apply in one click. Runs are saved in `qf3_filing`; custom folders
    in `qf3_folders`.
- **Services**: `app/services/sources.py` (providers, readability parser,
  grounded synthesis, citation guard, local digest) and
  `app/services/filing.py` (taxonomy, classifier, prompts, strict parsers).
- **Router**: `app/api/research.py`, registered in `app/main.py`, reusing the
  existing rate limiter (`ai_api._check_rate`).
- **Schemas**: `SourcesIn`, `FilingItem`, `FilingIn`.
- **Front-end**: two new views, `.rs-*` and `.fs-*` styles, `nav()` hooks, and a
  folder chip on notes rows so Filing Sorter results are visible in Notes.

### Changed

- The tools registry marks AuTron Real Sources and AuTron Filing Sorter live,
  bringing the live count to 29 of 41 tools.
- Version bumped to `2.0.0-alpha.10`.

### Fallbacks

- Both tools stay fully usable with no AI key configured: Real Sources returns a
  grounded digest of what the sources actually say (and says so plainly when
  nothing could be read), and Filing Sorter falls back to the built-in subject
  classifier. Each local response carries a `note` explaining how to enable the
  AI path. If every provider is unreachable, Real Sources reports a warning
  instead of inventing anything.

### Tests

- `137 passed` backend tests, including 29 research tests covering URL helpers,
  dedupe/interleave, the readability parser, citation stripping, grounded local
  answers, both endpoints' local and AI paths, and empty-input 400s.
- linkedom DOM harness covers Real Sources render/sources/badges/warnings/
  markdown export/save/reopen/delete and the Filing Sorter board, per-row and
  per-folder toggles, apply writes, undo, custom folders, export, and saved
  runs — all checks pass.
- Async harness covers the network paths for `POST /api/tools/sources` and
  `POST /api/tools/filing`, including apply/undo writes to `qf3_notes` and
  `qf3_quizzes`.

### Revert

```bash
git revert patch-10
```

Or reset to Patch 9:

```bash
git reset --hard patch-9
```

Reverting removes the two workspaces, the `research` router, and the two
services. Local data (`qf3_sources`, `qf3_filing`, `qf3_folders`, and any
`folder`/`tags` written onto notes and quizzes) is left untouched and simply
unused until the patch is restored.

---

## Patch 9 — AI Tutor, Visual Tutor, Debate, Time Traveler Interview (2026-11-11)

Tag: `patch-9`

### Added

- **Streaming infrastructure**: `stream_openrouter()` in `app/services/ai.py`
  yields text deltas from OpenRouter's SSE endpoint (`stream: true`) and raises
  `AIUnavailable` before the first token if the provider cannot be reached, so
  callers can fall back cleanly.
- **AI Tutor** (`/tutor`): streaming chat via `POST /api/tutor/chat/stream`
  (Server-Sent Events) with a non-streaming `POST /api/tutor/chat` fallback.
  - Five modes — Socratic, Gentle, Challenging, Exam coach, Explain simply —
    plus a deep-think toggle and an attachable material box used when
    "Use material" is on.
  - Multiple local chats with search, rename-by-first-question, delete, and
    Markdown export; stored in `qf3_tutor_chats`.
- **Visual Tutor** (`/visual-tutor`): `POST /api/tools/visual` turns notes into
  a JSON diagram spec (rect/ellipse/line/arrow/text shapes with tones).
  - Three styles — Flow, Diagram, Timeline — rendered as SVG built with
    `createElementNS`-free string markup; step-through and auto-play with
    optional `speechSynthesis` narration; SVG and PNG export.
  - "Use my latest note" pulls the most recent note; up to 12 saves in
    `qf3_visuals`.
- **Debate with/watch AI** (`/debate`): `POST /api/tools/debate` with two
  advocates arguing a motion across rounds (evidence, fairness, practicality,
  principle, consequences), each with a rebuttal and a reasoned verdict plus
  key points.
  - "Watch debate" auto-advances; Next round / Reveal all; choose a seat
    (judge, for, against); up to 12 saves in `qf3_debates`.
- **Time Traveler Interview** (`/time-traveler`): `POST /api/tools/interview`
  runs a grounded, in-character interview.
  - A starting profile (intro + suggested questions) followed by question/answer
    turns with `documented`/`uncertain` confidence badges and follow-up
    suggestions; Markdown export; up to 40 interviews in `qf3_interviews`.
- **Conversation service** (`app/services/converse.py`): prompt builders,
  strict JSON parsers, and deterministic local fallbacks for all four tools,
  including `_flow_shapes`/`_timeline_shapes`/`_diagram_shapes` that return
  matching shape/reveal lists.
- **Schemas**: `TutorMessage`, `TutorChatIn`, `VisualIn`, `DebateIn`,
  `InterviewIn`.
- **Router**: `app/api/converse.py`, registered in `app/main.py`, reusing the
  existing rate limiter (`ai_api._check_rate`).
- **Front-end**: four new views, `.chat-*`, `.vt-*`, `.db-*`, and `.tt-*`
  styles, and `nav()` hooks for the four routes.

### Changed

- The tools registry marks AI Tutor, Visual Tutor, Debate with/watch AI, and
  Time Traveler Interview live, bringing the live count to 27 of 41 tools.
- Version bumped to `2.0.0-alpha.9`.

### Fallbacks

- Every one of the four tools stays fully usable with no AI key configured:
  the tutor returns structured study replies per mode, the visual tutor builds
  a diagram from your outline, the debate returns template arguments per round,
  and the interview returns a grounded scaffold that refuses to invent quotes.
  Each local response carries a `note` explaining how to enable the AI path.

### Tests

- `108 passed` backend tests, including 25 conversation tests covering local
  fallbacks, strict JSON parsing, clamping of out-of-range shapes, the tutor
  SSE stream, and the empty-input 400s.
- linkedom DOM harness covers tutor chat list/render/settings/export/delete,
  visual SVG step rendering and export, debate reveal/play/verdict/saves, and
  interview thread/badges/suggestions/touch/export — all checks pass.
- Async harness covers the tutor SSE stream (with a stubbed `body.getReader`)
  plus its JSON fallback, the visual/debate/interview network paths, and saved
  state in `qf3_visuals`, `qf3_debates`, and `qf3_interviews`.
- Smoke-tested `/tutor`, `/visual-tutor`, `/debate`, `/time-traveler`, their
  `/tools/*` pages, and the five new APIs; empty input returns 400.

### Revert

```bash
git revert patch-9
```

Or reset to Patch 8:

```bash
git reset --hard patch-8
```

Reverting removes the four workspaces, the `converse` router, and the streaming
helper. Local data (`qf3_tutor_chats`, `qf3_visuals`, `qf3_debates`,
`qf3_interviews`) is left untouched and simply unused until the patch is
restored.

---

## Patch 8 — Tone Rewriter, Essay Feedback, AuTron Dailys, Template Hub (2026-11-11)

Tag: `patch-8`

### Added

- **Tone Rewriter** (`/tone-rewriter`): rewrite text in a target tone and see
  every change.
  - Six tones (casual, neutral, academic, exam, simple, persuasive), a 1–5
    intensity slider, and a keep-the-meaning toggle.
  - AI rewriting through `POST /api/tools/rewrite`, with a local rule-based
    rewriter (contraction expansion, formality swaps, simplification) when no
    provider is available.
  - A change list showing each `from → to` edit with its reason, plus copy,
    open-in-Notes, download, and a saved-rewrite library in `qf3_rewrites` /
    `qf3_rewrite_current`.
- **Essay Feedback** (`/essay-feedback`): rubric-based marking with a rewrite
  plan.
  - Criterion scores out of 10 for task/argument, evidence, structure, and
    language, an overall score out of 100, a band, what works, what to fix,
    and three concrete next steps.
  - AI marking through `POST /api/tools/essay`, with a local heuristic marker
    (length, paragraphs, connectives, evidence markers, sentence length) as a
    fallback.
  - Question and level inputs, a live word/paragraph count, Markdown export,
    and a saved-report library in `qf3_essays` / `qf3_essay_current`.
- **AuTron Dailys** (`/dailys`): a daily mastery curriculum.
  - Today's plan is built from your due spaced-repetition cards, quizzes under
    70% in your attempts, a new-material pick, and recall drills, with a goal
    of 4–9 items and a due/weak/new/balanced focus.
  - Ticking items updates a per-day log, current and best streaks, all-time
    knowledge points, and a 16-week consistency heatmap.
  - All state is local: `qf3_dailys_plan`, `qf3_dailys_log`, and
    `qf3_dailys_settings`.
- **Template Hub** (`/templates`): 17 ready-made templates across Study,
  Writing, Presenting, Business, and Trackers.
  - Search and category filters, a preview pane, copy-to-clipboard, and
    Markdown download.
  - Each template opens directly in the right tool: Notes (plans, Cornell
    notes, lab reports, trackers), Essay Feedback (PEEL and intro builders),
    Presentation Gen (outlines and talk scripts), or Study Roadmaps
    (revision timetables).
- **Backend tool endpoints**: `POST /api/tools/rewrite` and
  `POST /api/tools/essay`, both rate-limited with strict JSON parsing and local
  fallbacks.
- **Tool service**: tone presets, rewrite and essay prompt builders, parsers,
  and local rewriter/marker in `app/services/tools.py`.

### Changed

- The tools registry marks Tone Rewriter, Essay Feedback, AuTron Dailys, and
  Template Hub live, bringing the live count to 24 of 41 tools.
- Version bumped to `2.0.0-alpha.8`.

### Fixed

- The local tone rewriter only capitalises a replacement when the matched text
  was already capitalised, so mid-sentence contractions expand cleanly.
- The local rewriter collapses leftover double spaces after removing filler
  words such as "really" and "very".

### Tests

- `83 passed` backend tests, including 12 tone-rewriter and essay-feedback
  tests.
- linkedom DOM harness covers tone selection, local rewrite, result and change
  rendering, saved rewrites; essay scoring, criterion rendering, plan, and
  saved reports; daily plan building from due cards and weak quizzes, ticking,
  completion, streaks, and the heatmap; and template filtering, search,
  preview, and opening in all four target tools — all checks pass.
- Async harness covers AI rewrite and AI essay marking, including request
  bodies — all checks pass.
- Smoke-tested `/tone-rewriter`, `/essay-feedback`, `/dailys`, `/templates`,
  their `/tools/*` pages, and the two new APIs; empty input returns 400.

### Revert

```bash
git revert patch-8
```

Or reset to Patch 7:

```bash
git reset --hard patch-7
```

Reverting removes the four workspaces and the two API routes. Local data
(`qf3_rewrite*`, `qf3_essay*`, `qf3_dailys*`) is left untouched and simply
unused until the patch is restored.

---

## Patch 7 — Presentation Gen, Study Roadmaps, AI Pomodoro, Speed Reader (2026-11-11)

Tag: `patch-7`

### Added

- **Presentation Gen** (`/presentation`): build a slide deck from a topic or
  your notes, then edit, present, and export it.
  - Title, bullet, and speaker-note editing with add, duplicate, reorder, and
    delete.
  - A live 16:9 stage preview and a full-screen present mode with arrow-key,
    space, Home/End, and Escape controls.
  - AI generation through `POST /api/tools/presentation`, with a deterministic
    local deck builder when no provider is available.
  - Standalone HTML export (self-contained, print-friendly) and Markdown
    export; saved decks in `qf3_presentations` and
    `qf3_presentation_current`.
- **Study Roadmaps** (`/roadmaps`): a day-by-day plan from your topics and
  deadline.
  - AI generation through `POST /api/tools/roadmap` with a local planner that
    mixes new content, active recall, spaced review, and a final mock test.
  - "React to my mastery" reads saved quiz attempts and rewrites review days
    around quizzes under 70%, so the plan follows your weak spots.
  - Per-task checkboxes, progress bar, remaining-hours estimate, Markdown
    export, and a saved-plan library in `qf3_roadmaps` /
    `qf3_roadmap_current`.
- **AI Pomodoro** (`/pomodoro`): a focus timer that adapts to task difficulty
  and energy.
  - Suggested focus length starts at 25 minutes and moves between 10 and 45
    based on difficulty and a 0–100% energy slider; breaks scale with the
    block and lengthen every fourth session.
  - Animated ring, phase switch, pause/resume/skip/reset, and a session log in
    `qf3_pomodoro_log` with settings in `qf3_pomodoro_settings`.
  - A focus coach that asks `/api/ai/text` for a short next-step plan, with a
    local coaching fallback.
- **Speed Reader** (`/speed-read`): RSVP and chunked reading with proof of
  comprehension.
  - One-to-five-word chunks at a configurable 120–1000 WPM, live progress,
    step controls, and space/arrow keyboard shortcuts.
  - Comprehension checks built locally as cloze questions with three options
    each; grading feeds a comprehension percentage into your stats.
  - WPM and comprehension history in `qf3_speed_stats`, saved texts in
    `qf3_speed_texts`, settings in `qf3_speed_settings`, `.txt` import, and a
    "use my latest note" shortcut.
- **Backend tool endpoints**: `POST /api/tools/presentation` and
  `POST /api/tools/roadmap`, both rate-limited with strict JSON parsing and
  local fallbacks.
- **Tool service**: presentation and roadmap prompt builders, parsers, and
  local planners in `app/services/tools.py`.

### Changed

- The tools registry marks Presentation Gen, Study Roadmaps, AI Pomodoro, and
  Speed Reader live, bringing the live count to 19 of 41 tools.
- Router hooks load all four workspaces directly, so refresh and back/forward
  survive on their routes.
- Keyboard shortcuts only fire when focus is not inside an input, textarea, or
  select.
- Version bumped to `2.0.0-alpha.7`.

### Fixed

- The presentation stage shows the edited slide title on the title slide
  instead of the deck title, so inline edits are visible immediately.
- Speed Reader rebuilds its chunks from the textarea whenever the text or
  settings change, preventing stale chunks.

### Tests

- `71 passed` backend tests, including 11 presentation and roadmap tests.
- linkedom DOM harness covers presentation editing, present mode, exports, and
  saved decks; roadmap building, marking, mastery adaptation, and export;
  Pomodoro suggestion math, ticking, logging, and reset; and Speed Reader
  chunking, stats, cloze checks, and saved texts — all checks pass.
- Async harness covers AI deck generation, AI roadmap generation, and the
  Pomodoro coach — all checks pass.
- Smoke-tested `/presentation`, `/roadmaps`, `/pomodoro`, `/speed-read`, their
  `/tools/*` pages, and the two new APIs; empty input returns 400.

### Revert

```bash
git revert patch-7
```

Or reset to Patch 6:

```bash
git reset --hard patch-6
```

Reverting removes the four workspaces and the two API routes. Local data
(`qf3_presentation*`, `qf3_roadmap*`, `qf3_pomodoro*`, `qf3_speed*`) is left
untouched and simply unused until the patch is restored.

---

## Patch 6 — Notes, Flowchart Maker, Table Gen, Whiteboard (2026-11-11)

Tag: `patch-6`

### Added

- **Notes** (`/notes`): a local-first Markdown notebook with a live preview.
  - Markdown headings, bold/italic, lists, task lists, tables, code fences,
    blockquotes, links, and images.
  - LaTeX via a vendored KaTeX 0.16.22 (`static/vendor/katex`), lazy-loaded
    only when Notes or a shared note opens.
  - AI co-writer actions: summarise, expand, simplify, rewrite, academic tone,
    outline, and exam questions, plus a free-form instruction box.
  - Every AI result can replace the selection, insert at the cursor, copy, or
    be discarded.
  - Autosave to `qf3_notes` with a `qf3_notes_last` pointer, search, duplicate
    protection, and `.md` export.
  - HTML is escaped before Markdown formatting; `javascript:` URLs and other
    unsafe link/image schemes are dropped.
- **Shared notes** (`/n/<slug>`): anonymous read-only snapshots.
  - `POST /api/notes/share` stores a snapshot and returns a random 12-character
    slug and absolute URL.
  - `GET /api/notes/shared/{slug}` returns the note and increments a view
    counter.
  - The front-end renders the shared note with the same Markdown/KaTeX
    pipeline and can copy it into the reader's local notes.
  - Snapshot content is immutable; editing the original never changes a link
    that was already shared.
- **Flowchart Maker** (`/flowchart`): draggable SVG flowcharts.
  - Process, decision, start/end, and data nodes; connect any two nodes with a
    directed arrow and optional label.
  - Pointer dragging, click-to-select, inspector editing, duplicate/delete,
    delete connections, and a tidy auto-layout by connection depth.
  - Autosave to `qf3_flowchart_current`, saved charts in `qf3_flowcharts`, and
    SVG/PNG export.
- **Table Gen** (`/table`): editable study and comparison tables.
  - Manual row/column editing with add/remove controls.
  - AI generation from a topic and brief with configurable row/column counts;
    the AI returns strict JSON, with a CSV/TSV parser as a second chance.
  - CSV/TSV paste and file import, CSV and Markdown export, PNG export, and a
    saved library in `qf3_tables`.
  - A deterministic editable template is created when no AI provider is
    available.
- **Whiteboard** (`/whiteboard`): a 2000 × 1400 scrollable canvas.
  - Pen, eraser, line, arrow, rectangle, ellipse, text, and image tools.
  - Five-colour palette, size control, undo/redo, grid toggle, zoom, clear,
    and PNG export.
  - Actions are stored as compact JSON in `qf3_whiteboard_current`; saved
    boards live in `qf3_whiteboards`. Images are downscaled before storage.
- **Markdown engine**: one shared renderer used by Notes and shared notes,
  covering headings, emphasis, lists, task lists, tables, blockquotes, code
  fences, horizontal rules, safe links/images, and inline code.

### Changed

- The tools registry marks Notes, Flowchart Maker, Table Gen, and Whiteboard
  live, bringing the live count to 15 of 41 tools.
- Router hooks load all four workspaces directly, so refresh and back/forward
  survive on `/notes`, `/flowchart`, `/table`, and `/whiteboard`.
- `/n/<slug>` is routed before the generic view fallback on boot and popstate.
- Version bumped to `2.0.0-alpha.6`.

### Fixed

- Whiteboard exposes a hidden image picker and a grid toggle instead of
  referencing controls that did not exist.
- Destructive new/clear/delete actions only prompt when `window.confirm`
  exists, keeping the linkedom harness and non-browser contexts safe.
- Flowchart node editing applies to the selected node rather than whichever
  node was clicked last during a connection.

### Tests

- `60 passed` backend tests, including 4 shared-note tests.
- `node --check static/js/app.js static/js/core/tools.js`.
- linkedom DOM harness now covers Markdown escaping and unsafe links, Notes
  save/preview/search/select, shared-note import, the full flowchart edit and
  export flow, Table Gen editing/import/export, Whiteboard undo/redo/zoom/grid/
  save/export, and the four new registry entries — all checks pass.
- Async harness covers note sharing, shared-note fetching, and AI table
  generation — all checks pass.
- Smoke-tested `/notes`, `/flowchart`, `/table`, `/whiteboard`, `/n/<slug>`,
  their `/tools/*` pages, and the share/read APIs; bad slugs return 404.

### Revert

```bash
git revert patch-6
```

Or reset to Patch 5:

```bash
git reset --hard patch-5
```

Reverting removes the four workspaces, shared-note routes, and the vendored
KaTeX assets. Local data (`qf3_notes*`, `qf3_flowchart*`, `qf3_tables`,
`qf3_whiteboards`) is left untouched and simply unused until the patch is
restored. Shared note rows remain in the database and become unreachable from
the app if the API is removed.

---

## Patch 5 — OLearn, Note Summarization, AI Mindmap, Graph Maker (2026-11-11)

Tag: `patch-5`

### Added

- **OLearn** (`/olearn`): a four-stage learning path over any quiz —
  diagnose → explain → practise → prove mastery.
  - Diagnosis samples up to five questions and records exactly which ones
    were missed, not just a score.
  - Explain shows the missed concepts with their answers and explanations.
  - Practise puts missed questions first, then fills with fresh ones.
  - Mastery is a shuffled paper with no hints, graded at the end; 80% passes.
  - Progress is saved per quiz in `qf3_olearn_<quizId>`, with
    `qf3_olearn_history` and `qf3_olearn_last` for resume and recent paths.
  - Works entirely from quiz data, with no AI provider required.
- **Note Summarization** (`/summarize`): summarise pasted notes, uploaded
  files, and public URLs, including best-effort YouTube captions.
  - Brief, standard, and detailed lengths plus four study styles.
  - Output includes a summary, key points, terms, and grounded quotes.
  - Every AI quote is checked against the source; unsupported quotes are
    dropped rather than displayed.
  - Deterministic extractive fallback when no AI provider is configured.
  - Saved library in `qf3_summaries`, Markdown copy, and `.md` download.
- **AI Mindmap** (`/mindmap`): build an expandable, collapsible SVG tree from
  a topic or outline.
  - Zoom, fit, expand all, collapse all, and click-to-toggle branches.
  - SVG and PNG export, saved maps in `qf3_mindmaps`, and a last-map pointer
    in `qf3_mindmap_last`.
  - Local outline parser understands headings and nested bullets; unstructured
    notes fall back to sentence branches.
- **Graph Maker** (`/graph`): safe function plotting and data charts.
  - Up to three functions with automatic y-range, explicit ranges, and
    implicit multiplication (`2x`).
  - Line, bar, and scatter charts from pasted or imported data.
  - SVG, PNG, and CSV export; function state saved in `qf3_graph_state`.
- **Backend tool endpoints**: `POST /api/ai/text`, `POST /api/tools/summarize`,
  and `POST /api/tools/mindmap`, all rate-limited and provider-agnostic.
- **Tool service** (`app/services/tools.py`): prompt builders, JSON parsing,
  source cleaning, local summary/mind-map fallbacks, and quote grounding.
- **Provider controls**: `generate()` now accepts `system`, `temperature`, and
  `max_tokens` across OpenRouter, Gemini, and Ollama.
- **Safety**: URL fetching validates against private hosts, including after
  redirects; YouTube caption URLs and redirect targets are restricted to
  YouTube/GoogleVideo hosts.
- **Tests** (`tests/test_tools.py`): 11 tests covering AI text, local and AI
  summaries, fabricated-quote rejection, private-URL rejection, local and AI
  mind maps, and outline nesting.

### Changed

- The tools registry now marks 11 tools live: OLearn, Note Summarization,
  AI Mindmap, Graph Maker, plus the earlier quiz, flashcard, exam, lab, arcade,
  train-memory, and calculator entries.
- Router hooks load OLearn, Summarization, Mindmap, and Graph directly, so
  `/olearn`, `/summarize`, `/mindmap`, and `/graph` survive refresh and
  back/forward navigation.
- Tool page headers share the tool page width.
- Version bumped to `2.0.0-alpha.5`.

### Fixed

- Graph Maker treated blank y-min/y-max fields as `0` because `Number('')` is
  zero; blank fields now mean "auto".
- Graph CSV export now quotes labels containing commas, quotes, or newlines.
- The expression parser accepts graph variables without weakening the
  calculator, so `x^2` plots and `9^0.5` still calculates.
- OLearn filters out questions it cannot grade and ignores stale saved indices
  after a quiz is edited.
- Mind map nodes are keyboard-focusable and toggle with Enter or Space.
- Summary and mind-map prompts tell the model to treat source text as content,
  not as instructions.

### Tests

- `56 passed` backend tests.
- `node --check static/js/app.js static/js/core/tools.js`.
- linkedom DOM harness (`/tmp/opencode/dom_test.js`) covers the full OLearn
  loop, summary library and Markdown, mind-map collapse/expand/save, graph
  plotting and CSV, deep links, and the tools registry — all checks pass.
- Async harness (`/tmp/opencode/async_test.js`) covers OLearn quiz population,
  summarize network flow, and mindmap network flow — all checks pass.
- CSS parsed cleanly with `css-tree` (732 rules); no duplicate HTML ids.
- Smoke-tested `/olearn`, `/summarize`, `/mindmap`, `/graph`, their
  `/tools/*` pages, and the new APIs.

### Revert

```bash
git revert patch-5
```

Or reset to Patch 4:

```bash
git reset --hard patch-4
```

Reverting removes the four new workspaces and the three new API routes. Local
study data (`qf3_olearn_*`, `qf3_summaries`, `qf3_mindmaps`, `qf3_graph_state`)
is left untouched and simply unused until the patch is restored.

---

## Patch 4 — Exam hardening, Arcade hub, AuTron Train Memory (2026-11-11)

Tag: `patch-4`

### Added

- **Academic exam mode rewrite** (`/exam`):
  - Countdown timer with automatic submit when time runs out.
  - Autosave after every answer to `qf3_exam_<quizId>` plus a
    `qf3_exam_last` pointer, so a refresh or accidental exit resumes the same
    paper with answers intact.
  - Candidate-name field persisted across sessions.
  - Multiselect questions graded as sets; fill answers matched with shared
    normalisation (case, whitespace, punctuation, numeric tolerance).
  - Question reading uses a guarded speech helper, so browsers without
    `speechSynthesis` never throw.
- **Arcade hub** (`/arcade`): quiz picker plus Match, Speed Quiz, and Memory
  cards with per-quiz best scores. Match now remembers where it was launched
  from and returns to the Arcade instead of the quiz detail page.
- **Speed Quiz**: 60-second run over multiple-choice and true/false questions
  only, with combo scoring and a `speed_best_<quizId>` record.
- **Memory game**: six face-down question/answer pairs, move and time tracking,
  and a `memory_best_<quizId>` record.
- **AuTron Train Memory** (`/train`):
  - **Blurt** — recall the answer aloud or in your head, then reveal and grade.
  - **Reverse Mastery** — see the answer, pick the matching question.
  - **Recall Ladder** — progressive letter hints with reduced credit.
  - Retention curve and streak summary, with grades written back to the same
    SRS keys used by flashcards.
- **Shared answer helpers** (`normalizeAnswerText`, `answersMatch`,
  `acceptedFillAnswers`, `questionAnswerText`, `examCorrectSet`) used by the
  exam, Arcade games, and Train Memory.
- Router entries and tools-registry routes for `exam`, `arcade`, `speed`,
  `memory`, and `train`.

### Changed

- Quiz normalisation now preserves text answers on fill questions instead of
  discarding anything that is not an option index.
- The boot IIFE moved to the end of `app.js`; deep links such as `/calc`,
  `/lab`, `/arcade`, and `/train` no longer hit temporal-dead-zone errors from
  state declared later in the file.
- Version bumped to `2.0.0-alpha.4`.

### Fixed

- Calculator function entry: pressing `sin` after the initial `0` produced
  `0sin(30)` and evaluated to `0`; it now starts a fresh expression and
  returns `0.5` in DEG mode.
- Speed Quiz no longer includes fill or multiselect questions it cannot grade.
- Memory and Train Memory use the shared answer text helper, so fill,
  multiselect, and string-correct questions display and grade correctly.

### Tests

- `45 passed` backend tests.
- `node --check static/js/app.js static/js/core/tools.js`.
- linkedom DOM harness (`/tmp/opencode/dom_test.js`) exercises deep links,
  calculator and converter, grades, Arcade hub, Speed Quiz, Memory, all three
  Train Memory modes, exam autosave/restore/submit, fill and multiselect
  helpers, and the tools registry — all checks pass.

### Revert

```bash
git revert patch-4
```

Or reset to Patch 3:

```bash
git reset --hard patch-3
```

Reverting removes exam autosave/resume, the Arcade games, and Train Memory.
Local review data (`qf3_exam_*`, `speed_best_*`, `memory_best_*`, `qf3_srs_*`)
is left untouched and simply unused until the patch is restored.

---

## Patch 3 — Study tools: Flashcards SRS, Study Lab, AuTron-Calc (2026-11-10)

Tag: `patch-3`

### Added

- **Flashcards spaced repetition** (`static/js/app.js`):
  - Four review grades — Again, Hard, Good, Easy — with keyboard shortcuts
    `1`–`4`, plus `←`/`→` mapped to Again/Good.
  - Per-card scheduler stored in `localStorage` under `qf3_srs_<quizId>`.
    Again re-queues in 10 minutes and resets reps; Hard/Graduation apply
    ease and interval growth; Easy adds a bonus interval.
  - Due-only sessions when cards are scheduled, with a full-review fallback.
  - Due count and next-due label on the card and in the quiz detail view.
  - Progress now tracks mastered cards across the session queue.
- **Study Lab** (`/lab`, `#view-lab`):
  - Due-card count, weak-quiz count, total attempts, and day streak.
  - Next-best-action card: review due cards, practise the weakest quiz, take
    a quiz, or create one.
  - Due deck list and weakest-quiz list with one-click review/practice.
  - Focus timer with 15/25/45-minute presets, pause/resume/reset, and session
    logging to activity plus `focus_sessions`.
  - Quick links to Explore, Create, and All Tools.
- **AuTron-Calc** (`/calc`, `#view-calc`):
  - Scientific calculator with a safe recursive-descent parser (no `eval`):
    arithmetic, powers, parentheses, factorial, `%`, constants `π`/`e`,
    implicit multiplication, and sin/cos/tan/asin/acos/atan/ln/log/sqrt/
    abs/exp/round/floor/ceil/mod/pow.
  - DEG/RAD toggle, live preview, 20-entry clickable history in
    `localStorage`, and clear-history.
  - Unit converter for length, mass, time, area, volume, speed, data, angle,
    and temperature.
  - Average/letter-grade calculator and final-exam target calculator.
- **Tools launcher integration**: Flashcards, Study Lab, and AuTron-Calc are
  now marked **Live** and open their real views; deep links at
  `/tools/study-lab` and `/tools/calc` stay on the tool URL.

### Changed

- The quiz detail flashcard tile now shows how many cards are due.
- Study Lab and AuTron-Calc are routable views, so `/lab` and `/calc` load
  directly and participate in back/forward navigation.
- Version bumped to `2.0.0-alpha.3`.

### Tests

- `45 passed` (unchanged — the new work is client-side; parser and scheduler
  were additionally checked with standalone Node assertions).
- Smoke-tested `/lab`, `/calc`, `/tools`, `/tools/study-lab`, `/tools/calc`,
  `/flashcards`, and the static assets.

### Revert

```bash
git revert patch-3
```

Or reset to Patch 2:

```bash
git reset --hard patch-2
```

Reverting removes the SRS scheduler, Study Lab, and AuTron-Calc UI. Review
history in `localStorage` (`qf3_srs_*`, `qf3_calc_history`) is left untouched
and simply unused until the patch is restored.

---

## Patch 2 — OAuth, tools launcher, 2D visual pass (2026-11-10)

Tag: `patch-2`

### Added

- **Google and GitHub sign-in** (`app/oauth.py`, `app/api/oauth.py`):
  - Authorization code flow with PKCE (S256) and a signed, HttpOnly state
    cookie. No Authlib dependency.
  - Routes: `GET /auth/{provider}/start` and
    `GET /auth/{provider}/callback`.
  - Redirect URIs are exactly the ones in `OAUTH.md`:
    `https://quizforge.tunnelmy.app/auth/google/callback` and
    `https://quizforge.tunnelmy.app/auth/github/callback`.
  - Account linking by verified email; unverified collisions are refused with
    a clear message instead of silently merging accounts.
  - GitHub asks `/user/emails` for a verified primary address.
  - `/api/me/oauth` lists linked providers and `DELETE /api/me/oauth/{provider}`
    unlinks one. A passwordless user cannot unlink their only sign-in method.
- **OAuth UI**: Continue with Google/GitHub buttons in the sign-in modal
  (hidden automatically when a provider is not configured), and a Linked
  Accounts section in Settings with Link/Unlink actions.
- **Tools launcher** (`/tools`, `static/js/core/tools.js`):
  - Searchable, category-filtered grid of every workspace.
  - All **35 named tools** are registered, plus six plan extras
    (Notes, AI Tutor, Study Rooms, Live Quiz, Classrooms, Parent Portal).
  - Stable slugs; deep links at `/tools/{slug}`.
  - Live tools open their existing view (Quizzes, Flashcards, Test /
    Examinations, Arcade). The rest open a routed placeholder workspace that
    the next patches replace one by one.
- **2D visual pass** at the end of `static/css/app.css`: solid nav and
  surfaces, no backdrop blur, no hover lift, no glow shadows, flat gold
  buttons and avatars. Layout, fonts, and the gold/obsidian palette are
  unchanged.
- **Cookie-only session bootstrap** so users returning from OAuth land signed
  in without a Bearer token in `localStorage`.
- **OAuth tests** (`tests/test_oauth.py`): provider discovery, disabled
  provider redirect, PKCE authorize URLs for both providers, state rejection,
  full mocked callback + session creation, replay rejection, linked-account
  list/unlink, passwordless unlink guard, verified-email linking, unverified
  collision, unique usernames, and provider-owned-by-another-user guard.

### Changed

- The AI provider card now says **OpenRouter** and defaults to it; Gemini is
  described as the automatic fallback, matching the backend chain.
- Hero and feature copy now describe the OpenRouter → Gemini → Ollama chain.
- `sign_payload()` adds an `iat` claim automatically. This fixes signed OAuth
  state cookies always looking expired; callers can still pass their own
  `iat`.
- Version bumped to `2.0.0-alpha.2`.

### Fixed

- Signed state cookies now survive the ten-minute OAuth window.
- Settings no longer offers a username field that the backend would ignore;
  display name and email save correctly.
- Login/reset copy now says the real minimum password length (8).

### Tests

- `45 passed` (was 31).

### Revert

```bash
git revert patch-2
```

Or reset to Patch 1 (this also drops the uncommitted working tree, so commit
anything you want to keep first):

```bash
git reset --hard patch-1
```

Reverting this patch removes OAuth routes and buttons but does not touch the
`oauth_accounts` table. Existing linked rows stay in SQLite and are simply
unused until OAuth is restored.

---

## Patch 1 — Foundation, auth, migration, legacy API (2026-11-10)

Tag: `patch-1`

### Added

- **FastAPI application** (`app/main.py`) with lifespan startup, security
  headers, `/health`, static files, SPA fallback, and API 404 handling.
- **SQLite database layer** (`app/db.py`, `app/models.py`) using SQLAlchemy 2,
  WAL mode, foreign keys, busy timeout, and tables for users, sessions, OAuth
  accounts, quizzes, questions, attempts, likes, activity, user storage,
  password resets, AI jobs, and audit logs.
- **Authentication** (`app/auth.py`, `app/api/auth.py`):
  signup, signin, signout, `/api/me`, CSRF token, forgot/reset password,
  update profile, change password, delete account.
  - HttpOnly `qf_session` cookie **and** legacy `Bearer` token support.
  - Argon2id when available, PBKDF2-HMAC-SHA256 fallback.
  - Legacy SHA-256 and legacy PBKDF2 hashes verified and upgraded on next login.
- **Local-first sync** (`app/api/sync.py`): `/api/sync` and
  `/api/sync/attempts`, with ownership checks so one user cannot write another
  user's data.
- **Public API** (`app/api/public.py`): `/api/public/quizzes`, `/api/stats`,
  `/api/users/{username}`, `/api/stats/user/{username}`.
- **Quiz API** (`app/api/quizzes.py`): canonical quiz lookup and share-link
  resolution by id or slug, plus a play counter.
- **AI API** (`app/api/ai.py`): `/api/ai/generate`, `/api/ai/upload`,
  `/api/import`, `/api/ai/health`.
  - OpenRouter-first provider chain, then Gemini, then Ollama.
  - File extraction for PDF, DOCX, ODT, RTF, text, and images.
  - Quizlet/generic URL import and `question | answer` text import.
  - SSRF protection, upload size caps, and per-IP rate limiting.
- **Admin API** (`app/api/admin.py`): user list, delete user, delete quiz,
  toggle admin, ban/unban, and audit log. Primary admin `adamtech2024` is
  protected.
- **Legacy migration** (`app/migrate.py`):
  - Imports users, password hashes, quizzes, questions, attempts, likes,
    activity, scores, progress, and unexpired reset tokens.
  - Preserves quiz IDs and play counts.
  - Idempotent: safe to run repeatedly.
  - CLI: `python -m app.migrate [--data-dir DIR] [--dry-run]`.
- **Frontend shell** (`templates/index.html`, `static/css/app.css`,
  `static/js/app.js`) copied from the refactored V5.1 UI and wired to the new
  backend. Reset links accept both `?reset_token=` and `?token=`.
- **Runner and dependencies**: `run.sh` (auto-detects a Python with the
  dependencies), `requirements.txt`, `requirements-dev.txt`.
- **Tests**: 30 pytest tests covering auth, sessions, password reset, sync,
  public discovery, private quizzes, admin permissions, SSRF guards, password
  hashing, and legacy migration idempotency.

### Changed

- New passwords must be at least **8 characters** (was 4 in the old UI).
- Logout now calls `/api/auth/signout` so the server-side session is revoked.
- Signup now honours the server's `isAdmin` flag instead of hardcoding false.
- Profile save no longer attempts to change the username.
- Password-reset links are generated from `APP_BASE_URL` (no host-header
  poisoning).

### Migrated on this machine

- 6 users, 20 quizzes, 364 attempts, 120 activity entries imported from
  `quizforge-original/data` into `var/quizforge.db`.
- 3 expired reset tokens were skipped.

### Not in this patch (next patches)

- Google/GitHub OAuth routes (guide is ready in `OAUTH.md`).
- The 35-tool catalogue and the flatter 2D visual pass.
- Postgres, background job queue, email verification.

### Revert

Code only:

```bash
git revert patch-1
```

Or, before deploying anything newer:

```bash
git reset --hard 510ad02   # back to the docs-only commit
```

The migration does **not** modify `quizforge-original/data`; it only reads it.
To discard the imported database, stop the app and delete `var/quizforge.db`
(and any `-wal`/`-shm` files), then re-run `python -m app.migrate` when ready.
