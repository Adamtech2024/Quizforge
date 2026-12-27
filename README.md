# QuizForge 2

An all-in-one study platform: quizzes, flashcards, exams, AI study tools, and
research/translation utilities. FastAPI + SQLite + a server-rendered shell with
vanilla ES modules — no Node build step, no Docker.

Version: **3.1.0** — see [BETA.md](BETA.md) for the release checklist.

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
| `DATABASE_URL` | `sqlite:///./var/quizforge.db` by default. |
| `OPENROUTER_API_KEY` | Enables the AI tools (free models). Optional — everything degrades gracefully without it. |

**AI is OpenRouter-first**, then Gemini, then Ollama (`AI_PROVIDER_ORDER`). Every
AI tool has a local fallback, so the app is fully usable with no API key at all.

**OAuth** (Google / GitHub) is configured in `OAUTH.md`. Google Classroom is
optional and off by default — see `OAUTH.md` §12. Email sending (SMTP /
Resend) is covered in `GMAIL-SMTP-SETUP.txt`; the default `EMAIL_PROVIDER=console`
just logs mail to the terminal.

Share/result cards (`/api/v1/og/...`) render with **Pillow** and the OFL fonts
bundled in `static/fonts/` (Playfair Display + DM Sans); if Pillow is missing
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
app/            FastAPI application (api/, services/, models, auth, migration)
templates/      index.html — the single-page shell and all views
static/         css/ and js/ (core registry + app.js)
tests/          pytest suite
var/            SQLite database, uploads, backups (gitignored)
PLAN.md         build plan and roadmap
CHANGELOG.md    one entry per patch, each revertible on its own
AUDIT.md        security/data-integrity findings
BETA.md         beta release checklist
```
