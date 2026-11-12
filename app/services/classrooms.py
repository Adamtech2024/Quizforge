"""Classroom and parent-portal helpers.

Everything here is local and deterministic — no AI key is ever required.
"""

from __future__ import annotations

import math
import re
import secrets
from datetime import date, datetime, timezone
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

MAX_TEXT = 8_000

JOIN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no I/O/0/1 confusion
ATTENDANCE_STATUSES = ("present", "absent", "late", "excused")
ASSIGNMENT_STATUSES = ("assigned", "submitted", "graded", "late", "missing")


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(12)}"


def clean_text(value: Any, limit: int = MAX_TEXT) -> str:
    if value is None:
        return ""
    text = re.sub(r"[ \t]+", " ", str(value)).strip()
    return text[:limit]


def _code(length: int = 6) -> str:
    return "".join(secrets.choice(JOIN_ALPHABET) for _ in range(length))


def new_join_code(db: Session, length: int = 6) -> str:
    for _ in range(8):
        candidate = _code(length)
        if not db.scalar(select(models.Classroom.id).where(models.Classroom.join_code == candidate)):
            return candidate
    return _code(8)


def new_parent_code(db: Session, length: int = 8) -> str:
    for _ in range(8):
        candidate = _code(length)
        if not db.scalar(select(models.ParentInvite.id).where(models.ParentInvite.code == candidate)):
            return candidate
    return _code(10)


def parse_day(raw: Any) -> date | None:
    """Parse ``YYYY-MM-DD`` (with an optional time suffix) into a date."""
    text = clean_text(raw, 40)
    if not text:
        return None
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def day_iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def parse_when(value: Any) -> datetime | None:
    """Parse a date/datetime string; assume UTC when no zone is given."""
    text = clean_text(value, 40).replace("Z", "+00:00")
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def percentage(score: float | None, total: float | None) -> float | None:
    if score is None or total is None or total <= 0:
        return None
    return round(max(0.0, min(100.0, (float(score) / float(total)) * 100.0)), 1)


def grade_letter(percent: float | None) -> str:
    if percent is None:
        return "—"
    if percent >= 97:
        return "A+"
    if percent >= 93:
        return "A"
    if percent >= 90:
        return "A-"
    if percent >= 87:
        return "B+"
    if percent >= 83:
        return "B"
    if percent >= 80:
        return "B-"
    if percent >= 77:
        return "C+"
    if percent >= 73:
        return "C"
    if percent >= 70:
        return "C-"
    if percent >= 67:
        return "D+"
    if percent >= 63:
        return "D"
    if percent >= 60:
        return "D-"
    return "F"


def average(values: Iterable[float]) -> float | None:
    clean = [float(v) for v in values if v is not None and not math.isnan(float(v))]
    if not clean:
        return None
    return round(sum(clean) / len(clean), 1)


def attendance_summary(records: Iterable[models.AttendanceRecord]) -> dict:
    counts = {status: 0 for status in ATTENDANCE_STATUSES}
    for row in records:
        if row.status in counts:
            counts[row.status] += 1
    total = sum(counts.values())
    attended = counts["present"] + counts["late"]
    rate = round((attended / total) * 100.0, 1) if total else None
    return {"counts": counts, "total": total, "rate": rate, "letter": grade_letter(rate)}


def member_name(member: models.ClassroomMember, user: models.User | None = None) -> str:
    if user is not None:
        return user.display_name or user.username
    return member.display_name or f"Student {member.id}"


def member_json(member: models.ClassroomMember, user: models.User | None = None) -> dict:
    return {
        "id": member.id,
        "userId": member.user_id,
        "name": member_name(member, user),
        "username": user.username if user else "",
        "avatarUrl": user.avatar_url if user else "",
        "role": member.role,
        "joinedAt": _iso(member.joined_at),
    }


def assignment_json(row: models.ClassroomAssignment) -> dict:
    return {
        "id": row.id,
        "title": row.title,
        "instructions": row.instructions,
        "quizId": row.quiz_id,
        "due": _iso(row.due_at),
        "points": row.points,
        "createdAt": _iso(row.created_at),
        "updatedAt": _iso(row.updated_at),
    }


def submission_json(row: models.ClassroomSubmission | None) -> dict | None:
    if row is None:
        return None
    return {
        "status": row.status,
        "score": row.score,
        "total": row.total,
        "percentage": row.percentage,
        "feedback": row.feedback,
        "submittedAt": _iso(row.submitted_at),
        "gradedAt": _iso(row.graded_at),
    }


def report_card(
    member: models.ClassroomMember,
    assignments: list[models.ClassroomAssignment],
    submissions: list[models.ClassroomSubmission],
    attendance: list[models.AttendanceRecord],
    user: models.User | None = None,
) -> dict:
    by_assignment = {row.assignment_id: row for row in submissions}
    rows: list[dict] = []
    percentages: list[float] = []
    submitted = 0
    graded = 0

    for assignment in sorted(assignments, key=lambda a: (a.due_at or a.created_at, a.title)):
        work = by_assignment.get(assignment.id)
        if work and work.status in ("submitted", "graded", "late"):
            submitted += 1
        if work and work.status == "graded":
            graded += 1
        if work and work.percentage is not None:
            percentages.append(float(work.percentage))
        rows.append(
            {
                "assignmentId": assignment.id,
                "title": assignment.title,
                "points": assignment.points,
                "due": _iso(assignment.due_at),
                "status": work.status if work else "assigned",
                "score": work.score if work else None,
                "total": work.total if work else None,
                "percentage": work.percentage if work else None,
                "feedback": work.feedback if work else "",
            }
        )

    average_percent = average(percentages)
    return {
        "member": member_json(member, user),
        "assignmentCount": len(assignments),
        "submitted": submitted,
        "graded": graded,
        "average": average_percent,
        "letter": grade_letter(average_percent),
        "attendance": attendance_summary(attendance),
        "rows": rows,
    }


def summarize_attempts(attempts: list[models.Attempt], limit: int = 5) -> dict:
    ordered = sorted(
        attempts,
        key=lambda a: as_utc(a.created_at) or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    percents = [float(a.percentage) for a in attempts if a.percentage is not None]
    return {
        "count": len(attempts),
        "average": average(percents),
        "best": round(max(percents), 1) if percents else None,
        "recent": [
            {
                "quizTitle": row.quiz_title or "Quiz",
                "score": row.score,
                "total": row.total,
                "percentage": row.percentage,
                "mode": row.mode,
                "date": _iso(row.created_at),
            }
            for row in ordered[:limit]
        ],
    }


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes; treat them as UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()
