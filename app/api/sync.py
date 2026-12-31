"""Local-first sync endpoints, backed by relational tables."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.accounts.auth import require_user
from app.db import get_db
from app.services.quizzes import get_storage, record_attempt, upsert_quiz
from app.services.rate_limit import check_rate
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


SYNC_KV_BLOCKED = {
    "qf3_token",
    "qf3_user",
    "qf3_kv_meta",
    "qf3_live_tokens",
    "qf_offline_queue",
    "qf3_quizzes",
    "qf3_attempts",
    "qf3_scores",
    "qf3_activity",
    "qf3_progress",
    "qf3_likes",
}
SYNC_KV_MAX_KEYS = 600
SYNC_KV_MAX_VALUE_BYTES = 2_000_000
SYNC_KV_MAX_TOTAL_BYTES = 8_000_000


def _sanitize_kv(raw_kv: Any) -> dict[str, dict[str, Any]]:
    """Keep only app-prefixed string values with millisecond timestamps.

    Entries are stored as ``{"v": "<raw localStorage string>", "ts": <ms>}``.
    ``v: None`` is a tombstone so deleting a note/streak on one device does
    not get resurrected by another device's stale copy.
    """
    if not isinstance(raw_kv, dict):
        return {}
    cleaned: dict[str, dict[str, Any]] = {}
    total_bytes = 0
    for key, entry in list(raw_kv.items())[:SYNC_KV_MAX_KEYS]:
        if not isinstance(key, str) or len(key) > 120:
            continue
        if not (key.startswith("qf3_") or key.startswith("qf_")):
            continue
        if key in SYNC_KV_BLOCKED:
            continue
        if isinstance(entry, dict):
            value = entry.get("v")
            try:
                ts = int(entry.get("ts") or 0)
            except (TypeError, ValueError):
                ts = 0
        else:
            value = entry
            ts = 0
        size = len(key.encode("utf-8"))
        if value is not None:
            if not isinstance(value, str):
                continue
            size += len(value.encode("utf-8"))
            if size > SYNC_KV_MAX_VALUE_BYTES:
                continue
        total_bytes += size
        if total_bytes > SYNC_KV_MAX_TOTAL_BYTES:
            raise ValueError("Sync payload is too large")
        cleaned[key] = {"v": value, "ts": max(ts, 0)}
    return cleaned


@router.post("/sync")
def sync_data(
    request: Request,
    data: dict[str, Any] = Body(...),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "sync", limit=120, window=60, identifier=str(user.id))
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
            except (ValueError, TypeError):
                skipped_quizzes += 1

    skipped_attempts = 0
    attempts = data.get("attempts")
    if isinstance(attempts, list):
        for raw in attempts[-500:]:
            if isinstance(raw, dict):
                try:
                    record_attempt(db, user, raw)
                except (PermissionError, ValueError, TypeError):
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
    likes = data.get("likes")
    if isinstance(likes, list):
        cleaned_likes = []
        for value in likes[-500:]:
            if isinstance(value, str) and value.strip():
                cleaned_likes.append(value.strip()[:120])
        if cleaned_likes:
            existing_likes = [x for x in (blob.get("likes") or []) if isinstance(x, str)]
            blob["likes"] = list(dict.fromkeys(existing_likes + cleaned_likes))[-500:]

    try:
        incoming_kv = _sanitize_kv(data.get("kv"))
    except ValueError:
        raise HTTPException(status_code=413, detail="Sync payload is too large")
    if incoming_kv:
        existing_kv = blob.get("kv")
        merged_kv = dict(existing_kv) if isinstance(existing_kv, dict) else {}
        for key, entry in incoming_kv.items():
            previous = merged_kv.get(key)
            previous_ts = 0
            if isinstance(previous, dict):
                try:
                    previous_ts = int(previous.get("ts") or 0)
                except (TypeError, ValueError):
                    previous_ts = 0
            if not isinstance(previous, dict) or entry["ts"] >= previous_ts:
                merged_kv[key] = entry
        blob["kv"] = merged_kv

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
    request: Request,
    data: dict[str, Any] = Body(...),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "sync_attempts", limit=120, window=60, identifier=str(user.id))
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
                except (PermissionError, ValueError, TypeError):
                    skipped += 1
    db.commit()
    return {"status": "ok", "count": count, "skipped": skipped}
