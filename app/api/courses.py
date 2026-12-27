"""AuTron Academy Architect and Public Courses endpoints.

Two halves:

* ``/api/tools/academy/*`` — anonymous, rate-limited AI helpers that build a
  course outline and expand single lessons, each with a local fallback.
* ``/api/courses/*`` — authoring CRUD for signed-in teachers, plus a public
  catalog and token-based learner enrolment, progress and certificates.
"""

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.api import ai as ai_api
from app.accounts.auth import require_user
from app.db import get_db
from app.deps import optional_user
from app.schemas import (
    AcademyLessonIn,
    CourseCertificateIn,
    CourseEnrollIn,
    CourseGenerateIn,
    CourseIn,
    CourseProgressIn,
)
from app.security import iso
from app.services import academy as academy_service
from app.services.ai import AIUnavailable, generate

log = logging.getLogger("quizforge.courses")
router = APIRouter(prefix="/api/v1", tags=["courses"])

SYSTEM = (
    "You are an experienced curriculum designer and teacher. Teach accurately, "
    "never invent citations or links, and return JSON only."
)


def _new_slug(db: Session) -> str:
    for _ in range(5):
        candidate = secrets.token_urlsafe(9)
        if not db.scalar(select(models.Course.id).where(models.Course.slug == candidate)):
            return candidate
    raise HTTPException(status_code=503, detail="Could not allocate a share link. Try again.")


def _new_token(db: Session) -> str:
    for _ in range(5):
        candidate = secrets.token_urlsafe(16)
        if not db.scalar(
            select(models.CourseEnrollment.id).where(models.CourseEnrollment.token == candidate)
        ):
            return candidate
    raise HTTPException(status_code=503, detail="Could not start your enrolment. Try again.")


def _course_json(row: models.Course, include_modules: bool = True) -> dict:
    modules = row.modules or []
    data = {
        "id": row.id,
        "slug": row.slug,
        "title": row.title,
        "description": row.description,
        "level": row.level,
        "category": row.category,
        "tags": row.tags or [],
        "status": row.status,
        "certificateEnabled": bool(row.certificate_enabled),
        "enrollCount": row.enroll_count,
        "stats": academy_service.course_stats(modules),
        "createdAt": iso(row.created_at),
        "updatedAt": iso(row.updated_at),
        "publishedAt": iso(row.published_at),
    }
    if include_modules:
        data["modules"] = modules
    return data


def _modules_from(data: CourseIn) -> list[dict]:
    return academy_service.normalize_modules([m.model_dump() for m in data.modules])


