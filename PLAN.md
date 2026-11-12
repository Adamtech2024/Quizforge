# QuizForge 2 — Build Plan (same UI, Python-first, Xenon-parity+)

> Goal: keep QuizForge's dark-obsidian/gold UI and existing views, but ship an
> all-rounder study platform that matches Xenon Study's breadth and beats it on
> speed, openness, privacy, offline use, and core learning quality.

> Legal/ethical note: we will build **original implementations** of feature
> categories. We will not copy Xenon's code, assets, copy, branding, or content.
> Feature parity is fine; plagiarism is not.

### Current status — 2.0.0-beta.1 (2026-11-12)

- **Shipped:** Patches 1–13 (tagged `patch-1` … `patch-13`).
- **Live tools:** 34 of 41 — all learning, research, visual, and utility tools,
  plus AuTron Mailings and Survey & Questions.
- **Still `soon` (phase 4):** Community, Public Courses, Study Rooms, Live Quiz,
  Classrooms, Parent Portal, AuTron Academy Architect.
- **Beta focus:** the full study loop (create → study → review → exam →
  progress) plus every content/AI tool, all free, no paywall.
- See `CHANGELOG.md` for what each patch added and `BETA.md` for the release
  checklist.

### Locked decisions

- **Scope:** all eight clusters plus your named tool list are committed (see
  §2b). Nothing is "nice to have".
- **Business model:** **everything free for now.** No premium, no credits, no
  paywall. Keep the data model ready for a future premium tier, but ship all
  features unlocked.
- **AI:** **OpenRouter-first** (OpenAI-compatible API), using free models where
  possible, with a configurable fallback chain. Gemini/Ollama remain adapters.
- **Auth:** email/password **plus Google and GitHub OAuth** (see `OAUTH.md`).
- **Content:** start empty. No seeded quizzes/courses; onboarding creates the
  first one.
- **Deployment:** bare metal on your i7-4th-gen / 8 GB / 240 GB SSD laptop.
  **No Docker.** Python venv + systemd + Caddy/Nginx, public ingress via the
  existing Pangolin `.tunnelmy.app` tunnel.
- **Data:** migrate everything — users, hashes, quizzes, attempts, likes,
  activity, avatars, admins — and preserve old share links.
- **UI:** same layout, accents, fonts, and views, but **slightly more 2D and
  simpler** (see §1a).
- **Build style:** parallel workstreams (subagents/worktrees) where interfaces
  are stable, so the large scope ships faster.

---

## 1. Principles

1. **Same UI, slightly flatter.** No redesign. Existing views (`home`,
   `explore`, `dashboard`, `create`, `detail`, `play`, `settings`, `admin`) keep
   their layout, gold accents, serif headings, and views. We only strip depth —
   see §1a. New tools are new views in the same design language.
2. **Python-first.** FastAPI + SQLite + server-rendered shell + vanilla ES
   modules. No Node build step, no React rewrite — fastest to ship and easiest to
   keep the current CSS.
3. **Fix while building.** Security/data-integrity fixes from `AUDIT.md` land in
   Phase 0, not "later".
4. **Everything free.** No credits, no paywall, no premium gate. Every feature
   ships unlocked. Keep optional `plan`/`entitlement` columns in the schema so a
   future tier is a config change, not a migration.
5. **Offline-first.** PWA + local cache + background sync from day one.
6. **One source of truth.** Delete the stale HTML files; the served template is
   the only frontend.
7. **Ship in parallel.** Stable interfaces first, then independent workstreams
   (auth, learning core, AI studio, social/classroom, platform) so the scope
   lands in weeks, not months.

---

## 1a. UI direction — same identity, a little more 2D

Keep everything that makes QuizForge *QuizForge*; remove only the depth cues that
make it feel heavy. This is a **CSS-token change**, not a layout change.

**Keep**
- Dark obsidian background (`#07070a` / `#0d0d12` / `#131318`).
- Gold accent ramp (`#c8a84b`, `#f0ca55`, `#e8cfa0`) and the light theme.
- Playfair Display headings, DM Sans body, DM Mono numerics.
- Every view, route, nav item, card grid, and modal position.
- Gold gradient text on the logo/hero (it is brand, not depth).

**Flatten**
| Current | Change to |
|---|---|
| `backdrop-filter: blur(18px) saturate(160%)` on nav | Solid `--bg` at 96% opacity, 1px border |
| `.glass` blur + `translateY(-2px)` hover + big shadow | Flat `--bg2` panel, 1px border, border-color hover only |
| Card hover lift + `--sh` (0 8px 32px) | No lift; border brightens to `--border2` |
| Radial "orbs" behind hero | Remove (or one very faint static radial at 4% opacity) |
| `linear-gradient` buttons + colored glow shadows | Flat `--gold` fill, no glow; hover = `--gold2` |
| `border-radius: 22px` large cards | `12px` cards, `8px` controls (smaller radius reads flatter) |
| Heavy modal shadow + blur overlay | `rgba(0,0,0,.7)` overlay, no blur, 1px border modal |
| Grid-line background texture | Keep at half opacity — it is cheap and adds identity |
| Decorative `translateY` animations | Keep only functional transitions (`.15s`), no float/lift |

**Net effect:** same screens, same colors, same type — reads as a crisp 2D
editorial dashboard instead of a glassy 3D one. Cheaper to render on the i7's
integrated GPU and on low-end phones. All changes go through the existing
tokens in `static/css/app.css`, so they are reversible and apply to every new
tool automatically.

**Rules for new tool views:** flat panels, 1px gold-tinted borders, one accent
per screen, no nested cards, no glow, no gradient except brand text. Every new
view is a `templates/partials/<tool>.html` + `static/js/tools/<tool>.js` pair.

