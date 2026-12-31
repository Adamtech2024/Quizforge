"""Quiz retrieval and share-link endpoints.

The local-first UI normally gets quizzes through ``/api/users/{username}`` and
``/api/public/quizzes``; these routes exist so a shared ``/quiz/{id}`` link can
resolve to a canonical quiz even if the owner's profile changes.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app import models
from app.db import get_db
from app.deps import optional_user
from app.services.quizzes import quiz_to_dict
from app.services.rate_limit import check_rate

router = APIRouter(prefix="/api/v1", tags=["quizzes"])


@router.get("/quizzes/{quiz_id}")
def get_quiz(
    quiz_id: str,
    db: Session = Depends(get_db),
    viewer: models.User | None = Depends(optional_user),
):
    value = (quiz_id or "").strip()[:80]
    if not value:
        raise HTTPException(status_code=400, detail="Quiz id required")

    quiz = db.scalar(
        select(models.Quiz)
        .options(selectinload(models.Quiz.owner), selectinload(models.Quiz.questions))
        .where(or_(models.Quiz.id == value, models.Quiz.share_slug == value))
    )
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found")

    can_view = quiz.is_public or (viewer is not None and (viewer.id == quiz.owner_id or viewer.is_admin))
    if not can_view:
        raise HTTPException(status_code=404, detail="Quiz not found")

    return {"quiz": quiz_to_dict(quiz)}


@router.post("/quizzes/{quiz_id}/play")
def register_play(
    quiz_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """Increment the public play counter once per play."""
    check_rate(request, "play", limit=60, window=60, identifier=quiz_id)
    quiz = db.scalar(
        select(models.Quiz).where(
            or_(models.Quiz.id == quiz_id, models.Quiz.share_slug == quiz_id)
        )
    )
    if quiz is None or not quiz.is_public:
        raise HTTPException(status_code=404, detail="Quiz not found")
    quiz.plays = int(quiz.plays or 0) + 1
    db.commit()
    return {"status": "ok", "plays": quiz.plays}
