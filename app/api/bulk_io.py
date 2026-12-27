"""Bulk import/export API routes for QuizForge quizzes."""

from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app import models
from app.accounts.auth import get_optional_user, require_user
from app.db import get_db
from app.services import bulk_io
from app.services.rate_limit import check_rate

router = APIRouter(prefix="/api/v1/quizzes", tags=["bulk-io"])

MAX_IMPORT_BYTES = 5 * 1024 * 1024  # 5 MB


def _slug(title: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (title or "quiz").lower()).strip("-")[:50] or "quiz"
    return f"{base}-{uuid.uuid4().hex[:6]}"


def _safe_filename(title: str, ext: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", (title or "quiz").strip()).strip("-")[:60] or "quiz"
    return f"{stem}.{ext}"


def _serialize_quiz(quiz: models.Quiz) -> dict:
    return {
        "id": quiz.id,
        "title": quiz.title,
        "description": quiz.description,
        "category": quiz.category,
        "tags": list(quiz.tags or []),
        "difficulty": quiz.difficulty,
        "questions": [
            {
                "qtype": q.qtype,
                "prompt": q.prompt,
                "options": list(q.options or []),
                "correct": q.correct,
                "explanation": q.explanation,
                "points": q.points,
            }
            for q in quiz.questions
        ],
    }


def _create_imported_quiz(
    db: Session,
    user: models.User,
    title: str,
    category: str,
    tags: list[str],
    questions: list[dict],
) -> models.Quiz:
    quiz_id = f"qz_{uuid.uuid4().hex[:12]}"
    quiz = models.Quiz(
        id=quiz_id,
        owner_id=user.id,
        title=(title or "Imported Quiz").strip()[:200],
        description=f"Imported {len(questions)} questions",
        category=(category or "general").strip().lower()[:40],
        tags=tags[:12],
        is_public=False,
        share_slug=_slug(title),
    )
    db.add(quiz)
    db.flush()
    for pos, q in enumerate(questions[:500]):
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
    db.refresh(quiz)
    return quiz


@router.get("/{quiz_id}/export")
def export_quiz(
    quiz_id: str,
    fmt: str = Query(default="json", alias="format", pattern="^(json|csv|quizlet|anki)$"),
    user: models.User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    quiz = db.scalar(
        select(models.Quiz)
        .options(selectinload(models.Quiz.questions))
        .where(or_(models.Quiz.id == quiz_id, models.Quiz.share_slug == quiz_id))
    )
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found")
    if not quiz.is_public and (user is None or (user.id != quiz.owner_id and not user.is_admin)):
        raise HTTPException(status_code=403, detail="Not allowed to export this quiz")

    data = _serialize_quiz(quiz)
    if fmt == "json":
        body = bulk_io.export_json(data)
        media, ext = "application/json", "json"
    elif fmt == "csv":
        body = bulk_io.export_csv(data)
        media, ext = "text/csv; charset=utf-8", "csv"
    elif fmt == "quizlet":
        body = bulk_io.export_quizlet_tsv(data)
        media, ext = "text/tab-separated-values; charset=utf-8", "quizlet.tsv"
    else:
        body = bulk_io.export_anki_tsv(data)
        media, ext = "text/tab-separated-values; charset=utf-8", "anki.tsv"

    return Response(
        content=body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{_safe_filename(quiz.title, ext)}"'},
    )


@router.post("/import-bulk", status_code=201)
def import_bulk_text(
    request: Request,
    payload: dict = Body(default={}),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Import a quiz from raw JSON, CSV, Quizlet TSV, or Anki TSV text."""
    check_rate(request, "import", limit=40)
    fmt = str(payload.get("format") or "csv").strip().lower()
    text = str(payload.get("text") or "")
    title = str(payload.get("title") or "Imported Quiz").strip()[:200]
    category = str(payload.get("category") or "general").strip()[:40]
    tags = [str(t).strip()[:40] for t in (payload.get("tags") or []) if str(t).strip()][:12]
    if not text.strip():
        raise HTTPException(status_code=400, detail="Paste quiz content to import")

    try:
        if fmt == "json":
            parsed_title, questions, parsed_tags = bulk_io.parse_json_import(text)
            if title == "Imported Quiz" and parsed_title:
                title = parsed_title
            tags = tags or parsed_tags
        elif fmt == "csv":
            questions = bulk_io.parse_csv_import(text)
        elif fmt in ("quizlet", "anki", "tsv"):
            questions = bulk_io.parse_tsv_import(text)
        else:
            raise HTTPException(status_code=400, detail="Unsupported format (use json, csv, quizlet, or anki)")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not parse import: {exc}") from exc

    if not questions:
        raise HTTPException(status_code=400, detail="No valid questions found in input")

    quiz = _create_imported_quiz(db, user, title, category, tags, questions)
    return {"ok": True, "quizId": quiz.id, "title": quiz.title, "imported": len(questions)}


@router.post("/import-file", status_code=201)
async def import_bulk_file(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(default=""),
    category: str = Form(default="general"),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Import a quiz from an uploaded .apkg (Anki), .csv, .json, or .tsv/.txt file."""
    check_rate(request, "import", limit=40)
    raw = await file.read(MAX_IMPORT_BYTES + 1)
    if len(raw) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 5 MB)")
    name = (file.filename or "").lower()
    quiz_title = (title or (file.filename or "Imported Quiz").rsplit(".", 1)[0]).strip()[:200]
    tags: list[str] = []

    try:
        if name.endswith(".apkg"):
            questions = bulk_io.parse_anki_apkg(raw)
        elif name.endswith(".json"):
            parsed_title, questions, tags = bulk_io.parse_json_import(raw.decode("utf-8", errors="replace"))
            if not title and parsed_title:
                quiz_title = parsed_title
        elif name.endswith(".csv"):
            questions = bulk_io.parse_csv_import(raw.decode("utf-8", errors="replace"))
        else:
            questions = bulk_io.parse_tsv_import(raw.decode("utf-8", errors="replace"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not import file: {exc}") from exc

    if not questions:
        raise HTTPException(status_code=400, detail="No valid questions found in file")

    quiz = _create_imported_quiz(db, user, quiz_title, category, tags, questions)
    return {"ok": True, "quizId": quiz.id, "title": quiz.title, "imported": len(questions)}