---

## 2. What Xenon Study has (public inventory)

### Study & notes
Notes editor with AI co-writer ("Yuki"), summarize/expand/simplify selection,
file import, source-context inclusion, shared notes, summarizer, study plan
builder (day-by-day from topics/files/links/deadline), visual tutor (whiteboard
sketch + narration), roadmap, mind map, graph, flowchart, table generator,
speed reader, Pomodoro, study timer, syllabus calendar (extract dates from a
syllabus PDF), materials library (folders, YouTube, web links, files), structured
mastery curriculum ("Xenon Horizon"), passive progress (knowledge points,
retention, heatmap, due reviews), streaks/freezes/badges, "My Sentinel" mastery
and attendance ledger.

### Quizzes & tests
Quiz generator from any material (source indexing, analytics, sharing, saved
quizzes/folders, print preview, recorded attempts), manual quiz, test maker
(timed mock exams, past-paper upload/extraction, marking scheme, original paper
pages, MCQ + short answer, server-side grading, autosave/restore), exam gallery
(GCSE/A-Level/AP/IB/Junior Cert/India/Abitur/Baccalauréat/Pakistan boards,
2018–2025), exam anxiety simulator, reverse-mastery flashcards, results panel,
flashcards (AI-generated, FSRS spaced repetition, fast review, deck stats, due
today, Again/Hard/Good/Easy, bookmark, Anki `.apkg` import, manual decks, print,
share, audio cards), community Q&A ("OmniHelp") with quizzes/polls/badges,
expert debate, Socratic tutor (attachments, personalities), AI tutor/chat with
streaming and "Deep Think", Feynman lab, blurt/free-recall mode, arcade games.

### Audio & voice
Lecture Lab (real-time transcription, AI highlights, lecture script, audio),
Lecture AI (lecture → quiz/flashcards/notes), Podcast Studio (two-host audio,
saved library, Q&A), OmniTranslate (oral exam with TTS + speech recognition +
examiner AI + report), narration, audio cards.

### Visual & writing
Mind map, graph, flowchart, whiteboard/visual board, visual tutor, image
generator, presentations, table generator, essay tool, academic tone, critical
thinking, steel-man, rubric decoder, summarize, notes.

### Classroom / parent / social
Classroom manager (classes, join codes, learners, attendance, report cards),
teacher suite (documents/shared docs, analytics), parent portal (link student,
pulse feed, grades, pause access, screen-time, strict/open learning, messages),
organizations, community (posts, replies, polls, badges, media), study rooms
(chat, files, video, code), leaderboards, shop (avatars/badges), referrals,
friend pass, notifications, calendar reminders.

### Platform
Credits + Stripe pricing + premium/unlimited promo, admin dashboard (users,
banned IPs, DB overview, purge, live activity, premium grants, credits, account
preview, AI usage, security), Chrome-extension login, i18n (EN/ES/FR/DE/AR…),
RTL, PWA/offline, theme toggle, mobile bottom nav, study utilities (timer,
calculator), server-verified activity, analytics.

---

## 2b. Final tool catalogue (your names, locked)

Every tool below is committed. **Bold** = your final name. Route slugs are
stable so links never break; display names can change later without a redirect.

### Learn & practise
| Tool | Former name | What it does | Phase |
|---|---|---|---|
| **QuizForge Quizzes** | — | Create, AI-generate, share, play (study/test/practice/adaptive) | 0–1 |
| **Flashcards** | — | FSRS-5 review, Anki `.apkg` import/export, print, audio cards | 1 |
| **Study Lab** | — | One workspace: due cards, weak questions, notes, timer, next action | 1 |
| **Test / Examinations** | — | Timed mock papers, past-paper upload, mark scheme, autosave, grading | 1 |
| **AuTron Train Memory** | Xenon Void | Memory drills: blurt, reverse mastery, recall ladders, retention curve | 1–2 |
| **Speed Reader** | — | RSVP + chunked reading with comprehension checks and WPM tracking | 2 |
| **AI Pomodoro** | — | Focus timer that adapts session length to task difficulty and fatigue | 1 |
| **Study Roadmaps** | — | Day-by-day plan from topics/files/deadline, reacts to mastery | 2 |
| **AuTron Dailys** | Xenon Horizon | Daily mastery curriculum: knowledge points, streaks, due reviews, heatmap | 2 |
| **Arcade** | — | Learning games: match, speed quiz, memory, boss rounds, class leaderboards | 1 |

### Read, write, research
| Tool | Former name | What it does | Phase |
|---|---|---|---|
| **OLearn** | OmniLearn | Personalised learning path: diagnose → explain → practise → prove mastery | 2 |
| **Notes** | — | Markdown/LaTeX/code editor with AI co-writer and shared notes | 2 |
| **Note Summarization** | — | Summarise text, files, URLs, YouTube; keep citations | 2 |
| **AuTron Real Sources** | Xenon Scholar | Research with real, linked sources; no fabricated citations | 2 |
| **AI Tutor** | — | Streaming chat, Socratic/Gentle/Challenging, attachments, deep think | 2 |
| **Visual Tutor** | — | Whiteboard sketch + narration for any concept | 2 |
| **Debate with/watch AI** | Expert Debate | Watch two AI experts argue a topic, then join or judge | 2 |
| **Time Traveler Interview** | — | Chat with historical figures, grounded in real biographies | 2 |
| **Tone Rewriter** | Academic Tone Slider | Slider from casual → academic, with diff and rationale | 2 |
| **Essay Feedback** | — | Rubric-based marking, structure/evidence/clarity notes, rewrite plan | 2 |
| **Lecture** | — | Live transcription, AI highlights, lecture → notes/quiz/flashcards | 2 |
| **Podcast** | — | Two-host audio episodes from any material, saved library | 2 |
| **OTranslator** | Omni Translate | Translate text/docs, plus oral-exam mode with TTS + speech + report | 2 |
| **AuTron Mailings** | Xenon Dispatcher | Draft, schedule, and send study/class emails and digests | 3 |

