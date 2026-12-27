"""Question bank, tag index, and randomized weak-spots quiz builder."""

from __future__ import annotations

import random
import re
import uuid
from collections import Counter

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import models
from app.accounts.auth import require_user
from app.db import get_db

router = APIRouter(prefix="/api/v1/bank", tags=["question-bank"])


def _slug(title: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (title or "quiz").lower()).strip("-")[:50] or "quiz"
    return f"{base}-{uuid.uuid4().hex[:6]}"


@router.get("/tags")
def list_tags(
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    quizzes = db.scalars(
        select(models.Quiz)
        .options(selectinload(models.Quiz.questions))
        .where(models.Quiz.owner_id == user.id)
    ).all()
    counts: Counter[str] = Counter()
    for quiz in quizzes:
        q_count = len(quiz.questions)
        for tag in quiz.tags or []:
            t = str(tag).strip().lower()
            if t:
                counts[t] += q_count
    return {
        "tags": [{"tag": k, "questions": v} for k, v in counts.most_common(100)]
    }


@router.get("/questions")
def search_bank(
    tag: str = Query(default="", max_length=40),
    q: str = Query(default="", max_length=120),
    qtype: str = Query(default="", max_length=20),
    limit: int = Query(default=50, ge=1, le=200),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Search and filter the current user's reusable question bank."""
    quizzes = db.scalars(
        select(models.Quiz)
        .options(selectinload(models.Quiz.questions))
        .where(models.Quiz.owner_id == user.id)
        .order_by(models.Quiz.updated_at.desc())
    ).all()
    want_tag = tag.strip().lower()
    want_text = q.strip().lower()
    want_type = qtype.strip().lower()
    items: list[dict] = []

    for quiz in quizzes:
        q_tags = [str(t).strip().lower() for t in (quiz.tags or []) if str(t).strip()]
        if want_tag and want_tag not in q_tags:
            continue
        for row in quiz.questions:
            if want_type and row.qtype.lower() != want_type:
                continue
            if want_text and want_text not in (row.prompt or "").lower() and want_text not in (quiz.title or "").lower():
                continue
            items.append(
                {
                    "id": row.id,
                    "quizId": quiz.id,
                    "quizTitle": quiz.title,
                    "tags": list(quiz.tags or []),
                    "qtype": row.qtype,
                    "prompt": row.prompt,
                    "options": list(row.options or []),
                    "correct": row.correct,
                    "explanation": row.explanation,
                }
            )
            if len(items) >= limit:
                return {"questions": items, "total": len(items), "truncated": True}
    return {"questions": items, "total": len(items), "truncated": False}


@router.post("/weak-spots-quiz")
def build_weak_spots_quiz(
    payload: dict = Body(default={}),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Build a randomized quiz from questions the user missed in past attempts."""
    limit = max(1, min(50, int(payload.get("limit") or 15)))
    save = bool(payload.get("save", True))
    title = str(payload.get("title") or "Weak Spots Review").strip()[:200]

    attempts = db.scalars(
        select(models.Attempt)
        .where(models.Attempt.user_id == user.id)
        .order_by(models.Attempt.created_at.desc())
        .limit(100)
    ).all()

    missed_prompts: Counter[str] = Counter()
    missed_by_quiz: dict[str, set[int]] = {}
    for att in attempts:
        for ans in att.answers or []:
            if not isinstance(ans, dict):
                continue
            is_right = ans.get("correct")
            if is_right is True:
                continue
            prompt_txt = str(ans.get("prompt") or ans.get("q") or "").strip().lower()
            if prompt_txt:
                missed_prompts[prompt_txt] += 1
            idx = ans.get("index")
            if att.quiz_id and isinstance(idx, int) and idx >= 0:
                missed_by_quiz.setdefault(att.quiz_id, set()).add(idx)

    # Gather matching questions from accessible quizzes
    owned_or_attempted_ids = set(missed_by_quiz.keys())
    candidate_quizzes = db.scalars(
        select(models.Quiz)
        .options(selectinload(models.Quiz.questions))
        .where(
            (models.Quiz.owner_id == user.id)
            | (models.Quiz.id.in_(owned_or_attempted_ids) if owned_or_attempted_ids else False)
        )
    ).all()

    picked: dict[str, models.Question] = {}
    for quiz in candidate_quizzes:
        if not quiz.is_public and quiz.owner_id != user.id:
            continue
        bad_indices = missed_by_quiz.get(quiz.id, set())
        for pos, row in enumerate(quiz.questions):
            key = (row.prompt or "").strip().lower()
            if not key:
                continue
            if pos in bad_indices or key in missed_prompts:
                picked[key] = row

    pool = list(picked.values())
    if not pool:
        raise HTTPException(
            status_code=404,
            detail="No missed questions found yet. Take a quiz first to build a weak-spots review.",
        )

    random.shuffle(pool)
    chosen = pool[:limit]
    questions_out = [
        {
            "qtype": r.qtype,
            "prompt": r.prompt,
            "options": list(r.options or []),
            "correct": r.correct,
            "explanation": r.explanation,
        }
        for r in chosen
    ]

    if not save:
        return {"ok": True, "saved": False, "questions": questions_out, "count": len(questions_out)}

    quiz = models.Quiz(
        id=f"qz_{uuid.uuid4().hex[:12]}",
        owner_id=user.id,
        title=title,
        description=f"Auto-generated review of {len(questions_out)} weak-spot question(s)",
        category="review",
        tags=["weak-spots", "review"],
        is_public=False,
        share_slug=_slug(title),
    )
    db.add(quiz)
    db.flush()
    for pos, q in enumerate(questions_out):
        db.add(
            models.Question(
                quiz_id=quiz.id,
                position=pos,
                qtype=q["qtype"],
                prompt=q["prompt"],
                options=q["options"],
                correct=q["correct"],
                explanation=q["explanation"],
            )
        )
    db.commit()
    return {"ok": True, "saved": True, "quizId": quiz.id, "title": quiz.title, "count": len(questions_out)}
