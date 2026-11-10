"""Legacy file-store migration tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from sqlalchemy import select

from app import models
from app.db import SessionLocal
from app.migrate import migrate_legacy
from app.security import verify_password


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _legacy_tree(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    salt = "0123456789abcdef"
    password = "legacy-pass"
    _write(data / "admins.json", ["Legacy_User"])
    _write(
        data / "Legacy_User" / "account.json",
        {
            "username": "Legacy_User",
            "displayName": "Legacy User",
            "email": "legacy@example.com",
            "passwordHash": hashlib.sha256((password + salt).encode()).hexdigest(),
            "salt": salt,
            "joinedAt": 1_700_000_000_000,
        },
    )
    _write(
        data / "Legacy_User" / "storage.json",
        {
            "quizzes": [
                {
                    "id": "qf3_legacy_quiz",
                    "title": "Legacy quiz",
                    "category": "History",
                    "public": True,
                    "plays": 12,
                    "createdAt": 1_700_000_000_000,
                    "updatedAt": 1_700_000_100_000,
                    "questions": [
                        {
                            "q": "Old question?",
                            "options": ["A", "B", "C", "D"],
                            "correct": 2,
                            "type": "mcq",
                        }
                    ],
                }
            ],
            "attempts": [
                {
                    "quizId": "qf3_legacy_quiz",
                    "quizTitle": "Legacy quiz",
                    "score": 1,
                    "total": 1,
                    "percentage": 100,
                    "mode": "test",
                    "date": 1_700_000_200_000,
                    "elapsed": 30,
                }
            ],
            "likes": ["qf3_legacy_quiz"],
            "activity": [
                {"type": "play", "text": 'Played <strong>"Legacy quiz"</strong>', "ts": 1_700_000_200_000}
            ],
            "scores": [100],
            "progress": [],
        },
    )
    return data


def test_migration_imports_and_is_idempotent(clean_db, tmp_path):
    data = _legacy_tree(tmp_path)

    first = migrate_legacy(data)
    assert first["users_created"] == 1
    assert first["quizzes"] == 1
    assert first["attempts"] == 1
    assert first["likes"] == 1
    assert first["activity"] == 1

    db = SessionLocal()
    try:
        user = db.scalar(select(models.User).where(models.User.username == "legacy_user"))
        assert user is not None
        assert user.is_admin is True
        assert user.email == "legacy@example.com"
        assert verify_password(user.password_hash, "legacy-pass") is True

        quiz = db.get(models.Quiz, "qf3_legacy_quiz")
        assert quiz is not None
        assert quiz.plays == 12
        assert quiz.likes_count == 1
        assert quiz.owner_id == user.id
        assert len(quiz.questions) == 1

        attempts = db.scalars(
            select(models.Attempt).where(models.Attempt.user_id == user.id)
        ).all()
        assert len(attempts) == 1
        assert attempts[0].percentage == 100
        assert attempts[0].duration_ms == 30_000

        activity = db.scalars(
            select(models.Activity).where(models.Activity.user_id == user.id)
        ).all()
        assert len(activity) == 1
        assert "<strong>" in activity[0].message
    finally:
        db.close()

    second = migrate_legacy(data)
    assert second["users_created"] == 0
    assert second["users_existing"] == 1
    assert second["attempts"] == 0
    assert second["likes"] == 0
    assert second["activity"] == 0

    db = SessionLocal()
    try:
        assert len(db.scalars(select(models.Quiz)).all()) == 1
        assert len(db.scalars(select(models.Attempt)).all()) == 1
        assert len(db.scalars(select(models.Like)).all()) == 1
        assert len(db.scalars(select(models.Activity)).all()) == 1
    finally:
        db.close()


def test_migration_skips_invalid_users(clean_db, tmp_path):
    data = tmp_path / "data"
    _write(data / "bad name" / "account.json", {"username": "bad name"})
    summary = migrate_legacy(data)
    assert summary["skipped_users"] == 1
    assert summary["users_created"] == 0


def test_migration_missing_directory_is_safe(clean_db, tmp_path):
    summary = migrate_legacy(tmp_path / "missing")
    assert summary["error"] == 1