### Visual & structured
| Tool | Former name | What it does | Phase |
|---|---|---|---|
| **AI Mindmap** | — | Expandable mind map from a topic, note, or file | 2 |
| **Graph Maker** | — | Function/data graphs, export SVG/PNG | 2 |
| **Flowchart Maker** | — | Drag-and-drop flowcharts, export and embed | 2 |
| **Whiteboard** | — | Infinite canvas, shapes, text, images, share/export | 2 |
| **Table Gen** | — | AI-built comparison/study tables, CSV export | 2 |
| **Presentation Gen** | — | Slide deck from notes/topic, speaker notes, export | 2 |
| **Survey & Questions** | — | Build surveys/polls/questionnaires, collect and analyse responses | 3 |

### Social, teaching, groups
| Tool | Former name | What it does | Phase |
|---|---|---|---|
| **Community** | — | Posts, replies, polls, media, badges, moderation | 3 |
| **Public Courses** | — | Publish a course of quizzes/decks; enrol, track, certificate | 3 |
| **Study Rooms** | — | Realtime chat, presence, shared files, co-study | 3 |
| **Live Quiz** | — | Kahoot-style join-code game with live scoreboard | 3 |
| **Classrooms** | — | Classes, join codes, assignments, attendance, report cards | 3 |
| **Parent Portal** | — | Link a student, progress feed, grades, pause access, messages | 3 |
| **AuTron Academy Architect** | Xenon Academy Architect | Generate a full course: syllabus, lessons, quizzes, decks, schedule | 2–3 |

### Utilities
| Tool | Former name | What it does | Phase |
|---|---|---|---|
| **Template Hub** | — | Ready-made study + business templates (plans, essays, decks, trackers) | 2 |
| **AuTron-Calc** | OmniCalc | Scientific/graphing calculator + unit and grade calculators | 1 |
| **AuTron Filing Sorter** | Xenon Sorter | Auto-sort notes/files/quizzes into folders and tags | 2 |

**Count:** 35 tools + the 8 clusters. All free, all in the same shell, all
reachable from a single "Tools" launcher (searchable command palette) so the
nav stays as clean as it is today.

**Naming rules:** "AuTron" prefix only on the five AuTron-branded tools above.
Everything else is plain-English so it is obvious to a first-time student.
Display names live in one `TOOLS` registry (`static/js/core/tools.js`) so a
rename is one line.

---

## 3. Where QuizForge 2 wins

| Xenon weakness | QuizForge 2 answer |
|---|---|
| Credits/paywalls create friction | **Everything free**; no credits for study/create/teach |
| Heavy 500 KB+ JS SPA | Lightweight vanilla ES modules; instant loads on mobile |
| Purple/generic SaaS look | Distinct dark-obsidian + gold luxury UI, serif headings |
| Glossy 3D depth everywhere | Flatter 2D panels — faster to render, easier to read |
| Closed platform | Open API, webhooks, full data export (Anki/Quizlet/CSV/JSON) |
| Cloud-only AI | Pluggable AI: OpenRouter free models, Gemini, **local Ollama** for privacy |
| Ads/analytics scripts | Privacy-first: no ad trackers, self-hostable |
| Offline is partial | True offline-first PWA with sync queue |
| Classroom/parent features are paid | Free teacher + parent tools |
| Breadth without depth | Better quiz quality: source grounding, citations, per-option explanations |
| Generic flashcards | FSRS + exam mode + match game + adaptive in one loop |
| No real-time free multiplayer | Free Kahoot-style live rooms + study rooms |
| Dark patterns in streaks | Healthy streaks with freezes, no punishment loops |

Differentiators to build after parity:
- **Source-grounded AI with citations** (every question links to the source passage).
- **Adaptive study coach**: daily plan that reacts to mastery, time, and exam date.
- **One-click "exam pack"**: quiz + flashcards + printable paper + mark scheme.
- **Local-first AI** (Ollama) for schools/privacy.
- **Proof-of-learning certificates** and shareable result cards.
- **Browser extension / share target** to capture any page into QuizForge.
- **Integrations**: Anki, Quizlet, Kahoot, Google Classroom, Canvas, Notion.

---

## 4. Architecture (fastest Python path)

```
quizforge2/
├── app/
│   ├── main.py                 # FastAPI app, middleware, lifespan
│   ├── config.py               # env, settings, feature flags
│   ├── db.py                   # SQLAlchemy engine/session, SQLite
│   ├── models.py               # ORM models
│   ├── schemas.py              # Pydantic request/response
│   ├── auth.py                 # sessions, CSRF, password hashing, deps
│   ├── oauth.py                # Google + GitHub authorization-code flow
│   ├── deps.py                 # current_user/require_admin
│   ├── api/
│   │   ├── auth.py  users.py  quizzes.py  attempts.py
│   │   ├── decks.py notes.py materials.py
│   │   ├── ai.py  study_plans.py  calendar.py
│   │   ├── classrooms.py  parents.py  community.py
│   │   ├── rooms.py  notifications.py  admin.py
│   │   ├── export.py  import_.py  public.py
│   ├── services/
│   │   ├── fsrs.py  scoring.py  adaptive.py  analytics.py
│   │   ├── files.py  youtube.py  ocr.py  transcription.py
│   │   ├── email.py  sharing.py  search.py
│   ├── ai/
│   │   ├── provider.py         # OpenRouter-first, OpenAI-compatible + Gemini/Ollama
│   │   ├── router.py           # model allowlist, free-tier routing, fallback chain
│   │   ├── prompts.py          # quiz, notes, tutor, plan, mindmap...
│   │   ├── jobs.py             # async job table + SSE
│   │   └── grounding.py        # citations / source scoping
│   └── tasks.py                # background workers
├── templates/
│   ├── index.html              # shell, all views (same UI)
│   └── partials/               # tool views
├── static/
│   ├── css/app.css             # existing tokens + new components
│   ├── js/
│   │   ├── core/{api,db,router,auth,ui,toast}.js
│   │   ├── views/{home,explore,dashboard,create,detail,play,settings,admin}.js
│   │   ├── tools/{flashcards,exam,match,notes,plan,mindmap,graph,tutor,...}.js
│   │   └── app.js              # bootstrap
│   ├── icons/  manifest.webmanifest  sw.js
├── migrations/                 # Alembic
├── tests/                      # pytest + Playwright
├── uploads/                    # local files (later S3/R2)
├── .env.example  requirements.txt  README.md
```

