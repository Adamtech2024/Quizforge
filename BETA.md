# QuizForge 2 — Beta release checklist

Target release: **2.0.0-beta.1**
Scope: all **learning, research, visual, utility, social, and teaching** tools
are live — **41 of 41**, including Study Rooms, Live Quiz, Community,
Classrooms, Parent Portal, AuTron Academy Architect, Public Courses, Survey &
Questions, and AuTron Mailings. Nothing in the catalogue is `soon`.

---

## 1. Before you publish

- [ ] `.env` exists and is `chmod 600` (it is gitignored).
- [ ] `SESSION_SECRET` is set to a real random value (`openssl rand -hex 32`),
      **not** `change-me`.
- [ ] `APP_ENV=production` for the public tunnel (this enables `COOKIE_SECURE`
      and the strict Content-Security-Policy).
      - Leave `APP_ENV=development` if you want plain-HTTP LAN logins to work.
- [ ] `APP_BASE_URL` matches the public URL (`https://quizforge.tunnelmy.app`).
- [ ] `DATABASE_URL` points at the real database; take a backup first:
      `cp data/database/quizforge.db data/backups/quizforge-$(date +%F).db`
- [ ] At least one AI provider is configured **or** you accept the local
      fallbacks (`OPENROUTER_API_KEY` is the recommended one).
- [ ] OAuth redirect URIs in the Google/GitHub consoles match
      `APP_BASE_URL` (`OAUTH.md`).

## 2. Verify

- [ ] `python3 -m pytest -q` → all tests pass.
- [ ] `python3 -c "from app.config import settings; print(settings.app_env)"`
      prints the expected environment.
- [ ] `./run.sh` starts cleanly with no traceback.
- [ ] `curl -s localhost:8000/health` → `{"status":"ok", ...}` with the right
      `version`.
- [ ] Load `/` and confirm the tool count and live tools in the launcher.

## 3. Smoke test (5 minutes)

- [ ] Sign up, sign in, sign out, and reset a password.
- [ ] Sign in with Google and with GitHub (if enabled).
- [ ] Create a quiz, play it, and open its share link.
- [ ] Flashcards: review a deck. Study Lab: complete one action.
- [ ] One AI tool with a key (e.g. Note Summarization) returns a result.
- [ ] One AI tool **without** a key falls back and still responds.
- [ ] **OTranslator**: translate a sentence; run the oral exam (HTTPS only).
- [ ] **Podcast**: generate a 3-minute episode; press Play; export the script.
- [ ] **Lecture**: paste a transcript; confirm notes, highlights, terms, and
      questions render; save and reopen.
- [ ] AuTron Real Sources returns linked sources; AuTron Filing Sorter proposes
      folders and applies them.
- [ ] **Study Rooms**: create a room, join it from a second account, send chat,
      save notes, add and complete a goal, run the timer, close and reopen.
- [ ] **Live Quiz**: host a short quiz, join as a guest with a name, answer
      each question type, reveal, finish, and check the final leaderboard.

## 4. Publish

- [ ] Back up the database (again, right before deploy).
- [ ] Start/restart the service (`systemd` unit or `./run.sh`).
- [ ] Confirm the tunnel is up: `https://quizforge.tunnelmy.app/health`.
- [ ] Announce `2.0.0-beta.1`.

## 5. Rollback

```bash
# Restore the previous code
git reset --hard patch-10        # or: git revert patch-11

# Restore the database if needed
cp data/backups/quizforge-<date>.db data/database/quizforge.db

# Restart the service
./run.sh
```

---

## Known limitations (beta)

- **Microphone tools need HTTPS or localhost + whisper.cpp.** Lecture
  transcription, the OTranslator oral exam, and Mock Oral dictation record audio
  in the browser and transcribe it through a server-side whisper.cpp binary.
  Set `WHISPER_CPP_BIN` and `WHISPER_CPP_MODEL` (see [STT.md](STT.md)); without
  them STT is unavailable. Browser microphone access is blocked on plain HTTP,
  so use the HTTPS tunnel.
- **Offline translation quality varies.** The keyless OTranslator fallback is
  fine for gist, not for legal or medical text; the AI path is much better.
- **Podcast playback and all read-aloud audio use Pocket TTS only.** Start it
  with `./run.sh`; if Pocket TTS is unavailable, read-aloud is disabled. There
  is no downloadable audio file yet — export the script or listen in-app.
- **Ollama** is wired but untested on this machine; OpenRouter and Gemini are the
  supported AI providers today.
- **SQLite** is the only supported database. Postgres comes later.
- **Realtime tools use HTTP polling**, not WebSockets: Study Rooms refreshes
  every 3 s and Live Quiz every 2 s. Updates can lag a couple of seconds on a
  slow connection, and polling stops when you leave the view.
- **Live Quiz skips `ordering` and `matching` questions** because they cannot
  be answered with a single tap; every other question type is supported.

## Reporting

Please report issues with: the tool name, what you did, what you expected, what
happened, and any error text. Include the `/health` version.
