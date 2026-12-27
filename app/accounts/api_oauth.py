"""OAuth routes: /auth/{provider}/start and /auth/{provider}/callback."""

from __future__ import annotations

import logging
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.accounts.auth import (
    create_session,
    resolve_session,
    set_session_cookies,
    require_user,
)
from app.config import settings
from app.db import get_db
from app.accounts.oauth import (
    OAuthError,
    STATE_COOKIE,
    STATE_MAX_AGE,
    build_authorize_url,
    enabled_providers,
    exchange_code,
    fetch_profile,
    provider_config,
    resolve_user,
    state_matches,
    state_payload,
)
from app.security import sign_payload, verify_payload

log = logging.getLogger("quizforge.oauth")
router = APIRouter(prefix="/api/v1", tags=["oauth"])


def _error_redirect(message: str) -> RedirectResponse:
    return RedirectResponse(f"/login?oauth_error={quote(message)}", status_code=303)


def _provider_or_error(provider: str):
    config = provider_config(provider)
    if config is None:
        raise OAuthError(f"{provider.title()} sign-in is not configured.", "provider_disabled")
    return config


@router.get("/auth/{provider}/start")
def oauth_start(
    provider: str,
    request: Request,
    link: int = 0,
    db: Session = Depends(get_db),
):
    try:
        config = _provider_or_error(provider)
    except OAuthError as exc:
        return _error_redirect(exc.message)

    link_user_id = None
    if link:
        user, _ = resolve_session(db, request)
        if user is None:
            return _error_redirect("Sign in before linking a sign-in provider.")
        link_user_id = user.id

    state, challenge, payload = state_payload(provider, link_user_id)
    response = RedirectResponse(build_authorize_url(config, state, challenge), status_code=303)
    response.set_cookie(
        STATE_COOKIE,
        sign_payload(payload, settings.session_secret),
        max_age=STATE_MAX_AGE,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/api/v1/auth",
    )
    return response


@router.get("/auth/{provider}/callback")
async def oauth_callback(
    provider: str,
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    db: Session = Depends(get_db),
):
    if error:
        return _error_redirect("Sign-in was cancelled.")

    try:
        config = _provider_or_error(provider)
    except OAuthError as exc:
        return _error_redirect(exc.message)

    raw_state = request.cookies.get(STATE_COOKIE)
    payload = verify_payload(raw_state, settings.session_secret, max_age=STATE_MAX_AGE) if raw_state else None
    if not state_matches(payload, provider, state):
        response = _error_redirect("That sign-in link expired. Please try again.")
        response.delete_cookie(STATE_COOKIE, path="/api/v1/auth")
        return response

    if not code:
        return _error_redirect("The provider did not return an authorization code.")

    try:
        token = await exchange_code(config, code, str(payload.get("verifier") or ""))
        profile = await fetch_profile(config, token)
        user = resolve_user(db, provider, profile, payload.get("link_user_id"))
    except OAuthError as exc:
        response = _error_redirect(exc.message)
        response.delete_cookie(STATE_COOKIE, path="/api/v1/auth")
        return response
    except Exception:
        log.exception("OAuth callback failed for %s", provider)
        response = _error_redirect("Could not complete sign-in. Please try again.")
        response.delete_cookie(STATE_COOKIE, path="/api/v1/auth")
        return response

    token_value, csrf = create_session(db, user, request)
    response = RedirectResponse("/dashboard", status_code=303)
    set_session_cookies(response, token_value, csrf)
    response.delete_cookie(STATE_COOKIE, path="/api/v1/auth")
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/auth/oauth/providers")
def oauth_providers():
    return {"providers": enabled_providers()}


@router.get("/me/oauth")
def list_linked_accounts(
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(models.OAuthAccount)
        .where(models.OAuthAccount.user_id == user.id)
        .order_by(models.OAuthAccount.provider.asc())
    ).all()
    return {
        "hasPassword": bool(user.password_hash),
        "accounts": [
            {
                "provider": row.provider,
                "email": row.email,
                "linkedAt": int(row.created_at.timestamp() * 1000) if row.created_at else 0,
            }
            for row in rows
        ],
        "available": enabled_providers(),
    }


@router.delete("/me/oauth/{provider}")
def unlink_account(
    provider: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    provider = provider.lower()
    row = db.scalar(
        select(models.OAuthAccount).where(
            models.OAuthAccount.user_id == user.id,
            models.OAuthAccount.provider == provider,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="That provider is not linked")

    remaining = len(
        db.scalars(
            select(models.OAuthAccount).where(models.OAuthAccount.user_id == user.id)
        ).all()
    )
    if not user.password_hash and remaining <= 1:
        raise HTTPException(
            status_code=400,
            detail="Set a password before unlinking your only sign-in method",
        )

    db.delete(row)
    db.commit()
    return {"status": "ok", "provider": provider}