- **DB:** SQLite now (WAL, FKs, indexes), SQLAlchemy 2 + Alembic. Postgres-ready.
- **Auth:** email/password **plus Google and GitHub OAuth**. HttpOnly
  `SameSite=Lax` session cookie + CSRF token; Argon2id (`argon2-cffi`) with
  PBKDF2 fallback; rate limiting; OAuth uses authorization-code + PKCE + `state`,
  links to an existing account by verified email, never auto-merges on an
  unverified email. Full setup in `OAUTH.md`.
- **Sessions:** server-side session rows so logout/ban/password-change revoke
  instantly; rotate session ID on privilege change.
- **AI:** OpenRouter-first. One OpenAI-compatible client (`base_url`,
  `api_key`, `model`), a model allowlist, and a fallback chain:
  free OpenRouter model → paid OpenRouter model (if enabled) → Gemini → local
  Ollama. Use `ai_jobs` for long generations and SSE for streaming; cache by
  prompt hash; hard timeouts/quotas; treat source text as untrusted data.
  Never hardcode keys; per-user rate limits and a kill switch per provider.
- **Files:** pypdf, python-docx, python-pptx, openpyxl, `youtube-transcript-api`,
  optional Tesseract OCR, optional `faster-whisper` for audio.
- **Email:** provider-agnostic `services/email.py` — `console` (dev, logs the
  link), `smtp` (Gmail App Password: free, no domain, ~500/day), `resend`
  (needs a verified domain). Password reset and verification always work in dev.
- **Flashcards:** `py-fsrs` (FSRS-5).
- **Realtime:** WebSockets for study rooms + live quiz; Redis optional later.
- **PDF/print:** browser print CSS (no server PDF dependency).
- **TTS/STT:** Web Speech API first; server TTS optional later.
- **PWA:** manifest + service worker + IndexedDB queue.
- **Tests:** pytest + httpx; Playwright for the core journeys.

### Core data model (first cut)
`users`, `oauth_accounts`, `sessions`, `quizzes`, `questions`, `attempts`, `attempt_answers`,
`decks`, `cards`, `card_reviews`, `notes`, `folders`, `materials`,
`study_plans`, `plan_days`, `plan_tasks`, `calendar_events`, `classrooms`,
`class_members`, `assignments`, `submissions`, `attendance`, `parent_links`,
`comments`, `ratings`, `likes`, `follows`, `reports`, `notifications`,
`rooms`, `messages`, `badges`, `user_badges`, `xp_events`, `streaks`,
`shares`, `ai_jobs`, `audit_log`, `api_keys`, `feature_flags`, `settings`.

### API surface (first cut)
```
POST /api/auth/signup|signin|signout|forgot|reset|verify
GET  /auth/{google|github}/login|callback|link
GET  /api/me
GET  /api/users/{username}          # public profile only
CRUD /api/quizzes  /api/quizzes/{id}/questions
POST /api/quizzes/{id}/attempts     /api/attempts/{id}/answer|finish
CRUD /api/decks  /api/decks/{id}/cards
POST /api/decks/{id}/review
CRUD /api/notes  /api/folders  /api/materials
POST /api/ai/generate|chat|jobs/{id}   # SSE
CRUD /api/study-plans  /api/calendar
CRUD /api/classrooms  /api/assignments  /api/attendance
GET  /api/parent/{student}
CRUD /api/community/posts  /api/community/polls
WS   /ws/rooms/{id}   /ws/live/{code}
GET  /api/notifications
CRUD /api/admin/*
GET  /api/public/quizzes  /api/public/stats
POST /api/import/{anki|quizlet|csv|json|youtube|url|file}
GET  /api/export/{quiz|deck|results|account}
```

### Deployment — bare metal on the i7 box (no Docker)

Target hardware: **i7-4th-gen MQ (4 cores / 8 threads), 8 GB RAM, 240 GB SSD**.
That is plenty for this stack; the plan is tuned for it.

```
Internet
  │
Pangolin tunnel  ── existing *.tunnelmy.app ingress (unchanged)
  │
Caddy            ── TLS, gzip/brotli, static cache, rate limit
  │              └── 127.0.0.1:8000
uvicorn (2 workers) ── FastAPI app, SSE, WebSockets
  ├── SQLite (WAL)          ~/quizforge2/var/quizforge.db
  ├── uploads/              ~/quizforge2/var/uploads
  └── worker (systemd)      AI jobs, imports, email, transcription
```

- **Runtime:** Python 3.12 in `~/quizforge2/.venv`. `requirements.txt` pinned;
  `pip install -r requirements.txt` is the whole install.
