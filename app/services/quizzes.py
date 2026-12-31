"""Quiz/question serialization and compatibility upserts for the local-first UI."""

from __future__ import annotations

import hashlib
import json
import random
import string
from urllib.parse import urlparse
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import models
from app.services.streaks import normalize_streak


def _ms(value: datetime | None) -> int | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp() * 1000)


def _dt_from_ms(value: Any) -> datetime | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    return datetime.fromtimestamp(number / 1000, tz=timezone.utc)


def new_id(prefix: str = "qf3") -> str:
    suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
    return f"{prefix}_{int(datetime.now(timezone.utc).timestamp() * 1000)}_{suffix}"


def question_to_dict(question: models.Question) -> dict[str, Any]:
    correct = question.correct
    if question.qtype == "multiselect" and isinstance(correct, list):
        correct = ",".join(str(int(x)) for x in correct)
    return {
        "q": question.prompt,
        "options": list(question.options or []),
        "correct": correct if correct is not None else 0,
        "explanation": question.explanation or "",
        "type": question.qtype or "mcq",
        "image": question.image or "",
    }


def quiz_to_dict(quiz: models.Quiz, include_questions: bool = True) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": quiz.id,
        "title": quiz.title,
        "desc": quiz.description or "",
        "category": quiz.category or "General",
        "tags": list(quiz.tags or []),
        "difficulty": quiz.difficulty or "Mixed",
        "type": quiz.quiz_type or "Mixed",
        "focus": quiz.focus or "Balanced",
        "tone": quiz.tone or "Neutral",
        "author": quiz.owner.username if quiz.owner else "",
        "public": bool(quiz.is_public),
        "featured": bool(quiz.is_featured),
        "plays": int(quiz.plays or 0),
        "likes": int(quiz.likes_count or 0),
        "cover": quiz.cover or "",
        "shareSlug": quiz.share_slug or quiz.id,
        "createdAt": _ms(quiz.created_at),
        "updatedAt": _ms(quiz.updated_at),
    }
    if include_questions:
        payload["questions"] = [question_to_dict(q) for q in quiz.questions]
    return payload


def _safe_media_url(raw: Any) -> str:
    """Allow only http(s) URLs or leading-slash local paths for cover/image."""
    value = str(raw or "").strip()
    if not value:
        return ""
    if value.startswith("/") and not value.startswith("//"):
        return value[:500]
    try:
        parsed = urlparse(value)
    except Exception:
        return ""
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return value[:500]
    return ""


