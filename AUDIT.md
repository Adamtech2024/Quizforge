# QuizForge 2 — Audit & Add-on Roadmap

## TL;DR

- `quizforge-original/` is a **production snapshot**: `server.py` (3,453 lines) contains the
  real frontend as an embedded 147 KB `HTML_PAGE` string. The standalone `quizforge.html`
  and `quizforge-v2.html` are **stale leftovers** — they are not served, and they call
  endpoints that do not exist (`/api/login`, `/api/register`, `/api/me`, `/api/logout`,
  `/api/quizzes/public`). Do not use them as the source of truth.
- The app has good bones (FastAPI + vanilla JS, dark/gold UI, AI generation, play modes,
  admin panel), but it is currently **not safe to expose publicly** and has several
  data-loss bugs in the play engine.
- There is also a cleaner refactor at `/home/quizforge` (split `templates/` + `static/`,
  PBKDF2, HMAC sessions, flashcards/exam/match). That is a better base for QuizForge 2,
  but it still has some of the same authorization/XSS issues.

---

## 1. Critical security fixes (P0 — before any public deployment)

| # | Issue | Where | Fix |
|---|-------|-------|-----|
| 1 | **Live-looking Gemini API key hardcoded** | `server.py:55` | Revoke/rotate the key now. Load only from env; fail fast if missing. |
| 2 | **Live-looking Resend API key hardcoded** | `server.py:579` | Revoke/rotate. Same env-only treatment. |
| 3 | **`/api/sync` has no authentication** — anyone can overwrite any user's quizzes/attempts by posting `{"user":{"username":"victim"}}` | `server.py:475` | Require a signed session (cookie or Bearer token) and derive the username from the session, not the body. |
| 4 | **Admin endpoints trust a body field** — `{"admin":"adamtech2024"}` grants full delete/user-admin power to anyone | `server.py:899, 919, 933, 966` | Require a server-verified admin session. Never accept the admin identity from the client. |
| 5 | **IDOR on profile update** — no password/session check; anyone can change any user's email/display name | `server.py:673` | `require_auth` + only allow self (or admin) updates. |
| 6 | **User bootstrap leaks private data** — `/api/users/{username}` returns email + all quizzes (including private drafts) to anyone | `server.py:451` | Split into public profile vs. `/api/me`; only self/admin sees email + private quizzes. |
| 7 | **Fast password hashing** — single SHA-256(password+salt) is brute-forceable | `server.py:93` | PBKDF2-HMAC-SHA256 ≥ 600k iterations or Argon2id; migrate on login. |
| 8 | **Weak password policy** — minimum 4 chars | `server.py:509` | Minimum 8–12 chars, breached-password check, rate-limit sign-in and reset. |
| 9 | **SSRF in URL import** — server fetches any URL the client supplies | `server.py:748` | Allow only http/https, resolve DNS and block loopback/private/link-local/metadata IPs, cap redirects/size/time. |
| 10 | **Upload path traversal** — `os.path.join(tmp, file.filename)` with unsanitized name | `server.py:735` | Use a generated filename + validated extension; enforce size/type limits. |
| 11 | **Stored XSS** — many `innerHTML` sinks interpolate user content: activity text, quiz titles, admin display names/emails, toast messages, IDs inside inline `onclick` | embedded JS at `server.py:3173, 3185, 3191, 2922, 3250` | Escape everything (`esc` must also escape `'`), prefer `textContent`, use `data-*` + event delegation instead of inline `onclick` with user strings. |
| 12 | **Reset-token leakage** — token is printed to logs and returned in the API response when email fails | `server.py:645–648` | Never log/return tokens; return a generic message. Gate dev fallback behind an explicit `DEBUG` flag. |
| 13 | **Reset link trusts client `baseUrl`** | `server.py:641` | Build links from a configured `PUBLIC_ORIGIN` only. |
| 14 | **Wildcard CORS** | `server.py:417` | Restrict to known origins; don't combine `*` with credentials. |
| 15 | **Real user data in the repo** — `data/` has emails, password hashes, and test/junk accounts (`123`, `999`, `death_row`, `burnt_crow`) | `data/` | Remove from VCS and purge history; rotate anything exposed; seed only synthetic demo data. |
| 16 | **Hardcoded super-admin** — `adamtech2024` is auto-added to admins | `server.py:885–895`, embedded JS | Make admin bootstrap env-driven; remove the username from frontend logic. |

---

## 2. High-priority correctness / data-integrity fixes (P1)