- **Process:** two systemd units — `quizforge.service` (uvicorn, 2 workers,
  `--proxy-headers`) and `quizforge-worker.service` (job runner). Restart
  always, `MemoryMax=3G` on each so 8 GB never swaps hard. `journalctl` for logs.
- **Reverse proxy:** Caddy listens on `127.0.0.1:8000`-facing port and is the
  only public process. Automatic HTTPS if a domain is used; behind Pangolin the
  tunnel terminates TLS and Caddy trusts `X-Forwarded-*` from localhost only.
- **SQLite tuning for this box:** `journal_mode=WAL`, `synchronous=NORMAL`,
  `busy_timeout=5000`, `cache_size=-64000` (64 MB), `mmap_size=256MB`, one writer
  at a time (worker writes are queued). At this scale SQLite outlasts Postgres;
  swap to Postgres only if concurrent writers pass ~20/s.
- **Static assets:** Caddy serves `static/` directly with long cache headers;
  app only serves HTML/API. Keeps uvicorn workers free for SSE/WebSockets.
- **AI:** outbound only to OpenRouter / Gemini; Ollama optional on the same box
  with `OLLAMA_NUM_PARALLEL=1` and a small model (e.g. 3B) so it fits in RAM.
  No inbound AI ports.
- **Uploads/transcription:** local disk. Whisper runs only in the worker, one job
  at a time, `small` model by default; browser transcription is the free default.
- **Backups:** nightly `sqlite3 .backup` to `var/backups/` + `rsync` uploads to
  a second disk; keep 14 daily / 8 weekly; restore drill in `README.md`.
- **Monitoring:** `/health` (DB + disk + AI provider), systemd `OnFailure=`
  alert, simple log rotation via journald caps.
- **Updates:** `git pull && ./deploy.sh` (pip install, alembic upgrade, restart,
  health check, auto-rollback on failure). No containers, no orchestration.

### Full migration (old QuizForge → QuizForge 2)

One-time importer, run before first public boot, idempotent and re-runnable:

1. Read `data/*/account.json` and `data/*/storage.json` (plus the global
   `storage.json` if present). Never mutate the originals; work on a copy.
2. Create `users` with the **same usernames and numeric IDs**, keep the legacy
   SHA-256 hash in `password_hash` with `algo='sha256'`, and rehash to Argon2id
   on the user's next successful login. OAuth-linked accounts keep a null hash.
3. Import quizzes/questions with their **original IDs** and a `legacy_id` column,
   so old `/q/<id>` and `/api/quizzes/<id>` share links resolve unchanged. Add
   permanent redirects from any old path shape.
4. Import attempts, answers, likes, comments, ratings, activity, avatars,
   admin flags, and bans. Preserve timestamps.
5. Import `data/uploads/*` avatars/files into `var/uploads/` with the same
   filenames; rewrite any absolute old URLs to relative.
6. Verify: counts match per table, spot-check 10 random users and quizzes, log a
   `migration_report.json` with rows read/written/skipped and every skipped
   reason. Abort the whole import on any integrity error (single transaction).
7. Keep the old `data/` directory read-only as the rollback source for 30 days.

---

## 5. Phased roadmap

Estimates are **agent build-days** (rough), not calendar promises.

### Phase 0 — Foundation + security (3–4 days) — P0
- [ ] Rotate leaked keys; `.env`-only config; fail fast.
- [ ] Sessions + CSRF + Argon2/PBKDF2; lock down sync/profile/admin.
- [ ] **Email/password auth hardened** + **Google and GitHub OAuth**
      (authorization code + PKCE + state; account linking by verified email).
- [ ] Split `HTML_PAGE` into `templates/` + `static/`; delete stale HTML.
- [ ] **2D UI token pass** (§1a): flat panels, no blur/glow/lift, same layout.
- [ ] **Tools launcher** + `TOOLS` registry so all 35 tools have a home.
- [ ] SQLite schema + Alembic + **full legacy importer** (users, quizzes,
      attempts, likes, activity, avatars, admins, share-link IDs).
- [ ] Atomic writes / transactions; per-user authorization everywhere.
- [ ] Fix play-engine bugs (wrong-question review, score denominator, fill
      matching, adaptive label).
- [ ] XSS pass (`textContent`, escaped attributes, no user data in inline JS).
- [ ] `requirements.txt`, `.env.example`, README, `deploy.sh`, systemd units,
      pytest + CI.
- [ ] Remove `data/` from VCS and purge history.

**Exit:** the migrated site runs on the i7 box behind Pangolin with the same
UI (flatter), Google/GitHub/email login works, old share links resolve, and all
P0/P1 audit items are closed.

### Phase 1 — Core learning suite (5–7 days) — P1
- [ ] **Flashcards**: generate from quiz/material, review (Again/Hard/Good/
      Easy, keys 1–4), due queue, deck stats, bookmark, print, share.
- [ ] **Anki `.apkg`/`.anki2` import + Anki/Quizlet/CSV/JSON export.**
- [ ] **Test / Examinations**: printable paper, mark scheme, timer,
      autosave/restore, MCQ + short answer, server-side grading.
- [ ] **Study Lab**: one screen that shows due cards, weak questions, next
      action, timer, and recent notes.
- [ ] **Arcade**: match game, speed quiz, memory run, review-missed, mistake
      journal.
- [ ] **AuTron Train Memory**: blurt/free recall, reverse mastery, recall
      ladders, retention curve.
- [ ] **Real adaptive engine**: per-question difficulty + ability estimate.
- [ ] **TTS + speech answers** (Web Speech API).
- [x] **AI Pomodoro** (adaptive focus timer + energy/difficulty + coach) and a
      plain study timer.
