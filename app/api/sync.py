"""Local-first sync endpoints, backed by relational tables."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.accounts.auth import require_user
from app.db import get_db
from app.services.quizzes import get_storage, record_attempt, upsert_quiz
from app.services.streaks import merge_streaks

router = APIRouter(prefix="/api/v1", tags=["sync"])


def _ms_to_dt(value: Any) -> datetime:
    try:
        number = int(value)
        if number > 0:
            return datetime.fromtimestamp(number / 1000, tz=timezone.utc)
    except (TypeError, ValueError):
        pass
    return datetime.now(timezone.utc)


@router.post("/sync")
def sync_data(
    data: dict[str, Any] = Body(...),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    claimed = str((data.get("user") or {}).get("username") or "").strip().lower()
    if claimed and claimed != user.username:
        raise HTTPException(status_code=403, detail="Cannot sync another user's data")

    skipped_quizzes = 0
    quizzes = data.get("quizzes")
    if isinstance(quizzes, list):
        for raw in quizzes[:500]:
            if not isinstance(raw, dict):
                continue
            try:
                upsert_quiz(db, user, raw)
            except PermissionError:
                # A quiz the user doesn't own (stale local copy) must not abort
                # the whole sync — attempts/scores/activity still deserve to land.
                skipped_quizzes += 1

    skipped_attempts = 0
    attempts = data.get("attempts")
    if isinstance(attempts, list):
        for raw in attempts[-500:]:
            if isinstance(raw, dict):
                try:
                    record_attempt(db, user, raw)
                except PermissionError:
                    skipped_attempts += 1

    storage = get_storage(db, user)
    blob = dict(storage.data or {})

    scores = data.get("scores")
    if isinstance(scores, list):
        cleaned: list[float] = []
        for value in scores[-500:]:
            try:
                cleaned.append(round(float(value), 2))
            except (TypeError, ValueError):
                continue
        blob["scores"] = (list(blob.get("scores") or []) + cleaned)[-200:]

    progress = data.get("progress")
    if isinstance(progress, list):
        blob["progress"] = (list(blob.get("progress") or []) + progress)[-100:]

    streak = data.get("streak")
    if isinstance(streak, dict):
        merged_streak = merge_streaks(blob.get("streak"), streak)
        if merged_streak is not None:
            blob["streak"] = merged_streak

    storage.data = blob

    activity = data.get("activity")
    if isinstance(activity, list):
        for raw in activity[-100:]:
            if not isinstance(raw, dict):
                continue
            message = str(raw.get("text") or "").strip()[:300]
            if not message:
                continue
            when = _ms_to_dt(raw.get("ts"))
            exists = db.scalar(
                select(models.Activity.id).where(
                    models.Activity.user_id == user.id,
                    models.Activity.message == message,
                    models.Activity.created_at == when,
                )
            )
            if exists is None:
                db.add(
                    models.Activity(
                        user_id=user.id,
                        kind=str(raw.get("type") or "event")[:40],
                        message=message,
                        created_at=when,
                    )
                )

    db.commit()
    return {
        "status": "ok",
        "skippedQuizzes": skipped_quizzes,
        "skippedAttempts": skipped_attempts,
        # Return the canonical merged copy so a device that was behind catches
        # up immediately instead of waiting for the next profile refresh.
        "streak": blob.get("streak"),
    }


@router.post("/sync/attempts")
def sync_attempts(
    data: dict[str, Any] = Body(...),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    claimed = str(data.get("username") or "").strip().lower()
    if claimed and claimed != user.username:
        raise HTTPException(status_code=403, detail="Cannot sync another user's attempts")

    incoming = data.get("attempts")
    count = 0
    skipped = 0
    if isinstance(incoming, list):
        for raw in incoming[-200:]:
            if isinstance(raw, dict):
                try:
                    record_attempt(db, user, raw)
                    count += 1
                except PermissionError:
                    skipped += 1
    db.commit()
    return {"status": "ok", "count": count, "skipped": skipped}
