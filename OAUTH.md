# Adding Google + GitHub OAuth to QuizForge 2

Goal: keep email/password login, and add two buttons — **Continue with Google**
and **Continue with GitHub** — that create or link an account in one click.

This is the exact setup path for the bare-metal deployment behind the existing
Pangolin tunnel. No Docker, no external auth service.

---

## 0. What you need first

| Thing | Why |
|---|---|
| A public HTTPS URL | OAuth providers reject `http://` except `localhost` |
| The tunnel hostname | e.g. `https://quizforge.tunnelmy.app` — use this everywhere |
| A Google account | To create the Google Cloud project |
| A GitHub account | To create the OAuth App |
| `SESSION_SECRET` | 32+ random bytes, used to sign the OAuth state cookie |

Your redirect URIs will be:

```
Production  https://<your-sub>.tunnelmy.app/auth/google/callback
Production  https://<your-sub>.tunnelmy.app/auth/github/callback
Local dev   http://127.0.0.1:8000/auth/google/callback
Local dev   http://127.0.0.1:8000/auth/github/callback
```

Register **both** production and localhost in each provider so development does
not break production. Never use a wildcard.

---

## 1. Google (Google Cloud Console)

1. Go to <https://console.cloud.google.com/> and create a project named
   `QuizForge` (or reuse one).
2. **APIs & Services → OAuth consent screen**
   - User type: **External**.
   - App name: `QuizForge`, support email: yours.
   - App domain: your tunnel URL. Add privacy policy + terms URLs (required
     later for publishing; harmless to add now).
   - Authorized domains: `tunnelmy.app` (and `localhost` is implicit for dev).
   - Scopes: add `openid`, `email`, `profile`. These are **non-sensitive**, so
     no Google verification review is needed for login.
   - While in **Testing** mode, add your own Google account under **Test users**
     (max 100). Publish the app when you are ready for any Google user.
3. **APIs & Services → Credentials → Create credentials → OAuth client ID**
   - Application type: **Web application**.
   - Name: `QuizForge Web`.
   - **Authorized JavaScript origins:**
     ```
     https://<your-sub>.tunnelmy.app
     http://127.0.0.1:8000
     ```
   - **Authorized redirect URIs:**
     ```
     https://<your-sub>.tunnelmy.app/auth/google/callback
     http://127.0.0.1:8000/auth/google/callback
     ```
4. Copy the **Client ID** and **Client secret** into `.env` (see §4).

> Redirect URI matching is exact: scheme, host, port, path. A trailing slash or
> `http` vs `https` mismatch causes `redirect_uri_mismatch`.

---

## 2. GitHub (Developer settings)

1. Go to <https://github.com/settings/developers> → **OAuth Apps** →
   **New OAuth App**.
2. Fill in:
   - Application name: `QuizForge`
   - Homepage URL: `https://<your-sub>.tunnelmy.app`
   - Authorization callback URL:
     ```
     https://<your-sub>.tunnelmy.app/auth/github/callback
     ```
3. Click **Register application**, then **Generate a new client secret**.
4. Copy **Client ID** and **Client secret** into `.env`.

GitHub allows only **one** callback URL per OAuth App. For local development,
create a second OAuth App named `QuizForge Dev` with
`http://127.0.0.1:8000/auth/github/callback`, and use its credentials in your
local `.env`.

Scopes requested: `read:user user:email`. The second scope is required because
many GitHub users hide their email; we read `/user/emails` and use the
**verified primary** address.

---

## 3. Environment variables

Add to `.env` (never commit this file):

```ini
# Public base URL, no trailing slash
APP_BASE_URL=https://<your-sub>.tunnelmy.app

# Signs the short-lived OAuth state cookie and app sessions
SESSION_SECRET=<openssl rand -hex 32>

# Google
GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=xxxx

# GitHub
GITHUB_CLIENT_ID=xxxx
GITHUB_CLIENT_SECRET=xxxx

# Optional: disable a provider without removing credentials
OAUTH_GOOGLE_ENABLED=true
OAUTH_GITHUB_ENABLED=true
```

`config.py` should fail fast at startup if a provider is enabled but its
credentials are missing. Never fall back to a hardcoded key.

---

## 4. Database shape

Add one table; keep `users.email` unique and `users.password_hash` nullable so
OAuth-only accounts are valid.

```sql
CREATE TABLE oauth_accounts (
    id               INTEGER PRIMARY KEY,
    user_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider         TEXT NOT NULL CHECK (provider IN ('google','github')),
    provider_user_id TEXT NOT NULL,
    email            TEXT,
    created_at       TEXT NOT NULL,
    UNIQUE (provider, provider_user_id)
);

CREATE INDEX idx_oauth_user ON oauth_accounts(user_id);
```

