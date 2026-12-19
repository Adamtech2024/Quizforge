"""Open Graph share cards: PNG previews for quizzes, results, and the brand.

Routes live under ``/api/v1/og`` and are public (no auth) so social crawlers
and share targets can fetch them. Everything rendered comes from the database
(public quizzes only) or the fixed brand copy, so the images cannot be used to
host arbitrary text.
"""

from __future__ import annotations

import re
from hashlib import sha256

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app import models
from app.db import get_db
from app.services import og
from app.services.rate_limit import check_rate

router = APIRouter(prefix="/api/v1/og", tags=["og"])


def _png_response(png: bytes, request: Request, max_age: int = 86_400) -> Response:
    etag = '"' + sha256(png).hexdigest()[:32] + '"'
    headers = {"ETag": etag, "Cache-Control": f"public, max-age={max_age}"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=png, media_type="image/png", headers=headers)


def _quiz_by_id_or_slug(db: Session, value: str) -> models.Quiz | None:
    key = (value or "").strip()[:80]
    if not key:
        return None
    return db.scalar(
        select(models.Quiz)
        .options(selectinload(models.Quiz.owner))
        .where(or_(models.Quiz.id == key, models.Quiz.share_slug == key))
    )


@router.get("/quiz/{quiz_id}.png")
def quiz_card(
    quiz_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """1200x630 preview card for a public quiz share link."""
    check_rate(request, "og", limit=180)
    if not og.pillow_available():
        raise HTTPException(status_code=503, detail="Image rendering is unavailable")
    quiz = _quiz_by_id_or_slug(db, quiz_id)
    if quiz is None or not quiz.is_public:
        raise HTTPException(status_code=404, detail="Quiz not found")
    question_count = int(
        db.scalar(
            select(func.count())
            .select_from(models.Question)
            .where(models.Question.quiz_id == quiz.id)
        )
        or 0
    )
    png = og.render_quiz_card(
        quiz_id=quiz.id,
        title=quiz.title,
        category=quiz.category or "",
        author=quiz.owner.username if quiz.owner else "",
        question_count=question_count,
        plays=int(quiz.plays or 0),
        likes=int(quiz.likes_count or 0),
        updated_at=quiz.updated_at,
    )
    return _png_response(png, request)


@router.get("/result.png")
def result_card(
    request: Request,
    quiz: str = Query(default="", max_length=80),
    score: int = Query(default=0, ge=0, le=100_000),
    total: int = Query(default=0, ge=0, le=100_000),
    player: str = Query(default="", max_length=40),
    db: Session = Depends(get_db),
):
    """1200x630 'I scored X% — can you beat me?' card for a public quiz."""
    check_rate(request, "og", limit=180)
    if not og.pillow_available():
        raise HTTPException(status_code=503, detail="Image rendering is unavailable")
    row = _quiz_by_id_or_slug(db, quiz)
    if row is None or not row.is_public:
        raise HTTPException(status_code=404, detail="Quiz not found")
    clean_player = re.sub(r"[^A-Za-z0-9_.-]", "", player or "")[:32]
    png = og.render_result_card(
        quiz_id=row.id,
        title=row.title,
        score=score,
        total=total,
        player=clean_player,
    )
    return _png_response(png, request, max_age=3_600)


@router.get("/brand.png")
def brand_card(request: Request):
    """Default site-wide social card."""
    check_rate(request, "og", limit=180)
    if not og.pillow_available():
        raise HTTPException(status_code=503, detail="Image rendering is unavailable")
    return _png_response(og.render_brand_card(), request)
