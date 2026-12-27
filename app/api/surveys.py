"""Survey & Questions endpoints: build, publish, collect responses, analyse."""

from __future__ import annotations

import logging
import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.api import ai as ai_api
from app.accounts.auth import require_user
from app.db import get_db
from app.deps import optional_user
from app.schemas import SurveyGenerateIn, SurveyIn, SurveyRespondIn
from app.security import iso
from app.services import surveys as survey_service
from app.services.ai import AIUnavailable, generate

log = logging.getLogger("quizforge.surveys")
router = APIRouter(prefix="/api/v1", tags=["surveys"])

SYSTEM = "You design clear, unbiased surveys. Never invent facts. Return JSON only."


def _new_slug(db: Session) -> str:
    for _ in range(5):
        candidate = secrets.token_urlsafe(9)
        if not db.scalar(select(models.Survey.id).where(models.Survey.slug == candidate)):
            return candidate
    raise HTTPException(status_code=503, detail="Could not allocate a share link. Try again.")


def _survey_json(row: models.Survey, include_questions: bool = True) -> dict:
    data = {
        "id": row.id,
        "slug": row.slug,
        "title": row.title,
        "description": row.description,
        "status": row.status,
        "anonymous": row.anonymous,
        "questionCount": len(row.questions or []),
        "createdAt": iso(row.created_at),
        "updatedAt": iso(row.updated_at),
    }
    if include_questions:
        data["questions"] = row.questions or []
    return data


