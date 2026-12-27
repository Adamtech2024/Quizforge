"""Phase 2 — opt-in scheduled tests from Google Classroom.

Reads only Classroom courses/coursework/materials (GET). Students own their
schedules; every route verifies the signed-in owner. Imported source metadata
is stored so students can inspect and delete it.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.api.gclass import _access_token, _connection, _google_error, _require_connection
from app.accounts.auth import require_user
from app.db import get_db
from app.services import gclass as gclass_svc
from app.services import scheduled_tests as svc
from app.services.ai import AIUnavailable, generate, parse_questions
from app.services.gclass import GClassAPIError
from app.services.quizzes import new_id, quiz_to_dict, upsert_quiz
from app.services.rate_limit import check_rate

log = logging.getLogger("quizforge.scheduled")
router = APIRouter(prefix="/api/v1/scheduled-tests", tags=["scheduled-tests"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _schedule_json(row: models.ScheduledTest, *, now: datetime | None = None) -> dict:
    current = now or _now()
    next_at = row.next_run_at
    if next_at is not None and next_at.tzinfo is None:
        next_at = next_at.replace(tzinfo=timezone.utc)
    due = bool(row.enabled and next_at is not None and next_at <= current)
    return {
        "id": row.id,
        "courseId": row.course_id,
        "courseName": row.course_name,
        "courseSection": row.course_section,
        "weeks": row.weeks,
        "frequencyWeeks": row.frequency_weeks,
        "enabled": bool(row.enabled),
        "due": due,
        "nextRunAt": _iso(next_at),
        "lastRunAt": _iso(row.last_run_at),
        "lastQuizId": row.last_quiz_id or None,
        "lastNote": row.last_note or "",
        "lastInsufficient": bool(row.last_insufficient),
        "sources": row.last_sources or [],
        "createdAt": _iso(row.created_at),
        "updatedAt": _iso(row.updated_at),
    }


def _require_schedule(db: Session, user: models.User, schedule_id: str) -> models.ScheduledTest:
    row = db.get(models.ScheduledTest, schedule_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Scheduled test not found")
    return row


def delete_user_scheduled_data(db: Session, user: models.User, *, delete_quizzes: bool = False) -> dict:
    import_count = len(
        db.scalars(
            select(models.ScheduledTestImport).where(models.ScheduledTestImport.user_id == user.id)
        ).all()
    )
    schedules = db.scalars(
        select(models.ScheduledTest).where(models.ScheduledTest.user_id == user.id)
    ).all()
    for row in schedules:
        db.delete(row)
    quizzes_deleted = 0
    if delete_quizzes:
        quizzes = db.scalars(
            select(models.Quiz).where(models.Quiz.owner_id == user.id)
        ).all()
        for quiz in quizzes:
            if "scheduled-test" in [str(t) for t in (quiz.tags or [])]:
                db.delete(quiz)
                quizzes_deleted += 1
    db.flush()
    return {"schedules": len(schedules), "imports": import_count, "quizzes": quizzes_deleted}


@router.get("")
def list_scheduled(
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(models.ScheduledTest)
        .where(models.ScheduledTest.user_id == user.id)
        .order_by(models.ScheduledTest.created_at.desc())
    ).all()
    now = _now()
    return {"schedules": [_schedule_json(row, now=now) for row in rows]}


@router.post("")
async def create_scheduled(
    request: Request,
    payload: dict = Body(default={}),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "scheduled", limit=40)
    course_id = str(payload.get("courseId") or "").strip()[:80]
    if not course_id:
        raise HTTPException(status_code=400, detail="Pick a Google Classroom class first.")
    try:
        weeks = max(1, min(12, int(payload.get("weeks") or 4)))
        frequency = max(1, min(8, int(payload.get("frequencyWeeks") or 2)))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Weeks and frequency must be numbers.")
    conn = _require_connection(db, user)
    try:
        token = await _access_token(db, conn)
        course = await gclass_svc.get_course(token, course_id)
    except GClassAPIError as exc:
        raise _google_error(db, conn, exc) from exc

    existing = db.scalar(
        select(models.ScheduledTest).where(
            models.ScheduledTest.user_id == user.id,
            models.ScheduledTest.course_id == course["id"],
        )
    )
    now = _now()
    if existing is None:
        existing = models.ScheduledTest(
            id="sched_" + uuid.uuid4().hex[:12],
            user_id=user.id,
            course_id=course["id"],
        )
        db.add(existing)
    existing.course_name = course["name"][:300]
    existing.course_section = course["section"][:200]
    existing.weeks = weeks
    existing.frequency_weeks = frequency
    existing.enabled = True
    if existing.next_run_at is None:
        existing.next_run_at = now + timedelta(weeks=frequency)
    existing.updated_at = now
    db.commit()
    db.refresh(existing)
    return {"schedule": _schedule_json(existing, now=now)}


@router.patch("/{schedule_id}")
def update_scheduled(
    schedule_id: str,
    request: Request,
    payload: dict = Body(default={}),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "scheduled", limit=60)
    row = _require_schedule(db, user, schedule_id)
    now = _now()
    if "weeks" in payload:
        try:
            row.weeks = max(1, min(12, int(payload.get("weeks") or row.weeks)))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Weeks must be a number.")
    if "frequencyWeeks" in payload:
        try:
            freq = max(1, min(8, int(payload.get("frequencyWeeks") or row.frequency_weeks)))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Frequency must be a number.")
        row.frequency_weeks = freq
        base = row.last_run_at or now
        row.next_run_at = base + timedelta(weeks=freq)
    if "enabled" in payload:
        row.enabled = bool(payload.get("enabled"))
        if row.enabled and row.next_run_at is None:
            row.next_run_at = now + timedelta(weeks=row.frequency_weeks)
    row.updated_at = now
    db.commit()
    db.refresh(row)
    return {"schedule": _schedule_json(row, now=now)}


@router.post("/{schedule_id}/skip")
def skip_scheduled(
    schedule_id: str,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "scheduled", limit=60)
    row = _require_schedule(db, user, schedule_id)
    now = _now()
    row.next_run_at = now + timedelta(weeks=row.frequency_weeks)
    row.last_note = f"Skipped — next suggestion {row.next_run_at.date().isoformat()}."
    row.updated_at = now
    db.commit()
    db.refresh(row)
    return {"schedule": _schedule_json(row, now=now)}


@router.post("/{schedule_id}/build")
async def build_scheduled(
    schedule_id: str,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "scheduled_build", limit=20)
    row = _require_schedule(db, user, schedule_id)
    conn = _require_connection(db, user)
    try:
        token = await _access_token(db, conn)
        coursework = await gclass_svc.list_coursework_full(token, row.course_id)
        materials = await gclass_svc.list_coursework_materials(token, row.course_id)
    except GClassAPIError as exc:
        raise _google_error(db, conn, exc) from exc

    now = _now()
    sources = svc.collect_sources(coursework, materials, row.weeks, now=now)
    # Refresh stored imported metadata for this schedule.
    for old in db.scalars(
        select(models.ScheduledTestImport).where(
            models.ScheduledTestImport.schedule_id == row.id
        )
    ).all():
        db.delete(old)
    db.flush()
    for item in sources:
        db.add(
            models.ScheduledTestImport(
                schedule_id=row.id,
                user_id=user.id,
                source_type=item["type"],
                source_id=item["id"],
                title=item["title"][:300],
                course_id=row.course_id,
                link=item["link"],
                excerpt=item["excerpt"],
            )
        )

    row.last_sources = svc.source_summary(sources)
    row.last_run_at = now
    row.next_run_at = now + timedelta(weeks=row.frequency_weeks)
    row.updated_at = now

    reason = svc.insufficient_reason(sources)
    if reason:
        row.last_insufficient = True
        row.last_note = reason
        row.last_quiz_id = None
        db.commit()
        db.refresh(row)
        return {
            "ok": True,
            "insufficient": True,
            "message": reason,
            "sources": row.last_sources,
            "schedule": _schedule_json(row, now=now),
            "quiz": None,
        }

    questions: list[dict] = []
    provider = "local"
    try:
        raw, provider_name = await generate(
            svc.quiz_prompt(sources, 6),
            [],
            system="You write accurate school quiz questions grounded only in supplied Classroom material. Return JSON only.",
            temperature=0.35,
            max_tokens=3072,
        )
        parsed = parse_questions(raw)
        if parsed:
            questions = parsed[:6]
            provider = provider_name
    except AIUnavailable as exc:
        log.info("Scheduled test using local questions: %s", exc)
    except Exception:
        log.exception("Scheduled test AI generation failed; using local questions")

    if not questions:
        questions = svc.local_questions(sources, 6)
        provider = "local"
    if not questions:
        row.last_insufficient = True
        row.last_note = "Not enough content could be turned into questions yet."
        row.last_quiz_id = None
        db.commit()
        db.refresh(row)
        return {
            "ok": True,
            "insufficient": True,
            "message": row.last_note,
            "sources": row.last_sources,
            "schedule": _schedule_json(row, now=now),
            "quiz": None,
        }

    title = f"Scheduled test · {row.course_name or 'Classroom'}"
    titles = [s["title"] for s in sources[:6]]
    desc = (
        f"Built from {len(sources)} Google Classroom item(s) covering the last {row.weeks} week(s). "
        f"Sources: {', '.join(titles)}."
    )
    quiz = upsert_quiz(
        db,
        user,
        {
            "id": new_id("qz"),
            "title": title[:200],
            "desc": desc[:20_000],
            "category": "General",
            "tags": ["scheduled-test", row.course_name or "Classroom"],
            "difficulty": "Mixed",
            "type": "Mixed",
            "focus": "Balanced",
            "tone": "Neutral",
            "public": False,
            "questions": questions,
        },
    )
    row.last_quiz_id = quiz.id
    row.last_insufficient = False
    row.last_note = f"Built {len(questions)} question(s) from {len(sources)} source(s) using {provider}."
    db.commit()
    db.refresh(row)
    db.refresh(quiz)
    return {
        "ok": True,
        "insufficient": False,
        "message": row.last_note,
        "provider": provider,
        "sources": row.last_sources,
        "schedule": _schedule_json(row, now=now),
        "quiz": quiz_to_dict(quiz),
    }


@router.delete("/imports")
def delete_imported_data(
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "scheduled", limit=30)
    counts = delete_user_scheduled_data(db, user, delete_quizzes=True)
    db.commit()
    return {"ok": True, **counts}


@router.delete("/{schedule_id}")
def delete_scheduled(
    schedule_id: str,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "scheduled", limit=60)
    row = _require_schedule(db, user, schedule_id)
    db.delete(row)  # imported rows cascade via FK
    db.commit()
    return {"ok": True}
