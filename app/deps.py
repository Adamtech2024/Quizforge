"""Shared FastAPI dependencies."""

from __future__ import annotations

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app import models
from app.accounts.auth import resolve_session, validate_csrf
from app.db import get_db


def optional_user(request: Request, db: Session = Depends(get_db)) -> models.User | None:
    user, _ = resolve_session(db, request)
    return user


def require_csrf(_csrf: None = Depends(validate_csrf)) -> None:
    """Dependency to enforce CSRF validation on mutating endpoints."""
    pass