def _own(db: Session, user: models.User, course_id: str) -> models.Course:
    row = db.scalar(
        select(models.Course).where(
            models.Course.id == course_id, models.Course.owner_id == user.id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Course not found")
    return row


def _enrollment_json(row: models.CourseEnrollment, course: models.Course | None = None) -> dict:
    percent = academy_service.progress_percent(
        (course.modules if course else None) or [], (row.progress or {}).get("done")
    )
    data = {
        "token": row.token,
        "learnerName": row.learner_name,
        "done": (row.progress or {}).get("done") or [],
        "percent": percent,
        "completedAt": iso(row.completed_at),
        "certificateCode": row.certificate_code,
        "createdAt": iso(row.created_at),
    }
    if course is not None:
        data["course"] = {"id": course.id, "slug": course.slug, "title": course.title}
    return data


def _progress_lessons(course: models.Course, lesson_id: str) -> list[str]:
    """Return the course's lesson ids, rejecting a lesson that is not in it."""
    lessons = academy_service.lesson_ids(course.modules or [])
    if lesson_id not in lessons:
        raise HTTPException(status_code=404, detail="That lesson is not part of this course.")
    return lessons


# ─────────────────────────── AI helpers (anonymous) ───────────────────────────


@router.post("/tools/academy/generate")
async def academy_generate(request: Request, data: CourseGenerateIn):
    """Turn a brief into a course outline, with a local fallback."""
    ai_api._check_rate(request, "academy-generate", limit=20)
    brief = academy_service.clean_text(data.brief)
    if len(brief) < 3:
        raise HTTPException(status_code=400, detail="Describe what the course should cover first.")
    level = data.level if data.level in academy_service.LEVELS else "beginner"
    module_count = max(1, min(12, int(data.modules)))
    lessons = max(1, min(10, int(data.lessonsPerModule)))
    category = academy_service.clean_text(data.category)[:60]

    try:
        raw, provider = await generate(
            academy_service.generate_prompt(brief, level, module_count, lessons, category),
            [],
            system=SYSTEM,
            temperature=0.7,
            max_tokens=8192,
        )
        parsed = academy_service.normalize_course(
            academy_service._load_object(raw), fallback_level=level
        )
        if parsed:
            parsed["provider"] = provider
            parsed["category"] = parsed["category"] or category
            parsed["stats"] = academy_service.course_stats(parsed["modules"])
            return parsed
    except AIUnavailable as exc:
        log.info("Academy outline falling back to local: %s", exc)
    except Exception:
        log.exception("Academy outline generation failed; using local starter")

    fallback = academy_service.local_course(brief, level, module_count, lessons, category)
    fallback["stats"] = academy_service.course_stats(fallback["modules"])
    return fallback


@router.post("/tools/academy/lesson")
async def academy_lesson(request: Request, data: AcademyLessonIn):
    """Expand a single lesson into content, key terms and a short quiz."""
    ai_api._check_rate(request, "academy-lesson", limit=40)
    title = academy_service.clean_text(data.title)[:200]
    if len(title) < 2:
        raise HTTPException(status_code=400, detail="Give the lesson a title first.")
    course_title = academy_service.clean_text(data.courseTitle)[:200]
    level = data.level if data.level in academy_service.LEVELS else "beginner"
    objectives = academy_service._clean_list(data.objectives, 12, 300)

    try:
        raw, provider = await generate(
            academy_service.lesson_prompt(title, course_title, level, objectives),
            [],
            system=SYSTEM,
            temperature=0.6,
            max_tokens=8192,
        )
        parsed = academy_service.normalize_lesson_result(academy_service._load_object(raw))
        if parsed:
            parsed["provider"] = provider
            parsed["title"] = title
            return parsed
    except AIUnavailable as exc:
        log.info("Academy lesson falling back to local: %s", exc)
    except Exception:
        log.exception("Academy lesson generation failed; using local draft")

    fallback = academy_service.local_lesson(title, course_title, level, objectives)
    fallback["title"] = title
    return fallback


# ─────────────────────────── public catalog (before /{id}) ───────────────────────────


@router.get("/courses/public")
def list_public_courses(db: Session = Depends(get_db)):
    rows = db.scalars(
        select(models.Course)
        .where(models.Course.status == "published")
        .order_by(models.Course.published_at.desc(), models.Course.updated_at.desc())
        .limit(200)
    ).all()
    return {"courses": [_course_json(row, include_modules=False) for row in rows]}


@router.get("/courses/enrolled")
def list_enrolled(
    user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    """Courses the signed-in learner has joined, newest first."""
    rows = db.scalars(
        select(models.CourseEnrollment)
        .where(models.CourseEnrollment.user_id == user.id)
        .order_by(models.CourseEnrollment.updated_at.desc())
        .limit(200)
    ).all()
    out = []
    for row in rows:
        course = db.get(models.Course, row.course_id)
        if course is not None:
            out.append(_enrollment_json(row, course))
    return {"enrollments": out}


@router.get("/courses/certificate/{code}")
def get_certificate(code: str, db: Session = Depends(get_db)):
    """Public verification of an issued certificate."""
    row = db.scalar(
        select(models.CourseEnrollment).where(models.CourseEnrollment.certificate_code == code)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Certificate not found")
    course = db.get(models.Course, row.course_id)
    if course is None:
        raise HTTPException(status_code=404, detail="Certificate not found")
    return {
        "code": row.certificate_code,
        "learnerName": row.learner_name,
        "course": {"slug": course.slug, "title": course.title, "level": course.level},
        "issuedAt": iso(row.completed_at or row.updated_at),
        "percent": academy_service.progress_percent(
            course.modules or [], (row.progress or {}).get("done")
        ),
    }


@router.get("/courses/public/{slug}")
def get_public_course(slug: str, db: Session = Depends(get_db)):
    row = db.scalar(select(models.Course).where(models.Course.slug == slug))
    if row is None or row.status != "published":
        raise HTTPException(status_code=404, detail="Course not found")
    return _course_json(row)


@router.get("/courses/public/{slug}/progress/{token}")
def get_progress(slug: str, token: str, db: Session = Depends(get_db)):
    """Read one learner's saved progress, so a page reload can resume."""
    row = db.scalar(select(models.Course).where(models.Course.slug == slug))
    if row is None or row.status != "published":
        raise HTTPException(status_code=404, detail="Course not found")
    enrolment = db.scalar(
        select(models.CourseEnrollment).where(models.CourseEnrollment.token == token)
    )
    if enrolment is None or enrolment.course_id != row.id:
        raise HTTPException(status_code=404, detail="Enrolment not found")
    return _enrollment_json(enrolment, row)


@router.post("/courses/public/{slug}/enroll")
def enroll_public(
    slug: str,
    data: CourseEnrollIn,
    user: models.User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    row = db.scalar(select(models.Course).where(models.Course.slug == slug))
    if row is None or row.status != "published":
        raise HTTPException(status_code=404, detail="Course not found")
    name = academy_service.clean_text(data.name)[:80]
    if not name and user is not None:
        name = user.username
    enrolment = models.CourseEnrollment(
        course_id=row.id,
        user_id=user.id if user else None,
        token=_new_token(db),
        learner_name=name,
        progress={"done": []},
    )
    row.enroll_count = (row.enroll_count or 0) + 1
    db.add(enrolment)
    db.commit()
    db.refresh(enrolment)
    payload = _enrollment_json(enrolment, row)
    payload["course"]["title"] = row.title
    return payload


@router.post("/courses/public/{slug}/progress")
def save_progress(
    slug: str,
    data: CourseProgressIn,
    user: models.User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    row = db.scalar(select(models.Course).where(models.Course.slug == slug))
    if row is None or row.status != "published":
        raise HTTPException(status_code=404, detail="Course not found")
    enrolment = db.scalar(
        select(models.CourseEnrollment).where(models.CourseEnrollment.token == data.token)
    )
    if enrolment is None or enrolment.course_id != row.id:
        raise HTTPException(status_code=404, detail="Enrolment not found")
    lessons = _progress_lessons(row, data.lessonId)
    done = [lid for lid in (enrolment.progress or {}).get("done") or [] if lid in lessons]
    if data.done and data.lessonId not in done:
        done.append(data.lessonId)
    elif not data.done and data.lessonId in done:
        done.remove(data.lessonId)
    enrolment.progress = {**(enrolment.progress or {}), "done": done}
    if user is not None and enrolment.user_id is None:
        enrolment.user_id = user.id
    percent = academy_service.progress_percent(row.modules or [], done)
    if percent >= 100 and enrolment.completed_at is None:

        enrolment.completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(enrolment)
    return _enrollment_json(enrolment, row)


@router.post("/courses/public/{slug}/certificate")
def issue_certificate(
    slug: str,
    data: CourseCertificateIn,
    user: models.User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    row = db.scalar(select(models.Course).where(models.Course.slug == slug))
    if row is None or row.status != "published":
        raise HTTPException(status_code=404, detail="Course not found")
    if not row.certificate_enabled:
        raise HTTPException(status_code=400, detail="This course does not issue certificates.")
    enrolment = db.scalar(
        select(models.CourseEnrollment).where(models.CourseEnrollment.token == data.token)
    )
    if enrolment is None or enrolment.course_id != row.id:
        raise HTTPException(status_code=404, detail="Enrolment not found")
    percent = academy_service.progress_percent(
        row.modules or [], (enrolment.progress or {}).get("done")
    )
    if percent < 100:
        raise HTTPException(
            status_code=400, detail="Finish every lesson before requesting a certificate."
        )
    name = academy_service.clean_text(data.name)[:80] or enrolment.learner_name
    if name:
        enrolment.learner_name = name
    if not enrolment.certificate_code:
        enrolment.certificate_code = "QF-" + uuid.uuid4().hex[:12].upper()
    if enrolment.completed_at is None:

        enrolment.completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(enrolment)
    payload = _enrollment_json(enrolment, row)
    payload["learnUrl"] = f"/c/{row.slug}"
    payload["verifyUrl"] = f"/api/v1/courses/certificate/{enrolment.certificate_code}"
    return payload


# ─────────────────────────── owner CRUD ───────────────────────────


@router.get("/courses")
def list_courses(user: models.User = Depends(require_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(models.Course)
        .where(models.Course.owner_id == user.id)
        .order_by(models.Course.updated_at.desc())
        .limit(200)
    ).all()
    return {"courses": [_course_json(row, include_modules=False) for row in rows]}


@router.post("/courses")
def create_course(
    data: CourseIn, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = models.Course(
        id="cr_" + uuid.uuid4().hex[:12],
        owner_id=user.id,
        slug=_new_slug(db),
        title=data.title.strip()[:200],
        description=data.description.strip()[:4_000],
        level=data.level if data.level in academy_service.LEVELS else "beginner",
        category=data.category.strip()[:60],
        tags=academy_service._clean_list(data.tags, 24, 40),
        status="draft",
        modules=_modules_from(data),
        certificate_enabled=bool(data.certificateEnabled),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _course_json(row)


@router.get("/courses/{course_id}")
def get_course(
    course_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = _own(db, user, course_id)
    payload = _course_json(row)
    payload["enrollCount"] = row.enroll_count
    return payload


@router.patch("/courses/{course_id}")
def update_course(
    course_id: str,
    data: CourseIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    row = _own(db, user, course_id)
    row.title = data.title.strip()[:200]
    row.description = data.description.strip()[:4_000]
    row.level = data.level if data.level in academy_service.LEVELS else row.level
    row.category = data.category.strip()[:60]
    row.tags = academy_service._clean_list(data.tags, 24, 40)
    row.modules = _modules_from(data)
    row.certificate_enabled = bool(data.certificateEnabled)
    db.commit()
    db.refresh(row)
    return _course_json(row)


@router.delete("/courses/{course_id}")
def delete_course(
    course_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = _own(db, user, course_id)
    db.delete(row)
    db.commit()
    return {"ok": True}


@router.post("/courses/{course_id}/publish")
def publish_course(
    course_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):

    row = _own(db, user, course_id)
    if not academy_service.lesson_ids(row.modules or []):
        raise HTTPException(status_code=400, detail="Add at least one lesson before publishing.")
    row.status = "published"
    row.published_at = row.published_at or datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    payload = _course_json(row)
    payload["learnUrl"] = f"/c/{row.slug}"
    return payload


@router.post("/courses/{course_id}/unpublish")
def unpublish_course(
    course_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = _own(db, user, course_id)
    row.status = "draft"
    db.commit()
    db.refresh(row)
    return _course_json(row)


@router.get("/courses/{course_id}/roster")
def course_roster(
    course_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = _own(db, user, course_id)
    rows = db.scalars(
        select(models.CourseEnrollment)
        .where(models.CourseEnrollment.course_id == row.id)
        .order_by(models.CourseEnrollment.updated_at.desc())
        .limit(500)
    ).all()
    learners = [_enrollment_json(r, row) for r in rows]
    completed = sum(1 for l in learners if l["percent"] >= 100)
    return {
        "course": {"id": row.id, "title": row.title, "slug": row.slug},
        "total": len(learners),
        "completed": completed,
        "learners": learners,
    }
