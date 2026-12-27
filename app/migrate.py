"""Import the original file-based QuizForge data into SQLite.

Usage:
    python -m app.migrate                 # migrate quizforge-original/data
    python -m app.migrate --data-dir DIR  # custom legacy directory
    python -m app.migrate --dry-run       # parse and report, write nothing

The importer is idempotent: running it twice does not duplicate users,
quizzes, attempts, likes, activity, or reset tokens. Legacy password hashes
are preserved in a format ``app.security.verify_password`` understands and
are upgraded to Argon2/PBKDF2 on the user's next successful sign-in.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.config import settings
from app.db import SessionLocal, init_db
from app.security import hash_token, validate_username
from app.services.quizzes import new_id, upsert_quiz

HTML_OK = re.compile(r"</?(?:strong|b|em|i|br)\s*/?>", re.IGNORECASE)
HTML_TAG = re.compile(r"<[^>]+>")


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text("utf-8"))
    except Exception:
        return default


def _ms(value: Any) -> datetime | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    # Some legacy timestamps are seconds, most are milliseconds.
    if number < 10_000_000_000:
        number *= 1000
    return datetime.fromtimestamp(number / 1000, tz=timezone.utc)


def _legacy_password(account: dict[str, Any]) -> str | None:
    algorithm = str(account.get("hashAlgorithm") or "")
    salt = str(account.get("salt") or "")
    legacy_hash = str(account.get("passwordHash") or "")
    unsalted = str(account.get("password_hash") or "")

    if algorithm == "pbkdf2_sha256" and salt and legacy_hash:
        return f"legacy_pbkdf2$100000${salt}${legacy_hash}"
    if legacy_hash and salt:
        return f"legacy_sha256${salt}${legacy_hash}"
    if unsalted:
        return unsalted
    if legacy_hash:
        return f"legacy_sha256$${legacy_hash}"
    return None


def _clean_activity(text: str) -> str:
    text = str(text or "")[:300]
    placeholders: list[str] = []

    def keep(match: re.Match[str]) -> str:
        placeholders.append(match.group(0))
        return f"\x00{len(placeholders) - 1}\x00"

    text = HTML_OK.sub(keep, text)
    text = HTML_TAG.sub("", text)
    for index, tag in enumerate(placeholders):
        text = text.replace(f"\x00{index}\x00", tag)
    return text.strip()


def _attempt_id(username: str, attempt: dict[str, Any], index: int) -> str:
    seed = "|".join(
        [
            username,
            str(attempt.get("quizId") or ""),
            str(attempt.get("date") or ""),
            str(attempt.get("score") or ""),
            str(attempt.get("total") or ""),
            str(index),
        ]
    )
    return "att_legacy_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:24]


def _migrate_user(
    db: Session,
    directory: Path,
    account: dict[str, Any],
    admins: set[str],
    summary: dict[str, int],
) -> models.User | None:
    raw_name = str(account.get("username") or directory.name)
    try:
        username = validate_username(raw_name)
    except ValueError:
        summary["skipped_users"] += 1
        return None

    email = str(account.get("email") or "").strip().lower() or None
    if email:
        clash = db.scalar(
            select(models.User).where(models.User.email == email, models.User.username != username)
        )
        if clash is not None:
            email = None  # never merge two legacy accounts silently

    user = db.scalar(select(models.User).where(models.User.username == username))
    created = _ms(account.get("joinedAt")) or datetime.fromtimestamp(
        directory.stat().st_mtime, tz=timezone.utc
    )

    if user is None:
        user = models.User(
            username=username,
            email=email,
            display_name=str(account.get("displayName") or username)[:80],
            password_hash=_legacy_password(account),
            email_verified=bool(email),
            is_admin=username in admins or (email in settings.admin_emails if email else False),
            plan="free",
            created_at=created,
            updated_at=created,
        )
        db.add(user)
        db.flush()
        user.storage = models.UserStorage(user_id=user.id, data={})
        db.add(user.storage)
        summary["users_created"] += 1
    else:
        summary["users_existing"] += 1
        if not user.password_hash:
            user.password_hash = _legacy_password(account)
        if email and not user.email:
            user.email = email
        if username in admins:
            user.is_admin = True

    storage = _read_json(directory / "storage.json", {})
    if not isinstance(storage, dict):
        storage = {}

    quizzes = storage.get("quizzes") if isinstance(storage.get("quizzes"), list) else []
    original_plays: dict[str, int] = {}
    for raw in quizzes:
        if not isinstance(raw, dict):
            continue
        quiz_id = str(raw.get("id") or "").strip() or new_id()
        original_plays[quiz_id] = int(raw.get("plays") or 0)
        quiz = upsert_quiz(db, user, raw)
        quiz.legacy_id = quiz.legacy_id or quiz.id
        summary["quizzes"] += 1

    attempts = storage.get("attempts") if isinstance(storage.get("attempts"), list) else []
    for index, raw in enumerate(attempts):
        if not isinstance(raw, dict):
            continue
        attempt_id = _attempt_id(username, raw, index)
        if db.get(models.Attempt, attempt_id) is not None:
            continue
        quiz_id = str(raw.get("quizId") or "").strip()
        quiz = db.get(models.Quiz, quiz_id) if quiz_id else None
        total = int(raw.get("total") or 0)
        score = int(raw.get("score") or 0)
        percentage = raw.get("percentage")
        try:
            percentage = float(percentage) if percentage is not None else (
                round(score / total * 100, 2) if total else 0.0
            )
        except (TypeError, ValueError):
            percentage = 0.0
        db.add(
            models.Attempt(
                id=attempt_id,
                user_id=user.id,
                quiz_id=quiz.id if quiz else None,
                quiz_title=str(raw.get("quizTitle") or (quiz.title if quiz else ""))[:200],
                mode=str(raw.get("mode") or "study")[:30],
                score=score,
                total=total,
                percentage=percentage,
                duration_ms=int(raw.get("duration") or raw.get("elapsed") or 0) * (
                    1000 if raw.get("elapsed") is not None and raw.get("duration") is None else 1
                ),
                answers=raw.get("answers") if isinstance(raw.get("answers"), list) else [],
                created_at=_ms(raw.get("date")) or created,
            )
        )
        summary["attempts"] += 1

    # Restore the original play counters after attempts (which increment them).
    for quiz_id, plays in original_plays.items():
        quiz = db.get(models.Quiz, quiz_id)
        if quiz is not None:
            quiz.plays = plays

    likes = storage.get("likes") if isinstance(storage.get("likes"), list) else []
    for raw in likes:
        quiz_id = str(raw or "").strip()
        if not quiz_id or db.get(models.Quiz, quiz_id) is None:
            continue
        exists = db.scalar(
            select(models.Like.id).where(
                models.Like.user_id == user.id, models.Like.quiz_id == quiz_id
            )
        )
        if exists is None:
            db.add(models.Like(user_id=user.id, quiz_id=quiz_id))
            summary["likes"] += 1

    activities = storage.get("activity") if isinstance(storage.get("activity"), list) else []
    for raw in activities[:1000]:
        if not isinstance(raw, dict):
            continue
        message = _clean_activity(raw.get("text") or "")
        if not message:
            continue
        when = _ms(raw.get("ts")) or created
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
            summary["activity"] += 1

    blob = dict(user.storage.data or {}) if user.storage else {}
    progress = storage.get("progress")
    if isinstance(progress, list):
        blob["progress"] = progress[:200]
    scores = storage.get("scores")
    if isinstance(scores, list):
        cleaned_scores: list[float] = []
        for value in scores[:500]:
            try:
                cleaned_scores.append(round(float(value), 2))
            except (TypeError, ValueError):
                continue
        blob["scores"] = cleaned_scores
    known_storage_keys = {"quizzes", "attempts", "likes", "activity", "progress", "scores"}
    for key, value in storage.items():
        if key not in known_storage_keys and key not in blob:
            blob[key] = value
    if user.storage is None:
        user.storage = models.UserStorage(user_id=user.id, data=blob)
        db.add(user.storage)
    else:
        user.storage.data = blob

    db.flush()
    return user


def _migrate_reset_tokens(db: Session, data_dir: Path, summary: dict[str, int]) -> None:
    tokens = _read_json(data_dir / "reset_tokens.json", {})
    if not isinstance(tokens, dict):
        return
    now = datetime.now(timezone.utc)

    for raw_token, payload in tokens.items():
        if not isinstance(payload, dict):
            continue
        expires = payload.get("expires")
        try:
            expires_at = datetime.fromtimestamp(float(expires), tz=timezone.utc)
        except (TypeError, ValueError):
            continue
        if expires_at <= now:
            summary["reset_tokens_expired"] += 1
            continue

        identity = str(payload.get("identity") or "").strip().lower()
        if not identity:
            continue
        user = db.scalar(
            select(models.User).where(
                (models.User.email == identity) | (models.User.username == identity)
            )
        )
        if user is None:
            continue

        token_hash = hash_token(str(raw_token))
        if db.get(models.PasswordReset, token_hash) is None:
            db.add(
                models.PasswordReset(
                    token_hash=token_hash,
                    user_id=user.id,
                    expires_at=expires_at,
                )
            )
            summary["reset_tokens"] += 1


def migrate_legacy(data_dir: Path | str | None = None, dry_run: bool = False) -> dict[str, int]:
    directory = Path(data_dir) if data_dir else settings.legacy_data_dir
    summary = {
        "users_created": 0,
        "users_existing": 0,
        "skipped_users": 0,
        "quizzes": 0,
        "attempts": 0,
        "likes": 0,
        "activity": 0,
        "reset_tokens": 0,
        "reset_tokens_expired": 0,
    }

    if not directory.exists():
        summary["error"] = 1  # type: ignore[assignment]
        return summary

    admins_raw = _read_json(directory / "admins.json", [])
    admins = {str(name).strip().lower() for name in admins_raw if isinstance(name, str)} if isinstance(admins_raw, list) else set()

    init_db()
    db = SessionLocal()
    try:
        for user_dir in sorted(directory.iterdir()):
            if not user_dir.is_dir() or user_dir.name in {"avatars", "__pycache__"}:
                continue
            account = _read_json(user_dir / "account.json", None)
            if not isinstance(account, dict) or not account:
                continue
            _migrate_user(db, user_dir, account, admins, summary)

        _migrate_reset_tokens(db, directory, summary)

        # Recompute like counters from actual rows.
        for quiz in db.scalars(select(models.Quiz)).all():
            quiz.likes_count = int(
                db.scalar(
                    select(func.count(models.Like.id)).where(models.Like.quiz_id == quiz.id)
                )
                or 0
            )

        if dry_run:
            db.rollback()
        else:
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Import legacy QuizForge data into SQLite")
    parser.add_argument("--data-dir", default=None, help="Legacy data directory")
    parser.add_argument("--dry-run", action="store_true", help="Parse and report without writing")
    args = parser.parse_args()

    summary = migrate_legacy(args.data_dir, dry_run=args.dry_run)
    mode = "DRY RUN — nothing written" if args.dry_run else "committed"
    print(f"QuizForge legacy migration ({mode})")
    for key, value in summary.items():
        print(f"  {key:22s} {value}")


if __name__ == "__main__":
    main()
