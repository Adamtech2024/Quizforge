"""Public discovery endpoints: quizzes, platform stats, and profiles."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app import models
from app.db import get_db
from app.deps import optional_user
from app.security import validate_username
from app.services.quizzes import attempt_to_dict, quiz_to_dict, user_payload

router = APIRouter(prefix="/api/v1", tags=["public"])


@router.get("/public/quizzes")
def public_quizzes(
    category: str | None = Query(default=None, max_length=40),
    db: Session = Depends(get_db),
):
    stmt = (
        select(models.Quiz)
        .options(selectinload(models.Quiz.owner), selectinload(models.Quiz.questions))
        .where(models.Quiz.is_public.is_(True))
        .order_by(models.Quiz.updated_at.desc())
        .limit(200)
    )
    if category and category.lower() != "all":
        stmt = stmt.where(func.lower(models.Quiz.category) == category.lower())
    return {"quizzes": [quiz_to_dict(q) for q in db.scalars(stmt).all()]}


@router.get("/stats")
def platform_stats(db: Session = Depends(get_db)):
    quizzes = db.scalar(select(func.count(models.Quiz.id))) or 0
    users = db.scalar(select(func.count(models.User.id))) or 0
    plays = db.scalar(select(func.coalesce(func.sum(models.Quiz.plays), 0))) or 0
    return {"quizzes": int(quizzes), "users": int(users), "plays": int(plays)}


@router.get("/users/{username}")
def user_profile(
    username: str,
    db: Session = Depends(get_db),
    viewer: models.User | None = Depends(optional_user),
):
    try:
        username = validate_username(username)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid username")

    user = db.scalar(select(models.User).where(models.User.username == username))
    if user is None or user.is_banned:
        raise HTTPException(status_code=404, detail="User not found")

    include_private = viewer is not None and (viewer.id == user.id or viewer.is_admin)
    payload = user_payload(db, user, include_private=include_private)
    if not include_private:
        payload["user"].pop("email", None)
    return payload


@router.get("/stats/user/{username}")
def user_stats(
    username: str,
    db: Session = Depends(get_db),
    viewer: models.User | None = Depends(optional_user),
):
    try:
        username = validate_username(username)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid username")

    user = db.scalar(select(models.User).where(models.User.username == username))
    if user is None or user.is_banned:
        raise HTTPException(status_code=404, detail="User not found")

    include_private = viewer is not None and (viewer.id == user.id or viewer.is_admin)
    attempts = db.scalars(
        select(models.Attempt)
        .where(models.Attempt.user_id == user.id)
        .order_by(models.Attempt.created_at.asc())
    ).all()
    scores = [a.percentage for a in attempts]
    summary = {
        "total": len(attempts),
        "avg": round(sum(scores) / len(scores), 1) if scores else 0,
        "best": max(scores) if scores else 0,
        "worst": min(scores) if scores else 0,
    }
    return {
        "attempts": [attempt_to_dict(a) for a in attempts][-50:] if include_private else [],
        "summary": summary,
    }