- [ ] **AuTron-Calc**: scientific/graphing calculator, unit + grade helpers.
- [ ] **Streaks, XP, badges, daily goal** (healthy, freeze-friendly).
- [ ] **Analytics**: per-question accuracy, time, mastery heatmap, retention.

**Exit:** a student can create → study → review → take an exam → see progress,
entirely offline after first load.

### Phase 2 — Content & AI tools (8–12 days) — P1
- [x] **Notes** (Markdown/LaTeX/KaTeX/code) + AI co-writer: summarize,
      expand, simplify, rewrite, academic tone, outline, custom prompts.
      Local library plus anonymous read-only share snapshots.
- [x] **Note Summarization** (text/file/URL/YouTube, citations kept).
- [x] **AI Mindmap**, **Graph Maker**, **Flowchart Maker**, **Table Gen**,
      **Whiteboard**.
- [x] **Presentation Gen** (deck from notes/topic, speaker notes, present/
      HTML export).
- [x] **Study Roadmaps** (day-by-day plan from topics/deadline, adapts to
      quiz mastery). Calendar + syllabus date extraction still to build.
- [x] **AuTron Dailys**: daily mastery curriculum from due cards and weak
      quizzes, knowledge points, streaks, and a consistency heatmap.
- [ ] **Materials library**: folders, YouTube links/transcripts, web links,
      files, extracted text.
- [x] **AI Tutor** (SSE streaming with Socratic/Gentle/Challenging/Exam/
      Explain modes, attachments, deep think, export; local fallback).
- [x] **OLearn**: diagnose → explain → practise → prove mastery loop.
- [x] **Visual Tutor** (SVG flow/diagram/timeline sketch + step narration,
      play-through, SVG/PNG export; local outline fallback).
- [x] **Debate with/watch AI** (two advocates argue round by round, watch
      play-through, judge/reveal, verdict + key points; local fallback).
- [x] **Time Traveler Interview** (grounded historical-figure chat with
      confidence badges, follow-up suggestions, export; local scaffolding).
- [x] **Tone Rewriter** (tone presets + intensity + change list/rationale).
- [x] **Essay Feedback** (criterion scores, strengths/fixes, rewrite plan).
- [x] **AuTron Real Sources** (real linked sources, no fabricated citations).
- [ ] **Lecture** (browser/Whisper transcription, highlights, → quiz/notes/
      flashcards).
- [ ] **Podcast** (two-host TTS, saved episodes, export audio).
- [ ] **OTranslator** (text/doc translation + oral-exam mode with TTS, speech,
      report).
- [x] **Speed Reader** (RSVP/chunked reading + comprehension checks + WPM
      tracking).
- [x] **Template Hub** (study + business templates that open in Notes,
      Essay Feedback, Presentation Gen, or Roadmaps).
- [x] **AuTron Filing Sorter** (auto-sort notes/files/quizzes into folders/tags).
- [ ] **AuTron Academy Architect** (course: syllabus, lessons, quizzes, decks,
      schedule).
- [ ] **New question types**: ordering, matching, hotspot/image, numeric, cloze,
      short answer, drag-and-drop.
- [ ] **Rich question editor**: Markdown, KaTeX, code, images, audio.
- [ ] **Question bank**, templates, bulk import/export.
- [ ] **AI co-pilot**: rewrite, explain, distractors, per-option explanations,
      translate, make harder/easier.

**Exit:** every tool in §2b has a working view, and every Xenon "study tool"
category has a QuizForge equivalent.

### Phase 3 — Social, classrooms, parents (6–8 days) — P2
- [ ] Public profiles, follow, activity feed.
- [ ] Comments, ratings, reports/moderation.
- [ ] Collections/folders, full-text search, trending/recommended.
- [ ] Leaderboards (global/friends/class).
- [ ] **Community**: posts, replies, polls, badges, media.
- [ ] **Public Courses**: publish course of quizzes/decks, enrol, track,
      certificate.
- [ ] **Study Rooms** (WebSocket chat, files, presence).
- [ ] **Live Quiz** (Kahoot-style, join code, realtime scoreboard).
- [ ] **Classrooms**: create/join codes, learners, assignments, submissions,
      attendance, report cards.
- [ ] **Teacher suite**: class analytics, per-question stats, shared documents.
- [ ] **Parent Portal**: link student, progress feed, grades, pause access,
      screen-time, messages, strict/open mode.
- [ ] **Survey & Questions**: build surveys/polls/questionnaires, collect and
      analyse responses.
- [ ] **AuTron Mailings**: draft, schedule, send study/class emails and digests.
- [ ] **Organizations** (school/department grouping).
- [ ] Notifications (in-app, email, push).
- [ ] Shop/avatars/themes (cosmetic, no pay-to-win).
- [ ] Referrals / friend pass.

**Exit:** a teacher can run a class; a parent can follow progress; friends can
study live; public courses and surveys work end to end.

### Phase 4 — Platform, scale, polish (5–7 days) — P2
- [ ] PWA install + offline queue + background sync.
- [ ] i18n + RTL (start EN, add ES/FR/DE/AR).
- [ ] WCAG AA accessibility pass (focus traps, labels, contrast, keyboard).
- [ ] Admin: analytics, audit log, feature flags, account preview, AI usage.
- [ ] Public API + API keys + webhooks.
- [ ] Chrome extension / share target / embed widget / QR.
- [ ] Email digests + push + calendar reminders.
- [ ] SEO: SSR/meta/OG for public quizzes, sitemap, structured data.
- [ ] Performance: indexes, pagination, query caching, image optimization
      (local Caddy cache — no external CDN needed).
- [ ] Monitoring, backups, restore drills, `/health`, systemd failure alerts.
- [ ] Security review / dependency audit / pen-test checklist.

**Exit:** production-ready on the i7 box — fast, accessible, observable, and
still fully free.