| # | Bug | Where | Fix |
|---|-----|-------|-----|
| 17 | **Practice/adaptive review shows the wrong questions** — `playState.wrong` stores indices into the *shuffled* array, but `nextQ()` maps them against `currentQuiz.questions` | `server.py:2784` | Store question IDs, or map against `playState.questions` before replacing it. |
| 18 | **Score can exceed 100%** — `endPlay()` divides by the *retry round* length while `score` accumulates across rounds | `server.py:2799` | Track `originalTotal`, `firstPassScore`, and retry score separately; report the real attempt. |
| 19 | **Fill-in-the-blank accepts distractors** — `options.some(...)` marks any matching option correct | `server.py:2711` | Compare only against accepted answers; normalize case/whitespace/accents; show canonical answer. |
| 20 | **Adaptive mode is cosmetic** — level changes the label but never selects harder/easier questions | `server.py:2652` | Pick next question by difficulty/ability estimate; persist per-question difficulty. |
| 21 | **Admin impersonation corrupts data** — target user's data is written into the admin's `localStorage`; any later `DB.set()` syncs it into the admin's cloud account | `server.py:3070` | Keep impersonation data in memory only; use read-only endpoints; never call `DB.sync()` while impersonating. |
| 22 | **Admin delete removes the wrong local copy** — `adminRemoveQuizFromUI()` filters the *admin's* `qf3_quizzes`, not the target author's | `server.py:3023` | Re-fetch the target/explore data after a successful server delete. |
| 23 | **Duplicate function definitions** — `quizCardHTML` (`2249`/`3250`), `loadDashboard` (`2268`/`3271`), `openDetail` (`2576`/`3366`). Later definitions silently override earlier ones | embedded JS | Delete the dead copies; keep one implementation each. |
| 24 | **Stale HTML files** — two unsynced frontends on disk, wired to non-existent APIs | `quizforge.html`, `quizforge-v2.html` | Delete them or regenerate from the single source of truth. |
| 25 | **Non-atomic JSON writes** — crash mid-write can zero a user's storage | `server.py:89` | Write temp + `os.replace()`; add per-user locks or move to SQLite. |
| 26 | **Lost updates on sync** — full-array overwrite with no version/etag; two tabs/devices clobber each other | `server.py:475` | Patch-based sync with `updatedAt`/version checks, or a real DB. |
| 27 | **Public explore ships every question and answer** | `server.py:436` | Return quiz summaries for explore; fetch full questions only when starting a quiz. Add pagination. |
| 28 | **Like/play counters are client-trusted** — anyone can inflate them; likes are not per-user and can be spammed | `server.py:2606`, `2618` | Server-side counters, per-user like table, dedupe, unlike support. |
| 29 | **Play count increments on retries/restarts** | `server.py:2618` | Count unique starts; don't count review rounds. |
| 30 | **Operator-precedence bug in adaptive label** — `'🎯 ' + labels[l] || fallback` is always truthy | `server.py:2673`, `2780` | Wrap the fallback in parentheses. |
| 31 | **Merge drops id-less quizzes** | embedded JS `mergeQuizLists` | Generate stable IDs server-side. |
| 32 | **Timer keeps running after navigating away** | `server.py:2835` | Clear the interval in `nav()` / `exitPlay()`. |
| 33 | **`saveProfile()` can change username without re-auth** | `server.py:2843` | Username changes need password confirmation + uniqueness check; update all owned quizzes/authorship atomically. |
| 34 | **No email uniqueness / verification** | `server.py:501` | Normalize + unique index; verification flow. |
| 35 | **Reset tokens stored in plaintext** | `data/reset_tokens.json` | Store hashes, bind to user, expire, single-use. |

---

## 3. UX / quality fixes (P2)

- `index.html` is just an iframe to `https://quizforge.tunnelmy.app` — remove it and serve the app directly.
- Add unsaved-changes guard + autosave in Create; currently navigating away silently loses the draft.
- Explore: add search, sort (newest/popular/rating), pagination/infinite scroll, dynamic categories, and empty states.
- Detail page: show all questions (collapsible) and mode buttons; currently only a 3-question preview.
- Accessibility: modals need focus traps + Escape, buttons need `aria-label`s, check contrast, support keyboard-only play.
- Add loading/disabled states to every async action; add retry + friendly errors.
- Mobile: verify nav, dashboard 2-column grid, and play screen on small viewports.
- Add `requirements.txt`, `.env.example`, README, and a one-command dev setup to `quizforge-original/`.
- Add tests: pytest for auth/sync/admin/import; Playwright for sign-in → create → play → share.
- Add structured logging, `/health`, request IDs, and error monitoring.
- Add security headers (CSP, `X-Content-Type-Options`, `Referrer-Policy`, HSTS).
- Add rate limiting on auth, AI, import, and upload.
- Add AI timeouts/retries/quotas + cache identical prompts; treat source text as untrusted data (prompt-injection defense).
- Add image/avatar validation (size, MIME sniffing, re-encode).

