"""Shared note snapshots: create a public slug, then read it back."""

from __future__ import annotations

import re
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.config import settings
from app.db import get_db
from app.deps import optional_user
from app.schemas import ShareNoteIn
from app.security import iso

router = APIRouter(prefix="/api/v1/notes", tags=["notes"])

_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{8,32}$")
_RATE_LIMIT: dict[str, list[float]] = {}
_RATE_WINDOW = 60 * 60
_RATE_MAX = 20


def _check_rate(request: Request, bucket: str, limit: int = _RATE_MAX) -> None:
    ip = request.client.host if request.client else "unknown"
    key = f"{bucket}:{ip}"
    now = time.time()
    stamps = [stamp for stamp in _RATE_LIMIT.get(key, []) if now - stamp < _RATE_WINDOW]
    stamps.append(now)
    _RATE_LIMIT[key] = stamps
    if len(_RATE_LIMIT) > 5000:
        for stale in [k for k, v in _RATE_LIMIT.items() if not v or now - v[-1] > _RATE_WINDOW]:
            _RATE_LIMIT.pop(stale, None)
    if len(stamps) > limit:
        raise HTTPException(status_code=429, detail="Too many shared notes. Try again later.")


def _fallback_title(content: str) -> str:
    for line in content.splitlines():
        value = re.sub(r"^\s*#{1,6}\s*", "", line).strip()
        if value:
            return value[:120]
    return "Untitled note"


@router.post("/share")
def share_note(
    request: Request,
    data: ShareNoteIn,
    db: Session = Depends(get_db),
    user: models.User | None = Depends(optional_user),
):
    _check_rate(request, "notes-share")
    content = data.content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not content:
        raise HTTPException(status_code=400, detail="Write something before sharing.")

    title = data.title.strip()[:160] or _fallback_title(content)
    slug = ""
    for _ in range(5):
        candidate = secrets.token_urlsafe(9)
        exists = db.scalar(select(models.SharedNote.id).where(models.SharedNote.slug == candidate))
        if not exists:
            slug = candidate
            break
    if not slug:
        raise HTTPException(status_code=503, detail="Could not allocate a share link. Try again.")

    note = models.SharedNote(
        slug=slug,
        title=title,
        content=content,
        owner_id=user.id if user else None,
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    return {
        "slug": note.slug,
        "title": note.title,
        "url": f"{settings.app_base_url.rstrip('/')}/n/{note.slug}",
        "createdAt": iso(note.created_at),
    }


@router.get("/shared/{slug}")
def get_shared_note(slug: str, db: Session = Depends(get_db)):
    if not _SLUG_RE.fullmatch(slug):
        raise HTTPException(status_code=404, detail="Shared note not found")
    note = db.scalar(select(models.SharedNote).where(models.SharedNote.slug == slug))
    if note is None:
        raise HTTPException(status_code=404, detail="Shared note not found")
    note.views += 1
    db.commit()
    return {
        "slug": note.slug,
        "title": note.title,
        "content": note.content,
        "views": note.views,
        "createdAt": iso(note.created_at),
        "updatedAt": iso(note.updated_at),
    }