def _own(db: Session, user: models.User, survey_id: str) -> models.Survey:
    row = db.scalar(
        select(models.Survey).where(
            models.Survey.id == survey_id, models.Survey.owner_id == user.id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Survey not found")
    return row


def _questions_from(data: SurveyIn) -> list[dict]:
    return survey_service.normalize_questions([q.model_dump() for q in data.questions])


# ─────────────────────────── AI suggestions ───────────────────────────


@router.post("/tools/surveys/generate")
async def surveys_generate(request: Request, data: SurveyGenerateIn):
    """Suggest a starting survey from a brief, with a local fallback."""
    ai_api._check_rate(request, "survey-gen", limit=20)
    brief = survey_service.clean_text(data.brief)
    if len(brief) < 2:
        raise HTTPException(status_code=400, detail="Describe what you want to ask about first.")
    count = max(1, min(survey_service.MAX_QUESTIONS, int(data.count)))
    kinds = [k for k in data.kinds if k in survey_service.QUESTION_TYPES]

    try:
        raw, provider = await generate(
            survey_service.generate_prompt(brief, count, kinds),
            [],
            system=SYSTEM,
            temperature=0.6,
            max_tokens=4096,
        )
        parsed = survey_service.parse_generated(raw, count)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Survey generation falling back to local: %s", exc)
    except Exception:
        log.exception("Survey generation failed; using local starter")

    return survey_service.local_generate(brief, count, kinds)


# ─────────────────────────── public (declare before /{id}) ───────────────────────────


@router.get("/surveys/public/{slug}")
def get_public_survey(slug: str, db: Session = Depends(get_db)):
    row = db.scalar(select(models.Survey).where(models.Survey.slug == slug))
    if row is None or row.status == "draft":
        raise HTTPException(status_code=404, detail="Survey not found")
    payload = _survey_json(row)
    payload["status"] = row.status
    return payload


@router.post("/surveys/public/{slug}/respond")
def respond_public(
    slug: str,
    data: SurveyRespondIn,
    request: Request,
    db: Session = Depends(get_db),
    user: models.User | None = Depends(optional_user),
):
    ai_api._check_rate(request, "survey-respond", limit=60)
    row = db.scalar(select(models.Survey).where(models.Survey.slug == slug))
    if row is None:
        raise HTTPException(status_code=404, detail="Survey not found")
    if row.status != "open":
        raise HTTPException(status_code=400, detail="This survey is not accepting responses.")
    clean, errors = survey_service.clean_answers(row.questions or [], data.answers)
    if errors:
        raise HTTPException(status_code=400, detail=" ".join(errors[:3]))
    response = models.SurveyResponse(
        survey_id=row.id,
        respondent_id=user.id if (user and not row.anonymous) else None,
        answers=clean,
    )
    db.add(response)
    db.commit()
    return {"ok": True, "answered": len(clean)}


# ─────────────────────────── owner CRUD ───────────────────────────


@router.get("/surveys")
def list_surveys(user: models.User = Depends(require_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(models.Survey)
        .where(models.Survey.owner_id == user.id)
        .order_by(models.Survey.updated_at.desc())
        .limit(200)
    ).all()
    return {"surveys": [_survey_json(row, include_questions=False) for row in rows]}


@router.post("/surveys")
def create_survey(
    data: SurveyIn, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = models.Survey(
        id="sv_" + uuid.uuid4().hex[:12],
        owner_id=user.id,
        slug=_new_slug(db),
        title=data.title.strip()[:200],
        description=data.description.strip()[:2_000],
        status="draft",
        questions=_questions_from(data),
        anonymous=bool(data.anonymous),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _survey_json(row)


@router.get("/surveys/{survey_id}")
def get_survey(
    survey_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = _own(db, user, survey_id)
    payload = _survey_json(row)
    payload["responseCount"] = len(row.responses)
    return payload


@router.patch("/surveys/{survey_id}")
def update_survey(
    survey_id: str,
    data: SurveyIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    row = _own(db, user, survey_id)
    row.title = data.title.strip()[:200]
    row.description = data.description.strip()[:2_000]
    row.questions = _questions_from(data)
    row.anonymous = bool(data.anonymous)
    db.commit()
    db.refresh(row)
    return _survey_json(row)


@router.delete("/surveys/{survey_id}")
def delete_survey(
    survey_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = _own(db, user, survey_id)
    db.delete(row)
    db.commit()
    return {"ok": True}


@router.post("/surveys/{survey_id}/publish")
def publish_survey(
    survey_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = _own(db, user, survey_id)
    if not row.questions:
        raise HTTPException(status_code=400, detail="Add at least one question before publishing.")
    row.status = "open"
    db.commit()
    db.refresh(row)
    payload = _survey_json(row)
    payload["respondUrl"] = f"/s/{row.slug}"
    return payload


@router.post("/surveys/{survey_id}/close")
def close_survey(
    survey_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = _own(db, user, survey_id)
    row.status = "closed"
    db.commit()
    db.refresh(row)
    return _survey_json(row)


@router.get("/surveys/{survey_id}/results")
def survey_results(
    survey_id: str, user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    row = _own(db, user, survey_id)
    rows = db.scalars(
        select(models.SurveyResponse)
        .where(models.SurveyResponse.survey_id == row.id)
        .order_by(models.SurveyResponse.created_at.desc())
    ).all()
    answer_rows = [r.answers or {} for r in rows]
    stats = survey_service.aggregate(row.questions or [], answer_rows)
    stats["survey"] = {"id": row.id, "title": row.title, "status": row.status, "slug": row.slug}
    return stats


@router.post("/surveys/{survey_id}/questions/{question_id}/summarize")
async def summarize_answers(
    survey_id: str,
    question_id: str,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "survey-summary", limit=20)
    row = _own(db, user, survey_id)
    question = next((q for q in (row.questions or []) if q.get("id") == question_id), None)
    if question is None:
        raise HTTPException(status_code=404, detail="Question not found")
    if question.get("type") not in {"short", "long"}:
        raise HTTPException(status_code=400, detail="Only written answers can be summarised.")
    rows = db.scalars(
        select(models.SurveyResponse).where(models.SurveyResponse.survey_id == row.id)
    ).all()
    texts = [str((r.answers or {}).get(question_id) or "").strip() for r in rows]
    texts = [t for t in texts if t]
    if not texts:
        raise HTTPException(status_code=400, detail="There are no written answers yet.")

    try:
        raw, provider = await generate(
            survey_service.summarize_prompt(question["prompt"], texts),
            [],
            system=SYSTEM,
            temperature=0.3,
            max_tokens=2048,
        )
        parsed = survey_service.parse_summary(raw)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Survey summary falling back to local: %s", exc)
    except Exception:
        log.exception("Survey summary failed; using local keywords")

    return survey_service.local_summarize(question["prompt"], texts)