---

## 4. Add-on feature roadmap (same UI, a lot more capability)

### Phase A — Foundation (make the current app solid)
1. Split the monolith into `templates/index.html`, `static/css/app.css`, `static/js/app.js` (or Vite + modules).
2. SQLite + SQLAlchemy + Alembic (users, quizzes, questions, attempts, likes, comments, sessions).
3. Cookie-based sessions + CSRF, Argon2id, email verification, password reset, 2FA.
4. Per-user authorization on every endpoint; audit log.
5. PWA shell (manifest + service worker) with offline queue for attempts.

### Phase B — Learning suite (the differentiators)
6. **Spaced repetition** flashcards (FSRS/SM-2) with a "due today" queue.
7. **Exam paper mode**: printable paper + mark scheme (already prototyped in `/home/quizforge`).
8. **Match speed game**.
9. **Adaptive engine**: per-question difficulty/ability, real adaptive selection.
10. **Mistake journal** + "review missed" + confidence self-rating.
11. **Study planner/calendar** + reminders (email/push).
12. **Learning paths/courses**: ordered units, prerequisites, progress.
13. **Mastery heatmap** per topic/question.
14. **TTS + speech answers** (Web Speech API), language selection.
15. **Notes/bookmarks** per question.

### Phase C — Creation power tools
16. Rich editor: Markdown, KaTeX/LaTeX, code blocks, images, audio.
17. New question types: ordering, matching, hotspot/image, numeric, cloze, short answer, drag-and-drop.
18. **Question bank/library** reusable across quizzes.
19. Bulk import/export: CSV, JSON, Anki, Quizlet, Kahoot, Google Forms.
20. AI co-pilot: generate, rewrite, explain, simplify, translate, generate distractors, per-option explanations.
21. AI image/diagram generation for questions.
22. Sources: YouTube transcript, audio transcription, OCR/handwriting, webpage readability extraction, Wikipedia.
23. Templates: exam, trivia, language, certification, interview prep.
24. Collaborative editing, comments, version history.
25. Autosave, drafts, duplicate, trash/restore.
26. Quiz settings: time limit, pass mark, attempts, shuffle, feedback timing, anti-cheat.
27. Question pools + randomization.
28. Search, tags, duplicate detection.
29. Print/PDF worksheets + answer keys.
30. Embed widget, QR share, Open Graph cards.

### Phase D — Social & classrooms
31. Public profiles, follow, activity feed.
32. Comments, ratings, reports/moderation.
33. Trending, popular, recommended.
34. Collections/folders.
35. Leaderboards (global/friends/class).
36. **Live multiplayer** (Kahoot-style) over WebSockets.
37. Classrooms/groups + assignments.
38. Teacher dashboard: student progress, per-question analytics, discrimination index.
39. Certificates/result cards.
40. In-app + email + push notifications.

### Phase E — Gamification & scale
41. XP, levels, streaks, badges, achievements, daily challenges.
42. Coins/avatars/shop (cosmetic only).
43. Referrals/study groups.
44. Public API + API keys + webhooks.
45. Discord/Slack bot.
46. i18n + RTL.
47. WCAG AA accessibility.
48. Admin analytics, feature flags, audit log.
49. Backups/restore, monitoring, CI/CD.

---

## 5. Recommended architecture for QuizForge 2

- **Base**: start from `/home/quizforge` (already split, PBKDF2, sessions, study suite) rather than
  the monolith — then port the production UI details and add features. If the exact production
  UI must be preserved, extract `HTML_PAGE` into `templates/` first and delete the stale copies.
- **Backend**: FastAPI + SQLite/SQLAlchemy now (easy to move to Postgres). Background tasks for
  AI/import/email. Redis optional for rate limits and multiplayer.
- **Frontend**: keep the same dark/gold design. For "a LOT" of features, move to Vite + vanilla
  TS modules (or Preact) while reusing the existing CSS tokens/components — avoid a full React
  rewrite unless you want to redo the UI.
- **Auth**: HttpOnly, Secure, SameSite=Lax session cookie + CSRF token; Argon2id; per-route
  authorization; no client-supplied identity.
- **Data**: never ship `data/`; seed demo content; migrations for legacy JSON.

---

## 6. Suggested first milestone

1. Rotate leaked keys + move to `.env`.
2. Add sessions/auth and lock down sync, profile, admin.
3. Split the monolith and delete stale HTML.
4. Fix the play-engine scoring/wrong-question bugs.
5. Add SQLite + tests.
6. Then start Phase B/C features.
