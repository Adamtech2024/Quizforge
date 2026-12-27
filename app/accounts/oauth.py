"""Google and GitHub OAuth 2.0 (authorization code + PKCE + state).

No Authlib dependency: the flow is small enough to implement directly with
httpx, which keeps deployment on bare metal simple.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.config import settings

log = logging.getLogger("quizforge.oauth")

STATE_COOKIE = "qf_oauth"
STATE_MAX_AGE = 600  # 10 minutes


class OAuthError(RuntimeError):
    def __init__(self, message: str, code: str = "oauth_error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True)
class Provider:
    name: str
    client_id: str
    client_secret: str
    authorize_url: str
    token_url: str
    scope: str
    userinfo_url: str
    emails_url: str = ""


def provider_config(name: str) -> Provider | None:
    name = (name or "").lower()
    if name == "google" and settings.oauth_google_enabled:
        if settings.google_client_id and settings.google_client_secret:
            return Provider(
                name="google",
                client_id=settings.google_client_id,
                client_secret=settings.google_client_secret,
                authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
                token_url="https://oauth2.googleapis.com/token",
                scope="openid email profile",
                userinfo_url="https://openidconnect.googleapis.com/v1/userinfo",
            )
    if name == "github" and settings.oauth_github_enabled:
        if settings.github_client_id and settings.github_client_secret:
            return Provider(
                name="github",
                client_id=settings.github_client_id,
                client_secret=settings.github_client_secret,
                authorize_url="https://github.com/login/oauth/authorize",
                token_url="https://github.com/login/oauth/access_token",
                scope="read:user user:email",
                userinfo_url="https://api.github.com/user",
                emails_url="https://api.github.com/user/emails",
            )
    return None


def enabled_providers() -> list[str]:
    return [name for name in ("google", "github") if provider_config(name) is not None]


def redirect_uri(provider: str) -> str:
    return f"{settings.app_base_url}/api/v1/auth/{provider}/callback"


def make_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorize_url(provider: Provider, state: str, challenge: str) -> str:
    params = {
        "client_id": provider.client_id,
        "redirect_uri": redirect_uri(provider.name),
        "response_type": "code",
        "scope": provider.scope,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if provider.name == "google":
        params["access_type"] = "online"
        params["prompt"] = "select_account"
    if provider.name == "github":
        params["allow_signup"] = "true"
    return f"{provider.authorize_url}?{urlencode(params)}"


async def _token_request(
    provider: Provider,
    data: dict,
    *,
    failure_code: str = "token_exchange_failed",
    failure_message: str = "The provider rejected the sign-in attempt.",
) -> dict:
    headers = {"Accept": "application/json"}
    async with httpx.AsyncClient(timeout=25) as client:
        response = await client.post(provider.token_url, data=data, headers=headers)
    if response.status_code >= 300:
        raise OAuthError(failure_message, failure_code)
    payload = response.json()
    if not payload.get("access_token"):
        raise OAuthError("The provider did not return an access token.", "token_missing")
    return payload


async def exchange_code_full(
    provider: Provider,
    code: str,
    verifier: str,
    redirect: str | None = None,
) -> dict:
    """Exchange an authorization code and return the full token payload.

    Includes ``refresh_token`` when the provider granted offline access.
    """
    data = {
        "client_id": provider.client_id,
        "client_secret": provider.client_secret,
        "code": code,
        "redirect_uri": redirect or redirect_uri(provider.name),
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    }
    return await _token_request(provider, data)


async def exchange_code(provider: Provider, code: str, verifier: str) -> str:
    payload = await exchange_code_full(provider, code, verifier)
    return str(payload.get("access_token") or "")


async def refresh_access_token(provider: Provider, refresh_token: str) -> dict:
    """Use a stored offline refresh token to mint a new access token."""
    data = {
        "client_id": provider.client_id,
        "client_secret": provider.client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    return await _token_request(
        provider,
        data,
        failure_code="reauth_required",
        failure_message="Google Classroom access expired. Please reconnect your account.",
    )


# Scopes for the Google Classroom integration (separate from plain login).
CLASSROOM_SCOPES = " ".join(
    [
        "openid",
        "email",
        "profile",
        "https://www.googleapis.com/auth/classroom.courses.readonly",
        "https://www.googleapis.com/auth/classroom.rosters.readonly",
        "https://www.googleapis.com/auth/classroom.coursework.students",
        "https://www.googleapis.com/auth/classroom.coursework.me.readonly",
        "https://www.googleapis.com/auth/classroom.courseworkmaterials.readonly",
        "https://www.googleapis.com/auth/classroom.profile.emails",
    ]
)


def classroom_provider() -> Provider | None:
    """Google OAuth client configured for Classroom scopes, if enabled."""
    if not settings.google_classroom_enabled:
        return None
    if not (settings.google_client_id and settings.google_client_secret):
        return None
    return Provider(
        name="google",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        scope=CLASSROOM_SCOPES,
        userinfo_url="https://openidconnect.googleapis.com/v1/userinfo",
    )


def classroom_redirect_uri() -> str:
    return f"{settings.app_base_url}/api/v1/gclass/callback"


def build_classroom_authorize_url(provider: Provider, state: str, challenge: str) -> str:
    params = {
        "client_id": provider.client_id,
        "redirect_uri": classroom_redirect_uri(),
        "response_type": "code",
        "scope": provider.scope,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    return f"{provider.authorize_url}?{urlencode(params)}"


async def fetch_profile(provider: Provider, token: str) -> dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "QuizForge/2.0",
    }
    async with httpx.AsyncClient(timeout=25) as client:
        response = await client.get(provider.userinfo_url, headers=headers)
        if response.status_code >= 300:
            raise OAuthError("Could not read your provider profile.", "profile_failed")
        raw = response.json()

        if provider.name == "google":
            return {
                "id": str(raw.get("sub") or ""),
                "email": str(raw.get("email") or "").strip().lower(),
                "email_verified": bool(raw.get("email_verified")),
                "name": str(raw.get("name") or "").strip(),
                "avatar": str(raw.get("picture") or "").strip(),
            }

        # GitHub: public email may be missing or unverified. Ask for the
        # primary verified address explicitly.
        email = str(raw.get("email") or "").strip().lower()
        verified = False
        if provider.emails_url:
            emails_response = await client.get(provider.emails_url, headers=headers)
            if emails_response.status_code < 300:
                emails = emails_response.json()
                if isinstance(emails, list):
                    primary = next(
                        (item for item in emails if item.get("primary") and item.get("verified")),
                        None,
                    )
                    verified_match = next(
                        (item for item in emails if item.get("verified")), None
                    )
                    chosen = primary or verified_match
                    if chosen:
                        email = str(chosen.get("email") or "").strip().lower()
                        verified = True

        return {
            "id": str(raw.get("id") or ""),
            "email": email,
            "email_verified": verified,
            "name": str(raw.get("name") or raw.get("login") or "").strip(),
            "avatar": str(raw.get("avatar_url") or "").strip(),
        }


def _unique_username(db: Session, base: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]", "_", (base or "").lower()).strip("_")
    cleaned = re.sub(r"_+", "_", cleaned)[:24] or "learner"
    if len(cleaned) < 2:
        cleaned = "learner"

    candidate = cleaned
    suffix = 1
    while db.scalar(select(models.User.id).where(models.User.username == candidate)):
        suffix += 1
        tail = f"_{suffix}"
        candidate = f"{cleaned[: 30 - len(tail)]}{tail}"
    return candidate


def _new_user(db: Session, provider: str, profile: dict, username: str) -> models.User:
    email = (profile.get("email") or "").strip().lower() or None
    user = models.User(
        username=username,
        email=email,
        display_name=(profile.get("name") or username).strip()[:80] or username,
        avatar_url=(profile.get("avatar") or "").strip()[:500],
        password_hash=None,
        email_verified=bool(profile.get("email_verified")),
        is_admin=bool(email and email in settings.admin_emails),
        plan="free",
    )
    db.add(user)
    db.flush()
    user.storage = models.UserStorage(user_id=user.id, data={})
    db.add(user.storage)
    db.add(
        models.OAuthAccount(
            user_id=user.id,
            provider=provider,
            provider_user_id=str(profile["id"])[:120],
            email=email or "",
        )
    )
    db.commit()
    db.refresh(user)
    return user


def resolve_user(
    db: Session,
    provider: str,
    profile: dict,
    link_user_id: int | None = None,
) -> models.User:
    provider_uid = str(profile.get("id") or "").strip()
    if not provider_uid:
        raise OAuthError("The provider did not return a user id.", "profile_incomplete")

    linked = db.scalar(
        select(models.OAuthAccount).where(
            models.OAuthAccount.provider == provider,
            models.OAuthAccount.provider_user_id == provider_uid,
        )
    )
    if linked is not None:
        if link_user_id is not None and linked.user_id != link_user_id:
            raise OAuthError(
                f"This {provider.title()} account is already linked to another QuizForge account.",
                "already_linked",
            )
        return linked.user

    if link_user_id is not None:
        user = db.get(models.User, link_user_id)
        if user is None or user.is_banned:
            raise OAuthError("Sign in again before linking an account.", "session_expired")
        existing_for_user = db.scalar(
            select(models.OAuthAccount).where(
                models.OAuthAccount.user_id == user.id,
                models.OAuthAccount.provider == provider,
            )
        )
        if existing_for_user is not None:
            raise OAuthError(
                f"You already have a {provider.title()} account linked.",
                "provider_already_linked",
            )
        db.add(
            models.OAuthAccount(
                user_id=user.id,
                provider=provider,
                provider_user_id=provider_uid[:120],
                email=(profile.get("email") or "").lower()[:255],
            )
        )
        if profile.get("email_verified") and profile.get("email"):
            user.email_verified = True
        db.commit()
        db.refresh(user)
        return user

    email = (profile.get("email") or "").strip().lower()
    if email:
        existing = db.scalar(select(models.User).where(models.User.email == email))
        if existing is not None:
            if not existing.email_verified:
                raise OAuthError(
                    "An account with this email already exists. Sign in with your password, "
                    f"then link {provider.title()} in Settings.",
                    "email_unverified",
                )
            db.add(
                models.OAuthAccount(
                    user_id=existing.id,
                    provider=provider,
                    provider_user_id=provider_uid[:120],
                    email=email[:255],
                )
            )
            db.commit()
            db.refresh(existing)
            return existing

    base = email.split("@")[0] if email else profile.get("name") or "learner"
    username = _unique_username(db, base)
    try:
        return _new_user(db, provider, profile, username)
    except IntegrityError:
        db.rollback()
        username = _unique_username(db, f"{username}_{secrets.token_hex(2)}")
        return _new_user(db, provider, profile, username)


def state_payload(provider: str, link_user_id: int | None) -> tuple[str, str, dict]:
    state = secrets.token_urlsafe(24)
    verifier, challenge = make_pkce()
    payload = {
        "provider": provider,
        "state": state,
        "verifier": verifier,
        "link_user_id": link_user_id,
    }
    return state, challenge, payload


def state_matches(payload: dict | None, provider: str, state: str) -> bool:
    if not payload or payload.get("provider") != provider:
        return False
    expected = str(payload.get("state") or "")
    return bool(expected) and hmac.compare_digest(expected, state or "")