### Phase 5 — Differentiators (ongoing)
- [ ] Source-grounded citations for every generated question.
- [ ] Adaptive study coach (daily plan reacts to mastery/exam date).
- [ ] One-click exam pack (quiz + deck + paper + mark scheme).
- [ ] Local AI mode (Ollama) + privacy dashboard.
- [ ] Proof-of-learning certificates + result cards.
- [ ] Integrations: Anki, Quizlet, Kahoot, Google Classroom, Canvas, Notion.
- [ ] Native mobile wrappers (Capacitor) once PWA is solid.
- [ ] *Only if you ever want it:* optional premium tier for heavy AI — schema
      hooks exist, nothing is gated today.

---

## 6. Feature parity matrix

Legend: ✅ exists · 🟡 partial · ⬜ to build · Phase = planned phase.

| Capability | QuizForge now | Target | Phase |
|---|---|---|---|
| AI quiz generation | ✅ Gemini/AuTron | OpenRouter + citations/jobs/cache | 0/2 |
| Manual quiz builder | ✅ | + new types, rich editor | 2 |
| Import Quizlet | 🟡 URL scrape | + CSV/JSON/Anki/Kahoot | 1/2 |
| Explore/public library | ✅ | + search/sort/pagination | 2/3 |
| Play modes | ✅ study/test/practice/adaptive | real adaptive | 1 |
| **Flashcards** | ✅ local SRS | FSRS-5, Anki, print, stats | 1 |
| **Test / Examinations** | ✅ timed + autosave | past papers, grading, mark scheme | 1 |
| **Study Lab** | ✅ | unified daily workspace | 1 |
| **Arcade** | ✅ Match, Speed, Memory | + boss rounds | 1 |
| **AuTron Train Memory** | ✅ | blurt, reverse mastery, ladders | 1–2 |
| **AuTron-Calc** | ✅ | scientific/units/grades | 1 |
| **AI Pomodoro** | ✅ | adaptive focus timer + coach | 1 |
| **Notes** + co-writer | ✅ | editor + AI co-writer + share links | 2 |
| **Note Summarization** | ✅ | text/file/URL/YouTube | 2 |
| **AI Mindmap** | ✅ | SVG/expandable | 2 |
| **Graph Maker** | ✅ | functions/data + export | 2 |
| **Flowchart Maker** | ✅ | drag nodes + connect + export | 2 |
| **Table Gen** | ✅ | AI/manual tables + CSV import/export | 2 |
| **Whiteboard** | ✅ | big canvas + shapes + PNG export | 2 |
| **Presentation Gen** | ✅ | deck + notes + HTML/MD export | 2 |
| **Study Roadmaps** | 🟡 | builder + mastery-adaptive; calendar next | 2 |
| **AuTron Dailys** | ✅ | mastery curriculum + heatmap | 2 |
| **Materials library** | 🟡 uploads | folders, YouTube, web | 2 |
| **AI Tutor** | ✅ | SSE streaming + 5 modes + deep/material | 2 |
| **OLearn** | ✅ | diagnose → master loop | 2 |
| **Visual Tutor** | ✅ | SVG flow/diagram/timeline + narration | 2 |
| **Debate with/watch AI** | ✅ | two advocates + watch + verdict | 2 |
| **Time Traveler Interview** | ✅ | grounded persona chat + confidence | 2 |
| **Tone Rewriter** | ✅ | presets + change list/rationale | 2 |
| **Essay Feedback** | ✅ | rubric scores + rewrite plan | 2 |
| **AuTron Real Sources** | ✅ | real linked sources, verified citations | 2 |
| **Lecture** | ⬜ | browser/Whisper + highlights | 2 |
| **Podcast** | ⬜ | two-host TTS | 2 |
| **OTranslator** | ⬜ | text/doc + oral exam | 2 |
| **Speed Reader** | ✅ | RSVP/chunked + comprehension | 2 |
| **Template Hub** | ✅ | templates open in the right tool | 2 |
| **AuTron Filing Sorter** | ✅ | auto folders/tags | 2 |
| **AuTron Academy Architect** | ⬜ | full course generation | 2–3 |
| Question types | 🟡 MCQ/TF/fill/MS | + 7 types | 2 |
| **Community** | ⬜ | posts/polls/badges | 3 |
| **Public Courses** | ⬜ | publish/enrol/certificate | 3 |
| **Study Rooms** | ⬜ | WebSocket chat | 3 |
| **Live Quiz** | ⬜ | WebSocket quiz | 3 |
| **Classrooms** | ⬜ | classes/assignments/attendance | 3 |
| **Teacher analytics** | ⬜ | per-question/class | 3 |
| **Parent Portal** | ⬜ | link/progress/pause | 3 |
| **Survey & Questions** | ⬜ | build/collect/analyse | 3 |
| **AuTron Mailings** | ⬜ | draft/schedule/send | 3 |
| **Leaderboards** | ⬜ | global/friends/class | 3 |
| **Streaks/XP/badges** | 🟡 local | server-verified | 1/3 |
| **Notifications** | ⬜ | in-app/email/push | 3 |
| PWA/offline | ⬜ | full | 4 |
| i18n/RTL | ⬜ | EN + 4 | 4 |
| Accessibility | 🟡 | WCAG AA | 4 |
| Public API/webhooks | ⬜ | build | 4 |
| Admin analytics/audit | 🟡 basic | full | 4 |
| Google/GitHub OAuth | ⬜ | full + account linking | 0 |
| 2D UI pass | ⬜ | flat tokens, same layout | 0 |
| Credits/payments | none | **everything free** | — |
| Ads/trackers | none | keep none | — |

---

## 7. Decisions — all answered

Everything that used to be an open question is now locked:

