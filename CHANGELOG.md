# Changelog

All notable changes to QuizForge 2 are recorded here, one patch per entry.
Every patch is a single git commit, so it can be reverted on its own.

Format: `## Patch N — title (date)`, then **Added / Changed / Fixed / Revert**.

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
