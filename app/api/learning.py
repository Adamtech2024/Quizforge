"""Phase 4 learning tools: Mistake Bank, Past Paper Analyser, Snap & Solve,
Mock Oral, and Formula Sheet Maker."""

from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import models
from app.accounts.auth import require_user
from app.db import get_db
from app.schemas import (
    FormulaSheetIn,
    LearnAnythingIn,
    MockOralGradeIn,
    MockOralIn,
    PastPaperIn,
    SnapSolveIn,
)
from app.services import learning_tools as svc
from app.services.ai import AIUnavailable, generate
from app.services.quizzes import new_id, quiz_to_dict, upsert_quiz
from app.services.rate_limit import check_rate

log = logging.getLogger("quizforge.learning")
router = APIRouter(prefix="/api/v1/tools", tags=["learning-tools"])

AI_NOTICE = "When an AI provider is available, the text or image you submit is sent to that provider to generate the result."


# ───────────────────────────── Mistake Bank ─────────────────────────────


def _mistakes_for_user(db: Session, user: models.User) -> list[dict[str, Any]]:
    attempts = db.scalars(
        select(models.Attempt)
        .where(models.Attempt.user_id == user.id)
        .order_by(models.Attempt.created_at.desc())
        .limit(200)
    ).all()
    quiz_ids = {a.quiz_id for a in attempts if a.quiz_id}
    quizzes: dict[str, models.Quiz] = {}
    if quiz_ids:
        for quiz in db.scalars(
            select(models.Quiz)
            .options(selectinload(models.Quiz.questions))
            .where(models.Quiz.id.in_(quiz_ids))
        ).all():
            quizzes[quiz.id] = quiz
    mistakes: list[dict[str, Any]] = []
    seen: set[tuple[str, int, str]] = set()
    for attempt in attempts:
        quiz = quizzes.get(attempt.quiz_id or "")
        questions = list(quiz.questions) if quiz else []
        for ans in attempt.answers or []:
            if not isinstance(ans, dict) or ans.get("correct") is True:
                continue
            idx = ans.get("questionIndex")
            if not isinstance(idx, int):
                idx = ans.get("index") if isinstance(ans.get("index"), int) else -1
            q = questions[idx] if 0 <= idx < len(questions) else None
            prompt = str((q.prompt if q else ans.get("prompt") or ans.get("q") or "")).strip()
            if not prompt:
                continue
            selected = ans.get("selected")
            key = (attempt.quiz_id or attempt.quiz_title or "", idx, prompt.lower())
            if key in seen:
                continue
            seen.add(key)
            correct = q.correct if q is not None else ans.get("correct")
            if isinstance(correct, list):
                correct_text = ", ".join(str(x) for x in correct)
            elif isinstance(correct, int) and q is not None and 0 <= correct < len(q.options or []):
                correct_text = str((q.options or [])[correct])
            else:
                correct_text = str(correct if correct not in (None, False) else "")
            if isinstance(selected, list):
                selected_text = ", ".join(
                    str((q.options or [])[int(i)]) if q is not None and isinstance(i, int) and 0 <= i < len(q.options or []) else str(i)
                    for i in selected
                )
            elif isinstance(selected, int) and q is not None and 0 <= selected < len(q.options or []):
                selected_text = str((q.options or [])[selected])
            else:
                selected_text = str(selected or "")
            mistakes.append(
                {
                    "id": f"{attempt.id}:{idx}",
                    "quizId": attempt.quiz_id or "",
                    "quizTitle": attempt.quiz_title or (quiz.title if quiz else "Quiz"),
                    "questionIndex": idx,
                    "prompt": prompt[:1000],
                    "options": list(q.options or []) if q is not None else [],
                    "selected": selected_text[:500],
                    "correct": correct_text[:500],
                    "explanation": str(q.explanation if q is not None else "").strip()[:1000],
                    "date": attempt.created_at.isoformat() if attempt.created_at else None,
                    "attemptId": attempt.id,
                    "qtype": (q.qtype if q is not None else "mcq") or "mcq",
                }
            )
            if len(mistakes) >= 200:
                return mistakes
    return mistakes