| Question | Answer |
|---|---|
| Auth | Email/password + **Google** + **GitHub** OAuth (`OAUTH.md`) |
| Content | **Start empty**; onboarding creates the first quiz |
| Premium | **Everything free**; no credits or paywall |
| Extra tools | Your full list, renamed in §2b — all committed |
| Server | i7-4th-gen MQ, 8 GB RAM, 240 GB SSD, **no Docker** |
| Ingress | Keep the existing **Pangolin `.tunnelmy.app`** tunnel |
| Old data | **Migrate everything** and preserve share links |
| Build style | **Team/parallel workstreams** for speed |
| UI | Same layout/accents/fonts/views, **slightly more 2D** (§1a) |
| AI | **OpenRouter-first**, free models, Gemini/Ollama fallbacks |
| Timing | Plan only for now; **no code until you say go** |

---

## 8. Parallel build plan (when you say go)

Interfaces are fixed in Sprint 0, then five workstreams run concurrently in
separate worktrees. Each stream owns its files, so merges stay clean.

| Stream | Owns | Depends on |
|---|---|---|
| **A. Core + auth** | `app/main.py`, `auth.py`, `oauth.py`, `api/auth.py`, `users.py`, sessions, deploy | nothing |
| **B. Data + migration** | `models.py`, `db.py`, `migrations/`, importer, export | schema draft from A |
| **C. Learning core** | quizzes/attempts API, `services/fsrs.py`, play/exam/match/arcade views | schema draft |
| **D. AI studio** | `ai/*`, `api/ai.py`, notes/summarizer/tutor/mindmap/visual/podcast/lecture tools | `ai_jobs` schema |
| **E. Social + classroom** | community, rooms, classrooms, parent, courses, surveys, mailings | users + notifications schema |

Shared contracts (frozen before parallel work): `models.py` field names, API
routes in §4, `TOOLS` registry, CSS tokens, and the SSE/job envelope.

### Sprint 0 — Foundation (3–4 days)
1. Rotate keys, `.env` config, sessions/CSRF, lock down sync/profile/admin.
2. **Google + GitHub OAuth** end to end (login, callback, linking, errors).
3. Split the monolith; delete stale HTML; apply the **2D token pass**.
4. SQLite schema + Alembic + **full importer** for old `data/`.
5. Fix the play-engine bugs from `AUDIT.md`.
6. pytest + Playwright smoke tests; systemd + Caddy + Pangolin; `/health`.
**Acceptance:** migrated site runs on the i7 box, all three login methods work,
old share links resolve, no P0 audit items left.

### Sprint 1 — Learning core (5–7 days)
1. Flashcards (FSRS-5) + deck stats + Anki `.apkg` import/export.
2. Test / Examinations: printable paper, mark scheme, timer, autosave, grading.
3. Study Lab + Arcade + AuTron Train Memory (blurt/reverse/recall ladders).
4. Real adaptive engine (difficulty/ability).
5. TTS + speech answers; AI Pomodoro; AuTron-Calc.
6. Streaks/XP/badges + dashboard analytics.
**Acceptance:** create → study → review → exam → progress, offline after load.

### Sprint 2 — AI content studio (8–12 days)
1. OpenRouter provider + fallback chain + job queue + SSE + caching.
2. Notes + AI co-writer; Note Summarization (text/file/URL/YouTube).
3. AI Mindmap, Graph Maker, Flowchart Maker, Table Gen, Whiteboard,
   Presentation Gen.
4. Study Roadmaps + calendar + syllabus extraction; AuTron Dailys.
5. Materials library (folders, YouTube, web, files).
6. AI Tutor, OLearn, Visual Tutor, Debate with/watch AI, Time Traveler
   Interview, Tone Rewriter, Essay Feedback, AuTron Real Sources.
7. Lecture, Podcast, OTranslator, Speed Reader, Template Hub,
   AuTron Filing Sorter, AuTron Academy Architect.
8. New question types + rich editor + question bank + AI co-pilot.
**Acceptance:** every tool in §2b has a working view and the AI studio is live.

### Sprint 3 — Social, classrooms, parents (6–8 days)
1. Profiles/follow/feed, comments/ratings/reports, search, trending.
2. Community + Public Courses.
3. Study Rooms + Live Quiz (WebSockets).
4. Classrooms, assignments, submissions, attendance, report cards.
5. Teacher suite + class analytics.
6. Parent Portal + Organizations.
7. Survey & Questions, AuTron Mailings, leaderboards, notifications.
8. Shop/avatars (cosmetic), referrals.
**Acceptance:** teacher runs a class; parent follows progress; friends study live.

### Sprint 4 — Platform & polish (5–7 days)
1. PWA/offline queue + background sync.
2. i18n/RTL; WCAG AA pass.
3. Admin analytics/audit/feature flags.
4. Public API + keys + webhooks; extension/share target/embed/QR.
5. Email digests/push/reminders; SEO/OG/SSR for public pages.
6. Performance (indexes, pagination, local cache), monitoring, backups.
7. Security review + dependency audit.
**Acceptance:** production-ready on the i7 box, fast, accessible, observable.

### Sprint 5 — Differentiators (ongoing)
1. Source-grounded citations for every generated question.
2. Adaptive study coach (daily plan reacts to mastery/exam date).
3. One-click exam pack (quiz + deck + paper + mark scheme).
4. Local AI mode (Ollama) + privacy dashboard.
5. Proof-of-learning certificates + result cards.
6. Integrations: Anki, Quizlet, Kahoot, Google Classroom, Canvas, Notion.

**Minimum credible "overtake" milestone:** Sprint 0 + 1 + 2. After that you have
the full study loop, every content/AI tool, and the migrated user base. Sprints
3–5 add the network effects and scale.