`users` gains:

```sql
ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0;
-- password_hash must allow NULL for OAuth-only users
```

Why a separate table: one user can link both Google and GitHub, and provider
IDs are stable even if the user changes their email.

---

## 5. Flow (authorization code + PKCE + state)

```
[Continue with Google]
        │
        ▼
GET /auth/google/login
  - generate state + PKCE verifier
  - store both in a signed, HttpOnly, 10-minute cookie
  - redirect to Google's authorize URL
        │
        ▼
Google consent screen
        │
        ▼
GET /auth/google/callback?code=...&state=...
  - compare state to cookie (reject mismatch)
  - exchange code + PKCE verifier for tokens (server-to-server)
  - read verified email + stable subject ID
  - find/link/create user
  - create QuizForge session, rotate session ID
  - clear the OAuth cookie
  - redirect to /dashboard
```

The browser never sees the client secret, the authorization code is used once,
and no provider token is stored in `localStorage`.

---

## 6. Implementation (Authlib, ~120 lines)

Install:

```bash
pip install authlib httpx
```

`app/oauth.py`:

```python
from authlib.integrations.starlette_client import OAuth
from app.config import settings

oauth = OAuth()

if settings.oauth_google_enabled:
    oauth.register(
        name="google",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )

if settings.oauth_github_enabled:
    oauth.register(
        name="github",
        client_id=settings.github_client_id,
        client_secret=settings.github_client_secret,
        access_token_url="https://github.com/login/oauth/access_token",
        authorize_url="https://github.com/login/oauth/authorize",
        api_base_url="https://api.github.com/",
        client_kwargs={"scope": "read:user user:email"},
    )
```

Authlib stores `state` and the PKCE verifier in `request.session`, so add a
**short-lived, separate** session cookie (do not reuse the app session cookie):

```python
from starlette.middleware.sessions import SessionMiddleware

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    session_cookie="qf_oauth",
    max_age=600,              # 10 minutes
    same_site="lax",
    https_only=True,
)
```

`app/api/auth.py`:

```python
from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from app.oauth import oauth
from app.db import get_db
from app import models
from app.auth import create_session

router = APIRouter()

PROVIDERS = {"google", "github"}


@router.get("/auth/{provider}/login")
async def oauth_login(provider: str, request: Request):
    if provider not in PROVIDERS:
        raise HTTPException(404)
    client = oauth.create_client(provider)
    redirect_uri = f"{settings.app_base_url}/auth/{provider}/callback"
    return await client.authorize_redirect(request, redirect_uri)


@router.get("/auth/{provider}/callback")
async def oauth_callback(provider: str, request: Request, db: Session = Depends(get_db)):
    if provider not in PROVIDERS:
        raise HTTPException(404)

    client = oauth.create_client(provider)
    token = await client.authorize_access_token(request)

    if provider == "google":
        info = token["userinfo"]           # OIDC, signature verified by Authlib
        provider_uid = info["sub"]
        email = (info.get("email") or "").lower()
        email_verified = bool(info.get("email_verified"))
        name = info.get("name") or email.split("@")[0]
    else:
        profile = (await client.get("user", token=token)).json()
        provider_uid = str(profile["id"])
        emails = (await client.get("user/emails", token=token)).json()
        primary = next((e for e in emails if e.get("primary")), None)
        if not primary:
            raise HTTPException(400, "No GitHub email available")
        email = primary["email"].lower()
        email_verified = bool(primary.get("verified"))
        name = profile.get("name") or profile.get("login") or email.split("@")[0]

    if not email_verified:
        raise HTTPException(400, "Your provider has not verified this email")

    user = resolve_user(db, provider, provider_uid, email, name)

    create_session(db, request, user)      # sets HttpOnly cookie, rotates ID
    return RedirectResponse("/dashboard", status_code=303)
```

`resolve_user` — the security-critical part:

```python
def resolve_user(db, provider, provider_uid, email, name):
    # 1. Already linked? Log in.
    link = db.query(models.OAuthAccount).filter_by(
        provider=provider, provider_user_id=provider_uid
    ).one_or_none()
    if link:
        return link.user

    # 2. Existing account with this email?
    user = db.query(models.User).filter_by(email=email).one_or_none()
    if user:
        # Auto-link ONLY if the local account already proved this email.
        # Legacy/imported accounts have email_verified = 0, so they must
        # sign in with their password once to link. This blocks takeover.
        if not user.email_verified:
            raise HTTPException(
                409,
                "An account with this email exists. Sign in with your password "
                "once, then link Google/GitHub in Settings.",
            )
    else:
        # 3. Brand-new account.
        user = models.User(
            email=email,
            email_verified=1,
            display_name=name[:80],
            password_hash=None,
            plan="free",
        )
        db.add(user)
        db.flush()

    db.add(models.OAuthAccount(
        user_id=user.id,
        provider=provider,
        provider_user_id=provider_uid,
        email=email,
    ))
    db.commit()
    return user
```

Notes:

- **Never** auto-link a provider identity to a password account whose email is
  unverified. That is the classic account-takeover path.
- Provider subject IDs (`sub` / `id`) are the identity key, not email. Users can
  change email; they cannot change their subject ID.
- Use `303` redirects after the callback so refresh does not replay the code.
- If you prefer no Authlib, the same flow is ~80 lines with `httpx`: build the
  authorize URL, sign `state` + PKCE verifier into a cookie, then POST to the
  token endpoint. Authlib just saves time and handles provider quirks.

---

## 7. Settings page: linking and unlinking

- **Link:** when signed in, `GET /auth/{provider}/link` runs the same flow but
  stores `link_user_id` in the OAuth cookie. On callback, attach the provider to
  that user instead of logging in.
- **Unlink:** `DELETE /api/me/oauth/{provider}`.
  Refuse if it is the user's only login method (`password_hash IS NULL` and no
  other linked provider) — otherwise they would lock themselves out.
- Show linked state on the settings page: `Google · linked`, `GitHub · not
  linked`.

---

## 8. Security checklist

- [ ] `state` is random, single-use, and compared before the code exchange.
- [ ] PKCE (`S256`) is used for both providers.
- [ ] The OAuth cookie is `HttpOnly`, `Secure`, `SameSite=Lax`, `Max-Age=600`.
- [ ] Client secrets stay server-side; never in JS, HTML, logs, or git.
- [ ] Redirect URI is built from `APP_BASE_URL`, not from the `Host` header.
- [ ] Provider email must be verified before it is trusted.
- [ ] No auto-link to unverified local accounts.
- [ ] Rotate the session ID after login (prevents session fixation).
- [ ] Rate-limit `/auth/*` (e.g. 10 requests/min/IP).
- [ ] Log provider, provider UID, and outcome — never log tokens or codes.
- [ ] On password change or "sign out everywhere", revoke all sessions.
- [ ] Add `Referrer-Policy: no-referrer` on callback responses.
- [ ] Handle the user pressing "Cancel" on the consent screen (provider returns
      `?error=access_denied`) with a friendly message, not a 500.

---

## 9. Edge cases to handle

| Case | Behaviour |
|---|---|
| GitHub email private | Fetch `/user/emails`, require verified primary |
| Email already exists locally, unverified | 409 → sign in with password once, then link |
| Email already exists locally, verified | Auto-link and log in |
| Same provider UID already linked | Log in to that user |
| User cancels consent | Redirect to `/login?error=cancelled` |
| State mismatch / expired | Redirect to `/login?error=expired`, clear cookie |
| Provider outage | Show "Google is unavailable, use email/password" |
| Admin bans user | OAuth login must check `is_banned` before creating a session |
| Legacy imported user | Keep password login working; OAuth links after first password sign-in |

---

## 10. Testing

1. **Local:** sign in with Google and GitHub against `127.0.0.1:8000`; confirm a
   user row, an `oauth_accounts` row, and a session cookie.
2. **Linking:** register with email/password, verify, then link GitHub; sign out
   and sign in with GitHub → same account.
3. **Takeover test:** create an unverified local account with `a@x.com`, then
   try Google login with `a@x.com` → must be refused until password sign-in.
4. **Cancel/deny:** press Cancel on both consent screens → friendly error.
5. **Replay:** reuse a callback URL → must fail (code is single-use).
6. **Ban:** ban the user, then retry OAuth → must not create a session.
7. **Unlink:** remove the only login method → must be blocked.
8. **Production:** repeat 1–3 on the `.tunnelmy.app` hostname.

---

## 11. Time estimate

| Task | Time |
|---|---|
| Google + GitHub app registration | 20 min |
| `oauth.py`, routes, `oauth_accounts` table + migration | 2–3 h |
| Account linking + settings UI | 2 h |
| Tests (local + prod, edge cases) | 1–2 h |
| **Total** | **~1 day** |

That fits inside Sprint 0 and does not block the rest of the build.
