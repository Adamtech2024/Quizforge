"""Public discovery endpoints: quizzes, platform stats, and profiles."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app import models
from app.db import get_db
from app.deps import optional_user
from app.security import validate_username
from app.services import exam_catalog
from app.services.quizzes import attempt_to_dict, quiz_to_dict, user_payload

router = APIRouter(prefix="/api/v1", tags=["public"])


@router.get("/public/quizzes")
def public_quizzes(
    category: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=50, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = (
        select(models.Quiz)
        .options(selectinload(models.Quiz.owner), selectinload(models.Quiz.questions))
        .where(models.Quiz.is_public.is_(True))
        .order_by(models.Quiz.updated_at.desc())
        .offset(offset)
        .limit(limit)
    )
    if category and category.lower() != "all":
        stmt = stmt.where(func.lower(models.Quiz.category) == category.lower())
    return {"quizzes": [quiz_to_dict(q) for q in db.scalars(stmt).all()]}


@router.get("/public/featured-quizzes")
def public_featured_quizzes(db: Session = Depends(get_db)):
    """Read-only, sanitized landing-page demo quizzes.

    Only public + explicitly featured quizzes are exposed. No owner, email,
    play count, likes, or private fields are returned; each quiz is capped to
    five questions for the instant demo.
    """
    rows = db.scalars(
        select(models.Quiz)
        .options(selectinload(models.Quiz.questions))
        .where(models.Quiz.is_public.is_(True), models.Quiz.is_featured.is_(True))
        .order_by(models.Quiz.updated_at.desc())
        .limit(24)
    ).all()
    quizzes = []
    for quiz in rows:
        questions = []
        for row in quiz.questions or []:
            prompt = str(row.prompt or "").strip()
            options = [str(option) for option in (row.options or [])]
            if not prompt or not options:
                continue
            questions.append(
                {
                    "q": prompt,
                    "options": options,
                    "correct": row.correct,
                    "explanation": str(row.explanation or "").strip()[:600],
                    "type": str(row.qtype or "mcq"),
                }
            )
            if len(questions) >= 5:
                break
        if not questions:
            continue
        quizzes.append(
            {
                "id": quiz.id,
                "title": quiz.title[:200],
                "category": (quiz.category or "General")[:40],
                "description": (quiz.description or "").strip()[:240],
                "questions": questions,
            }
        )
    return {"quizzes": quizzes, "count": len(quizzes)}


@router.get("/public/exams")
def public_exams(
    region: str | None = Query(default=None, max_length=60),
    q: str | None = Query(default=None, max_length=120),
):
    """Exam board catalogue used by the Exam Gallery and Past Papers browser."""
    boards = exam_catalog.list_boards(region=region or "", q=q or "")
    return {
        "boards": boards,
        "count": len(boards),
        "regions": exam_catalog.regions(),
    }


@router.get("/public/past-papers")
def public_past_papers(
    board: str | None = Query(default=None, max_length=80),
    subject: str | None = Query(default=None, max_length=80),
    year: str | None = Query(default=None, max_length=12),
    region: str | None = Query(default=None, max_length=60),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=60, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """Browse the past-paper index. Paper links open each board's official archive."""
    return exam_catalog.query_past_papers(
        board=board or "",
        subject=subject or "",
        year=year or "",
        region=region or "",
        q=q or "",
        limit=limit,
        offset=offset,
    )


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
