"""Authentication: users, password verification, sessions, and password resets."""

from __future__ import annotations

import hmac
from datetime import timedelta

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.config import settings
from app.db import get_db
from app.security import (
    future,
    hash_password,
    hash_token,
    needs_rehash,
    new_token,
    normalize_email,
    utcnow,
    validate_password,
    validate_username,
    verify_password,
)

SESSION_COOKIE = "qf_session"
CSRF_COOKIE = "qf_csrf"
SESSION_DAYS = 7

# Used to keep sign-in timing similar for unknown accounts vs wrong passwords.
_DUMMY_PASSWORD_HASH = hash_password("quizforge-dummy-password-for-timing")


def create_user(
    db: Session,
    username: str,
    password: str,
    display_name: str = "",
    email: str | None = None,
) -> models.User:
    try:
        username = validate_username(username)
        validate_password(password)
        email = normalize_email(email or "") or None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if db.scalar(select(models.User).where(models.User.username == username)):
        raise HTTPException(status_code=409, detail="Username already taken")
    if email and db.scalar(select(models.User).where(models.User.email == email)):
        raise HTTPException(status_code=409, detail="Email already registered")

    is_first = db.scalar(select(models.User.id).limit(1)) is None
    user = models.User(
        username=username,
        email=email,
        display_name=(display_name or username).strip()[:80],
        password_hash=hash_password(password),
        email_verified=False,
        is_admin=is_first or (email is not None and email in settings.admin_emails),
        plan="free",
    )
    db.add(user)
    try:
        db.flush()
        user.storage = models.UserStorage(user_id=user.id, data={})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Username or email already registered")
    db.refresh(user)
    return user


def authenticate(db: Session, identifier: str, password: str) -> models.User | None:
    value = (identifier or "").strip().lower()
    if not value:
        return None
    user = db.scalar(
        select(models.User).where(or_(models.User.username == value, models.User.email == value))
    )
    if user is None or not user.password_hash:
        # Burn similar CPU time to a real verification to reduce timing leaks.
        verify_password(_DUMMY_PASSWORD_HASH, password or "")
        return None
    if not verify_password(user.password_hash, password):
        return None
    if user.is_banned:
        raise HTTPException(status_code=403, detail="This account is suspended")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
        db.commit()
    return user


def create_session(db: Session, user: models.User, request: Request) -> tuple[str, str]:
    token = new_token(32)
    csrf = new_token(24)
    session = models.AuthSession(
        token_hash=hash_token(token),
        csrf_token=csrf,
        user_id=user.id,
        ip=(request.client.host if request.client else "")[:64],
        user_agent=request.headers.get("user-agent", "")[:300],
        expires_at=future(days=SESSION_DAYS),
    )
    db.add(session)
    db.commit()
    return token, csrf


def set_session_cookies(response: Response, token: str, csrf: str) -> None:
    max_age = SESSION_DAYS * 24 * 60 * 60
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def _session_tokens(request: Request) -> list[str]:
    """Return candidate session tokens, explicit bearer first.

    An ``Authorization: Bearer`` header is an explicit, per-request
    identity, so it wins over an ambient cookie. The cookie is still
    tried as a fallback, which means a stale bearer token left in
    localStorage cannot lock out a valid cookie session (and vice
    versa).
    """
    tokens: list[str] = []
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        bearer = header[7:].strip()
        if bearer:
            tokens.append(bearer)
    cookie_token = request.cookies.get(SESSION_COOKIE)
    if cookie_token and cookie_token not in tokens:
        tokens.append(cookie_token)
    return tokens


def _token_from_request(request: Request) -> str | None:
    tokens = _session_tokens(request)
    return tokens[0] if tokens else None


def resolve_session(db: Session, request: Request) -> tuple[models.User | None, models.AuthSession | None]:
    for token in _session_tokens(request):
        session = db.scalar(select(models.AuthSession).where(models.AuthSession.token_hash == hash_token(token)))
        if session is None:
            continue
        expires = session.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=utcnow().tzinfo)
        if expires <= utcnow():
            db.delete(session)
            db.commit()
            continue
        user = db.get(models.User, session.user_id)
        if user is None or user.is_banned:
            continue

        # Avoid a write on every request; once a minute is enough for presence.
        last = session.last_seen_at
        if last.tzinfo is None:
            last = last.replace(tzinfo=utcnow().tzinfo)
        if (utcnow() - last).total_seconds() > 60:
            session.last_seen_at = utcnow()
            db.commit()
        return user, session
    return None, None


def revoke_current_session(db: Session, request: Request) -> None:
    token = _token_from_request(request)
    if not token:
        return
    session = db.scalar(select(models.AuthSession).where(models.AuthSession.token_hash == hash_token(token)))
    if session is not None:
        db.delete(session)
        db.commit()


def validate_csrf(request: Request, db: Session = Depends(get_db)) -> None:
    """Validate CSRF token for mutating requests."""
    # Only validate for unsafe methods
    if request.method in {"GET", "HEAD", "OPTIONS", "TRACE"}:
        return
    
    _, session = resolve_session(db, request)
    if session is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    
    # The header must be present and match both the session and the cookie.
    # A cookie alone is ambient authority and must never satisfy CSRF.
    csrf_header = request.headers.get("x-csrf-token") or request.headers.get("X-CSRF-Token")
    csrf_cookie = request.cookies.get(CSRF_COOKIE)
    if not csrf_header or not csrf_cookie:
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    if not (
        hmac.compare_digest(csrf_header.encode("utf-8"), session.csrf_token.encode("utf-8"))
        and hmac.compare_digest(csrf_header.encode("utf-8"), csrf_cookie.encode("utf-8"))
    ):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")


def revoke_all_sessions(db: Session, user: models.User) -> None:
    for session in list(user.sessions):
        db.delete(session)
    db.commit()


def require_user(request: Request, db: Session = Depends(get_db)) -> models.User:
    user, _ = resolve_session(db, request)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in required")
    return user


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> models.User | None:
    user, _ = resolve_session(db, request)
    return user


def require_admin(user: models.User = Depends(require_user)) -> models.User:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin privileges required")
    return user


def issue_password_reset(db: Session, user: models.User) -> str:
    raw = new_token(32)
    db.add(
        models.PasswordReset(
            token_hash=hash_token(raw),
            user_id=user.id,
            expires_at=utcnow() + timedelta(minutes=30),
        )
    )
    db.commit()
    return raw


def reset_password(db: Session, raw_token: str, new_password: str) -> models.User:
    try:
        validate_password(new_password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    token_hash = hash_token(raw_token or "")
    row = db.get(models.PasswordReset, token_hash)
    if row is None or row.used_at is not None:
        raise HTTPException(status_code=400, detail="This reset link is invalid or already used")
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=utcnow().tzinfo)
    if expires <= utcnow():
        raise HTTPException(status_code=400, detail="This reset link has expired")

    user = db.get(models.User, row.user_id)
    if user is None:
        raise HTTPException(status_code=400, detail="Account not found")

    user.password_hash = hash_password(new_password)
    row.used_at = utcnow()
    for session in list(user.sessions):
        db.delete(session)
    db.commit()
    return user
