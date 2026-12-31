"""Authentication endpoints (email/password; OAuth lands in patch 2)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import models
from app.accounts.auth import (
    clear_session_cookies,
    create_session,
    create_user,
    authenticate,
    issue_password_reset,
    require_user,
    reset_password,
    revoke_all_sessions,
    revoke_current_session,
    set_session_cookies,
)
from app.config import settings
from app.db import get_db
from app.schemas import (
    ChangePasswordIn,
    DeleteAccountIn,
    ForgotIn,
    ResetIn,
    SigninIn,
    SignupIn,
    UpdateProfileIn,
)
from app.security import (
    hash_password,
    needs_rehash,
    normalize_email,
    validate_password,
    validate_username,
    verify_password,
)
from app.services.email import send_password_reset
from app.services.rate_limit import check_rate

log = logging.getLogger("quizforge.auth")
router = APIRouter(prefix="/api/v1", tags=["auth"])


def _brief(user: models.User) -> dict:
    return {
        "username": user.username,
        "displayName": user.display_name or user.username,
        "isAdmin": bool(user.is_admin),
    }


@router.post("/auth/signup")
def signup(data: SignupIn, request: Request, response: Response, db: Session = Depends(get_db)):
    check_rate(request, "auth_signup", limit=5, window=3600, identifier=data.username)
    user = create_user(
        db,
        username=data.username,
        password=data.password,
        display_name=data.displayName or data.username,
        email=data.email,
    )
    token, csrf = create_session(db, user, request)
    set_session_cookies(response, token, csrf)
    return {"status": "ok", "token": token, "user": _brief(user)}


@router.post("/auth/signin")
def signin(data: SigninIn, request: Request, response: Response, db: Session = Depends(get_db)):
    check_rate(request, "auth_signin", limit=10, window=300, identifier=data.username)
    user = authenticate(db, data.username, data.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    token, csrf = create_session(db, user, request)
    set_session_cookies(response, token, csrf)
    return {"status": "ok", "token": token, "user": _brief(user)}


@router.post("/auth/signout")
def signout(request: Request, response: Response, db: Session = Depends(get_db)):
    revoke_current_session(db, request)
    clear_session_cookies(response)
    return {"status": "ok"}


@router.get("/me")
def me(user: models.User = Depends(require_user)):
    return {
        "user": {
            "username": user.username,
            "displayName": user.display_name or user.username,
            "email": user.email or "",
            "avatarUrl": user.avatar_url or "",
            "bio": user.bio or "",
            "isAdmin": bool(user.is_admin),
            "emailVerified": bool(user.email_verified),
            "plan": user.plan,
        }
    }


@router.get("/csrf")
def csrf_token(request: Request, db: Session = Depends(get_db)):
    from app.accounts.auth import resolve_session

    _, session = resolve_session(db, request)
    if session is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    return {"csrfToken": session.csrf_token}


@router.post("/auth/forgot-password")
async def forgot_password(data: ForgotIn, request: Request, db: Session = Depends(get_db)):
    value = (data.email or data.username or "").strip().lower()
    check_rate(request, "auth_forgot", limit=5, window=3600, identifier=value)
    user = None
    if value:
        user = db.scalar(
            select(models.User).where(or_(models.User.email == value, models.User.username == value))
        )

    if user is not None and user.email:
        raw = issue_password_reset(db, user)
        link = f"{settings.app_base_url}/?reset_token={raw}"
        await send_password_reset(user.email, link)
        # Never echo the reset link/token in the HTTP response. Console email
        # mode already logs it server-side for development.
        log.info("Password reset link issued for user id=%s via %s", user.id, settings.email_provider)

    # Always the same response, so the endpoint cannot be used to enumerate accounts.
    return {"status": "ok", "message": "If the account exists, a reset link has been sent."}


@router.post("/auth/reset-password")
def reset(data: ResetIn, request: Request, db: Session = Depends(get_db)):
    check_rate(request, "auth_reset", limit=10, window=900, identifier=data.token)
    reset_password(db, data.token, data.password)
    return {"status": "ok"}


@router.post("/auth/update-profile")
def update_profile(
    data: UpdateProfileIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    if data.displayName is not None:
        name = data.displayName.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Display name cannot be empty")
        user.display_name = name[:80]

    if data.email is not None:
        email = normalize_email(data.email) or None
        if email and email != user.email:
            other = db.scalar(select(models.User).where(models.User.email == email))
            if other is not None:
                raise HTTPException(status_code=409, detail="Email already registered")
            user.email = email
            user.email_verified = False

    if data.avatarUrl is not None:
        avatar = data.avatarUrl.strip()
        if avatar and not (avatar.startswith("https://") or avatar.startswith("http://") or avatar.startswith("/")):
            raise HTTPException(status_code=400, detail="Avatar must be an http(s) URL or a local path")
        user.avatar_url = avatar[:500]

    if data.bio is not None:
        user.bio = data.bio.strip()[:1000]

    db.commit()
    return {"status": "ok", "user": _brief(user)}


@router.post("/auth/change-password")
def change_password(
    data: ChangePasswordIn,
    request: Request,
    response: Response,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "auth_change_password", limit=5, window=3600, identifier=str(user.id))
    if user.password_hash and not verify_password(user.password_hash, data.currentPassword):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    try:
        validate_password(data.newPassword)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    user.password_hash = hash_password(data.newPassword)
    revoke_all_sessions(db, user)
    token, csrf = create_session(db, user, request)
    set_session_cookies(response, token, csrf)
    return {"status": "ok", "token": token}


@router.post("/auth/delete-account")
def delete_account(
    data: DeleteAccountIn,
    request: Request,
    response: Response,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    if user.password_hash and not verify_password(user.password_hash, data.password):
        raise HTTPException(status_code=400, detail="Password is incorrect")
    db.delete(user)
    db.commit()
    clear_session_cookies(response)
    return {"status": "ok"}