@router.get("/mistake-bank")
def mistake_bank(
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    rows = _mistakes_for_user(db, user)
    quizzes = sorted({r["quizTitle"] for r in rows if r.get("quizTitle")})
    return {
        "mistakes": rows,
        "summary": {"total": len(rows), "quizzes": len(quizzes), "quizTitles": quizzes[:30]},
        "note": "Collected from your missed questions across saved attempts. Private to your account.",
    }


@router.post("/mistake-bank/practice")
def mistake_bank_practice(
    request: Request,
    payload: dict | None = None,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "mistake_bank", limit=20)
    data = payload or {}
    try:
        limit = max(1, min(30, int(data.get("limit") or 10)))
    except (TypeError, ValueError):
        limit = 10
    title = str(data.get("title") or "Mistake Bank Practice").strip()[:200] or "Mistake Bank Practice"
    rows = _mistakes_for_user(db, user)[:limit]
    if not rows:
        raise HTTPException(status_code=404, detail="No mistakes found yet. Take a quiz first, then come back.")
    questions = []
    for row in rows:
        options = row.get("options") or []
        correct = row.get("correct") or ""
        if options and correct in options:
            correct_idx = options.index(correct)
        else:
            options = [correct or "See explanation"] + [o for o in options if o != correct][:3]
            correct_idx = 0
        questions.append(
            {
                "q": row["prompt"],
                "options": options,
                "correct": correct_idx,
                "explanation": row.get("explanation") or f"Correct answer: {correct}",
                "type": "mcq" if len(options) >= 2 else "short",
                "image": "",
            }
        )
    quiz = upsert_quiz(
        db,
        user,
        {
            "id": new_id("qz"),
            "title": title,
            "desc": f"Practice quiz built from {len(questions)} past mistake(s).",
            "category": "General",
            "tags": ["mistake-bank"],
            "difficulty": "Mixed",
            "type": "Mixed",
            "focus": "Weak spots",
            "tone": "Neutral",
            "public": False,
            "questions": questions,
        },
    )
    db.commit()
    db.refresh(quiz)
    return {"ok": True, "quiz": quiz_to_dict(quiz)}


# ───────────────────────── Past Paper Analyser ─────────────────────────


@router.post("/past-paper")
async def past_paper(request: Request, data: PastPaperIn):
    check_rate(request, "past_paper", limit=20)
    text = data.text.strip()
    if len(re.findall(r"[A-Za-z0-9'’-]+", text)) < 15:
        raise HTTPException(status_code=400, detail="Paste a longer past-paper extract to analyse.")
    fallback = svc.local_past_paper(text, data.subject.strip(), data.board.strip(), data.year.strip())
    try:
        raw, provider = await generate(
            svc.past_paper_prompt(text, data.subject.strip(), data.board.strip(), data.year.strip()),
            [],
            system="You analyse exam papers accurately. Return JSON only.",
            temperature=0.3,
            max_tokens=3072,
        )
        parsed = svc.parse_past_paper(raw, text, data.subject.strip(), data.board.strip(), data.year.strip())
        if parsed:
            parsed["provider"] = provider
            parsed["aiNotice"] = AI_NOTICE
            return parsed
    except AIUnavailable as exc:
        log.info("Past paper using local analysis: %s", exc)
    except Exception:
        log.exception("Past paper analysis failed; using local analysis")
    fallback["provider"] = "local"
    fallback["aiNotice"] = AI_NOTICE
    return fallback


# ───────────────────────────── Snap & Solve ─────────────────────────────


@router.post("/snap-solve")
async def snap_solve(request: Request, data: SnapSolveIn):
    check_rate(request, "snap_solve", limit=30)
    text = data.text.strip()
    image = (data.image or "").strip()
    if not text and not image:
        raise HTTPException(status_code=400, detail="Add a photo of the question or type it in.")
    subject = data.subject.strip()
    fallback = svc.local_snap_solve(text, subject)
    images = [{"content": image, "mime": data.mime or "image/jpeg", "is_image": True}] if image else []
    try:
        raw, provider = await generate(
            svc.snap_solve_prompt(text, subject, has_image=bool(image)),
            images,
            system="You are a patient step-by-step tutor. Return JSON only.",
            temperature=0.25,
            max_tokens=3072,
        )
        parsed = svc.parse_snap_solve(raw, text, subject)
        if parsed:
            parsed["provider"] = provider
            parsed["aiNotice"] = AI_NOTICE
            return parsed
    except AIUnavailable as exc:
        log.info("Snap & Solve using local guide: %s", exc)
    except Exception:
        log.exception("Snap & Solve failed; using local guide")
    fallback["provider"] = "local"
    fallback["aiNotice"] = AI_NOTICE
    if image and not text:
        fallback["note"] = "The photo was received, but no AI provider is available to read it. Type the question or configure an AI provider."
    return fallback


# ────────────────────────────── Mock Oral ──────────────────────────────


@router.post("/mock-oral")
async def mock_oral(request: Request, data: MockOralIn):
    check_rate(request, "mock_oral", limit=20)
    topic = data.topic.strip()
    fallback = svc.local_mock_oral(topic, data.level.strip(), data.count, data.subject.strip())
    try:
        raw, provider = await generate(
            svc.mock_oral_prompt(topic, data.level.strip(), data.count, data.subject.strip()),
            [],
            system="You are a fair oral examiner. Return JSON only.",
            temperature=0.4,
            max_tokens=3072,
        )
        parsed = svc.parse_mock_oral(raw, topic, data.level.strip(), data.count, data.subject.strip())
        if parsed:
            parsed["provider"] = provider
            parsed["aiNotice"] = AI_NOTICE
            return parsed
    except AIUnavailable as exc:
        log.info("Mock Oral using local questions: %s", exc)
    except Exception:
        log.exception("Mock Oral generation failed; using local questions")
    fallback["provider"] = "local"
    fallback["aiNotice"] = AI_NOTICE
    return fallback


@router.post("/mock-oral/grade")
async def mock_oral_grade(request: Request, data: MockOralGradeIn):
    check_rate(request, "mock_oral_grade", limit=40)
    answer = data.answer.strip()
    if len(re.findall(r"[A-Za-z0-9'’-]+", answer)) < 3:
        raise HTTPException(status_code=400, detail="Give a longer answer to grade.")
    fallback = svc.local_grade_oral(data.topic.strip(), data.question.strip(), answer, data.keyPoints)
    try:
        raw, provider = await generate(
            svc.oral_grade_prompt(data.topic.strip(), data.question.strip(), answer, data.keyPoints),
            [],
            system="You are a precise oral-exam marker. Return JSON only.",
            temperature=0.25,
            max_tokens=2048,
        )
        parsed = svc.parse_oral_grade(raw, data.topic.strip(), data.question.strip(), answer, data.keyPoints)
        if parsed:
            parsed["provider"] = provider
            parsed["aiNotice"] = AI_NOTICE
            return parsed
    except AIUnavailable as exc:
        log.info("Mock Oral grade using local rubric: %s", exc)
    except Exception:
        log.exception("Mock Oral grading failed; using local rubric")
    fallback["provider"] = "local"
    fallback["aiNotice"] = AI_NOTICE
    return fallback


# ────────────────────────── Formula Sheet Maker ──────────────────────────


@router.post("/formula-sheet")
async def formula_sheet(request: Request, data: FormulaSheetIn):
    check_rate(request, "formula_sheet", limit=25)
    topic = data.topic.strip()
    fallback = svc.local_formula_sheet(topic, data.subject.strip(), data.level.strip(), data.text.strip())
    try:
        raw, provider = await generate(
            svc.formula_sheet_prompt(topic, data.subject.strip(), data.level.strip(), data.text.strip()),
            [],
            system="You create accurate, concise formula sheets. Return JSON only.",
            temperature=0.2,
            max_tokens=3072,
        )
        parsed = svc.parse_formula_sheet(raw, topic, data.subject.strip(), data.level.strip(), data.text.strip())
        if parsed:
            parsed["provider"] = provider
            parsed["aiNotice"] = AI_NOTICE
            return parsed
    except AIUnavailable as exc:
        log.info("Formula sheet using local bank: %s", exc)
    except Exception:
        log.exception("Formula sheet failed; using local bank")
    fallback["provider"] = "local"
    fallback["aiNotice"] = AI_NOTICE
    return fallback


# ───────────────────────── Learn Anything ─────────────────────────


@router.post("/learn-anything")
async def learn_anything(request: Request, data: LearnAnythingIn):
    check_rate(request, "learn_anything", limit=30)
    topic = data.topic.strip()
    subject = data.subject.strip()
    level = data.level.strip() or "beginner"
    goal = data.goal.strip()
    fallback = svc.local_learn_anything(topic, subject, level, goal)
    try:
        raw, provider = await generate(
            svc.learn_anything_prompt(topic, subject, level, goal),
            [],
            system="You are an expert study coach who writes accurate, practical cheat sheets for any subject. Return JSON only.",
            temperature=0.35,
            max_tokens=3600,
        )
        parsed = svc.parse_learn_anything(raw, topic, subject, level, goal)
        if parsed:
            parsed["provider"] = provider
            parsed["aiNotice"] = AI_NOTICE
            return parsed
    except AIUnavailable as exc:
        log.info("Learn Anything using local starter sheet: %s", exc)
    except Exception:
        log.exception("Learn Anything generation failed; using local starter sheet")
    fallback["provider"] = "local"
    fallback["aiNotice"] = AI_NOTICE
    return fallback