def _clean_tags(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for tag in raw:
        value = str(tag or "").strip()[:40]
        if value and value not in out:
            out.append(value)
    return out[:20]


def _unique_slug(db: Session, wanted: str, quiz_id: str) -> str:
    slug = (wanted or quiz_id).strip()[:80] or quiz_id
    existing = db.scalar(select(models.Quiz).where(models.Quiz.share_slug == slug))
    if existing is None or existing.id == quiz_id:
        return slug
    return f"{slug[:70]}-{''.join(random.choices(string.ascii_lowercase + string.digits, k=5))}"


def upsert_quiz(db: Session, user: models.User, data: dict[str, Any]) -> models.Quiz:
    quiz_id = str(data.get("id") or "").strip()[:80] or new_id()
    quiz = db.get(models.Quiz, quiz_id)

    if quiz is not None and quiz.owner_id != user.id and not user.is_admin:
        raise PermissionError("You cannot modify this quiz")

    is_new = quiz is None
    if is_new:
        quiz = models.Quiz(id=quiz_id, owner_id=user.id)
        db.add(quiz)

    quiz.title = str(data.get("title") or "Untitled Quiz").strip()[:200]
    quiz.description = str(data.get("desc") or data.get("description") or "")[:20_000]
    quiz.category = str(data.get("category") or "General").strip()[:40]
    quiz.tags = _clean_tags(data.get("tags"))
    quiz.difficulty = str(data.get("difficulty") or "Mixed")[:20]
    quiz.quiz_type = str(data.get("type") or "Mixed")[:20]
    quiz.focus = str(data.get("focus") or "Balanced")[:30]
    quiz.tone = str(data.get("tone") or "Neutral")[:30]
    quiz.cover = _safe_media_url(data.get("cover"))
    if "public" in data:
        quiz.is_public = bool(data.get("public"))
    elif is_new:
        # Private by default; never publish a quiz just because the field was omitted.
        quiz.is_public = False
    requested_slug = str(data.get("shareSlug") or "").strip()
    if requested_slug:
        quiz.share_slug = _unique_slug(db, requested_slug, quiz_id)
    elif quiz.share_slug:
        pass  # keep an existing share link stable
    else:
        quiz.share_slug = _unique_slug(db, quiz_id, quiz_id)

    created = _dt_from_ms(data.get("createdAt"))
    updated = _dt_from_ms(data.get("updatedAt"))
    if created:
        quiz.created_at = created
    if updated:
        quiz.updated_at = updated

    # Counters only move forward; clients must not be able to reset them.
    try:
        quiz.plays = max(int(quiz.plays or 0), int(data.get("plays") or 0))
    except (TypeError, ValueError):
        pass
    try:
        quiz.likes_count = max(int(quiz.likes_count or 0), int(data.get("likes") or 0))
    except (TypeError, ValueError):
        pass

    incoming_questions = data.get("questions")
    if isinstance(incoming_questions, list):
        quiz.questions.clear()
        for position, raw in enumerate(incoming_questions):
            if not isinstance(raw, dict):
                continue
            prompt = str(raw.get("q") or raw.get("question") or "").strip()
            if not prompt:
                continue
            qtype = str(raw.get("type") or "mcq").lower()
            if qtype not in {"mcq", "tf", "fill", "multiselect", "short", "long", "numeric", "cloze", "ordering", "matching"}:
                qtype = "mcq"
            options = raw.get("options") if isinstance(raw.get("options"), list) else []
            correct = raw.get("correct", 0)
            if qtype == "multiselect" and isinstance(correct, str):
                try:
                    correct = [int(x) for x in correct.split(",") if x.strip().isdigit()]
                except ValueError:
                    correct = []
            quiz.questions.append(
                models.Question(
                    position=position,
                    qtype=qtype,
                    prompt=prompt[:10_000],
                    options=[str(o)[:2_000] for o in options][:30],
                    correct=correct,
                    explanation=str(raw.get("explanation") or "")[:5_000],
                    image=_safe_media_url(raw.get("image")),
                )
            )

    db.flush()
    return quiz


def record_attempt(db: Session, user: models.User, data: dict[str, Any]) -> models.Attempt:
    attempt_id = str(data.get("id") or "").strip()[:80]
    if not attempt_id:
        # Stable deterministic id so re-syncing local attempts that predate ids
        # updates/returns the same row instead of creating duplicates.
        seed = "|".join(
            [
                str(user.id),
                str(data.get("quizId") or data.get("quiz_id") or ""),
                str(data.get("date") or data.get("createdAt") or ""),
                str(data.get("score") or ""),
                str(data.get("total") or ""),
                str(data.get("mode") or ""),
                json.dumps(data.get("answers") or [], sort_keys=True, default=str)[:2000],
            ]
        )
        attempt_id = "att_sync_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:24]
    existing = db.get(models.Attempt, attempt_id)
    if existing is not None:
        if existing.user_id != user.id and not user.is_admin:
            raise PermissionError("You cannot modify this attempt")
        return existing

    quiz_id = str(data.get("quizId") or data.get("quiz_id") or "").strip() or None
    quiz = db.get(models.Quiz, quiz_id) if quiz_id else None
    if quiz is not None:
        quiz_id = quiz.id
    else:
        quiz_id = None

    def _safe_int(value: Any, default: int = 0) -> int:
        if value is None or value == "":
            return default
        if isinstance(value, bool):
            raise ValueError("Invalid numeric field")
        try:
            return int(value)
        except (TypeError, ValueError):
            raise ValueError("Invalid numeric field")

    total = _safe_int(data.get("total"))
    score = _safe_int(data.get("score"))
    duration_ms = _safe_int(data.get("duration") or data.get("durationMs") or 0)
    percentage = data.get("percentage")
    try:
        percentage = float(percentage) if percentage is not None else (round(score / total * 100, 2) if total else 0.0)
    except (TypeError, ValueError):
        percentage = 0.0

    attempt = models.Attempt(
        id=attempt_id,
        user_id=user.id,
        quiz_id=quiz_id,
        quiz_title=str(data.get("quizTitle") or (quiz.title if quiz else ""))[:200],
        mode=str(data.get("mode") or "study")[:30],
        score=score,
        total=total,
        percentage=percentage,
        duration_ms=duration_ms,
        answers=data.get("answers") if isinstance(data.get("answers"), list) else [],
    )
    created = _dt_from_ms(data.get("date") or data.get("createdAt"))
    if created:
        attempt.created_at = created
    db.add(attempt)
    # Play counts are incremented exactly once by POST /quizzes/{id}/play.
    # Attempts must not add another increment (that double-counted every play).
    db.flush()
    return attempt


def attempt_to_dict(attempt: models.Attempt) -> dict[str, Any]:
    return {
        "id": attempt.id,
        "quizId": attempt.quiz_id or "",
        "quizTitle": attempt.quiz_title or "",
        "mode": attempt.mode or "study",
        "score": attempt.score,
        "total": attempt.total,
        "percentage": attempt.percentage,
        "duration": attempt.duration_ms,
        "answers": list(attempt.answers or []),
        "date": _ms(attempt.created_at),
    }


def activity_to_dict(activity: models.Activity) -> dict[str, Any]:
    return {
        "type": activity.kind,
        "text": activity.message,
        "ts": _ms(activity.created_at),
    }


def get_storage(db: Session, user: models.User) -> models.UserStorage:
    if user.storage is None:
        user.storage = models.UserStorage(user_id=user.id, data={})
        db.add(user.storage)
        db.flush()
    return user.storage


def user_payload(db: Session, user: models.User, include_private: bool) -> dict[str, Any]:
    storage = (user.storage.data or {}) if user.storage else {}
    quiz_stmt = (
        select(models.Quiz)
        .options(selectinload(models.Quiz.owner), selectinload(models.Quiz.questions))
        .where(models.Quiz.owner_id == user.id)
        .order_by(models.Quiz.updated_at.desc())
    )
    if not include_private:
        quiz_stmt = quiz_stmt.where(models.Quiz.is_public.is_(True))
    quizzes = [quiz_to_dict(q) for q in db.scalars(quiz_stmt).all()]

    liked_ids = [
        row[0]
        for row in db.execute(select(models.Like.quiz_id).where(models.Like.user_id == user.id)).all()
    ]
    if include_private:
        stored_likes = [x for x in (storage.get("likes") or []) if isinstance(x, str)]
        liked_ids = list(dict.fromkeys(liked_ids + stored_likes))

    payload: dict[str, Any] = {
        "user": {
            "username": user.username,
            "displayName": user.display_name or user.username,
            "avatarUrl": user.avatar_url or "",
            "isAdmin": bool(user.is_admin),
            "bio": user.bio or "",
            "joinedAt": _ms(user.created_at),
        },
        "storage": {
            "quizzes": quizzes,
            "progress": storage.get("progress", []) if include_private else [],
            "likes": liked_ids,
            "activity": [],
            "attempts": [],
            "scores": storage.get("scores", []) if include_private else [],
            # Extra local-first app state (streak, notes, SRS, mind maps, ...).
            # Synced through the same UserStorage JSON blob; never exposed on
            # public profiles because it can contain private study material.
            "kv": storage.get("kv", {}) if include_private else {},
        },
    }
    if include_private:
        payload["user"]["email"] = user.email or ""
        attempts = list(
            reversed(
                db.scalars(
                    select(models.Attempt)
                    .where(models.Attempt.user_id == user.id)
                    .order_by(models.Attempt.created_at.desc())
                    .limit(200)
                ).all()
            )
        )
        activities = list(
            reversed(
                db.scalars(
                    select(models.Activity)
                    .where(models.Activity.user_id == user.id)
                    .order_by(models.Activity.created_at.desc())
                    .limit(50)
                ).all()
            )
        )
        payload["storage"]["attempts"] = [attempt_to_dict(a) for a in attempts]
        payload["storage"]["activity"] = [activity_to_dict(a) for a in activities]
        # Study streaks are private account data: only the owner (or an admin
        # viewing the private profile) receives them, never anonymous callers.
        streak = normalize_streak(storage.get("streak"))
        if streak is not None:
            payload["storage"]["streak"] = streak
    return payload
