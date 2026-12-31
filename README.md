# QuizForge 3.1

An all-in-one study platform: quizzes, flashcards, exams, AI study tools, and
research/translation utilities. FastAPI + SQLite + a server-rendered shell with
vanilla ES modules — no Node build step, no Docker.

Version: **3.2.0** — see [BETA.md](BETA.md) for the release checklist.

---

## Requirements

- Python 3.11+ (3.13 recommended)
- No Node.js required at runtime (the front end is plain HTML/CSS/JS)

## Install

```bash
python3 -m venv .venv          # optional but recommended
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# then edit .env (at minimum set SESSION_SECRET)
```

## Configure

`.env` holds all configuration. The essentials:

| Key | Purpose |
| --- | --- |
| `SESSION_SECRET` | Signing key for sessions. Generate with `openssl rand -hex 32`. |
| `APP_HOST` / `APP_PORT` | Bind address. `0.0.0.0` serves the whole LAN. |
| `APP_BASE_URL` | Public URL, used to build OAuth and password-reset links. |
| `DATABASE_URL` | `sqlite:///./data/database/quizforge.db` by default. |
| `OPENROUTER_API_KEY` | Enables the AI tools (free models). Optional — everything degrades gracefully without it. |

**AI is OpenRouter-first**, then Gemini, then Ollama (`AI_PROVIDER_ORDER`). Every
AI tool has a local fallback, so the app is fully usable with no API key at all.

**OAuth** (Google / GitHub) is configured in `OAUTH.md`. Google Classroom is
optional and off by default — see `OAUTH.md` §12. Email sending (SMTP /
Resend) is covered in `GMAIL-SMTP-SETUP.txt`; the default `EMAIL_PROVIDER=console`
just logs mail to the terminal.

Share/result cards (`/api/v1/og/...`) render with **Pillow** and the OFL fonts
bundled in `website/static/fonts/` (Playfair Display + DM Sans); if Pillow is missing
the endpoints return 503 and the rest of the app keeps working.

## Run

```bash
./run.sh
```

`run.sh` picks a Python that has the dependencies installed and starts Uvicorn
with the host/port from `.env`. Open <http://localhost:8000>.

### Reach it from your network

Set `APP_HOST=0.0.0.0` in `.env`, restart, then browse to
`http://<your-lan-ip>:8000` from any device on the same network.

> Note: **microphone** features (Lecture transcription, OTranslator oral exam,
> Mock Oral dictation) require HTTPS or `localhost` for browser microphone
> access and a configured whisper.cpp server for speech-to-text. See
> [STT.md](STT.md). On plain HTTP over the LAN the microphone is blocked by the
> browser; paste or import a transcript instead. They work through the HTTPS
> tunnel.

## Public tunnel

The app is served publicly through the existing Pangolin tunnel at
`https://quizforge.tunnelmy.app`. Keep `APP_BASE_URL` pointed at that URL so OAuth
redirects and reset links stay correct.

## Tools

All 54 tools are live (including Community, Classrooms, Parent Portal, Study
Rooms, and Live Quiz).

**Learn:** **Learn Anything (HOT)** — cheat sheets for any subject, quizzes,
flashcards (SRS), Study Lab, exams, AuTron Exam Gallery, Past Papers, AuTron
Train Memory, Speed Reader, AI Pomodoro, study roadmaps, AuTron Dailys, arcade.

**Read & research:** OLearn, notes, summarization, AuTron Real Sources, AI Tutor,
Visual Tutor, debate, Time Traveler Interview, Tone Rewriter, Essay Feedback,
**Lecture**, **Podcast**, **OTranslator**.

**Visual & structured:** mindmap, graph maker, flowchart, whiteboard, table gen,
presentation gen.

**Utilities:** template hub, AuTron-Calc, AuTron Filing Sorter.

## Tests

```bash
pip install -r requirements-dev.txt
python3 -m pytest -q
```

## Project layout

```
quizforge2/
├── app/                  FastAPI application (account code lives in app/accounts/)
│   ├── accounts/         accounts, authentication, OAuth and account migration helpers
│   ├── api/              remaining HTTP API routers
│   ├── services/         business logic and integrations
│   └── models.py, db.py, config.py, main.py, ...
├── website/              everything served to the browser
│   ├── templates/        index.html — the single-page shell and all views
│   └── static/           css/, js/, icons/, fonts/, vendor/katex/, manifest, sw.js
├── database-updates/     Alembic migrations (alembic.ini, env.py, versions/)
├── tests/                pytest suite
├── improvement-list/     tracked notes, ideas, requested features, completed items
│   ├── ui-bugs-and-screenshots/
│   ├── ideas/
│   ├── requested-features/
│   └── completed/
├── data/                 PRIVATE, gitignored runtime data
│   ├── database/         SQLite database
│   ├── uploads/          user uploads
│   ├── backups/          automatic and pre-upgrade backups
│   └── logs/             server logs (for example Pocket TTS)
├── upgrade.sh            export an older QuizForge installation into a backup package
├── update.sh             pull the latest code from GitHub safely (or import an old installation with --source)
├── run.sh                start QuizForge (and Pocket TTS when available)
├── requirements.txt      runtime Python dependencies
├── requirements-dev.txt  test dependencies
├── .env / .env.example   private configuration / example configuration
├── CHANGELOG.md          release history, newest first
├── LICENSE
└── README.md
```

Additional guides: [OAUTH.md](OAUTH.md), [STT.md](STT.md), [VOICE.md](VOICE.md),
[GMAIL-SMTP-SETUP.txt](GMAIL-SMTP-SETUP.txt), [BETA.md](BETA.md),
[AUDIT.md](AUDIT.md), and [PLAN.md](PLAN.md).

### Updating

- `./update.sh` pulls the latest code from the configured Git remote (GitHub `origin`) with `git pull --ff-only`, after backing up `data/database/quizforge.db`. It never touches `.env`, `data/` (database, accounts, uploads, backups, logs) or untracked files, so accounts and active login sessions survive updates. Any uncommitted edits to tracked code files are saved in a Git stash (`git stash list`) instead of being discarded.
- `./update.sh --source PATH [--yes]` keeps the legacy import mode: backs up this installation, then imports an old folder, `.db`, or JSON/backup package safely with duplicate handling and validation.
- `./upgrade.sh` inspects an old Version 2 / legacy installation and exports a portable backup package (database snapshot, JSON exports, uploads, manifest). It never modifies the original.

### Database migrations

Alembic lives in `database-updates/`. Run from the project root:

```bash
python3 -m alembic -c database-updates/alembic.ini upgrade head
```
