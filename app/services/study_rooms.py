"""Study room helpers: codes, presence, timers, and JSON shapes.

Everything is local and deterministic; polling the state endpoint is the only
realtime mechanism, so there is no WebSocket or external dependency.
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models

MAX_TEXT = 40_000
ONLINE_WINDOW_SECONDS = 45
JOIN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no I/O/0/1 confusion


def new_id(prefix: str = "room") -> str:
    return f"{prefix}_{secrets.token_urlsafe(12)}"


def clean_text(value: Any, limit: int = MAX_TEXT) -> str:
    if value is None:
        return ""
    text = re.sub(r"[ \t]+", " ", str(value)).strip()
    return text[:limit]


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def iso(value: datetime | None) -> str | None:
    value = as_utc(value)
    return value.isoformat() if value else None


def _code(length: int = 6) -> str:
    return "".join(secrets.choice(JOIN_ALPHABET) for _ in range(length))


def new_join_code(db: Session, length: int = 6) -> str:
    for _ in range(10):
        candidate = _code(length)
        if not db.scalar(select(models.StudyRoom.id).where(models.StudyRoom.join_code == candidate)):
            return candidate
    return _code(8)


def timer_state(room: models.StudyRoom, now: datetime | None = None) -> dict:
    """Return the live timer as ``{running, remaining, seconds, endsAt}``."""
    now = now or datetime.now(timezone.utc)
    ends = as_utc(room.timer_ends_at)
    if ends is not None:
        remaining = max(0, int((ends - now).total_seconds()))
        return {
            "running": remaining > 0,
            "remaining": remaining,
            "seconds": int(room.timer_seconds or 0),
            "endsAt": iso(ends),
        }
    fallback = room.timer_remaining
    if fallback is None:
        fallback = room.timer_seconds or 0
    return {
        "running": False,
        "remaining": max(0, int(fallback)),
        "seconds": int(room.timer_seconds or 0),
        "endsAt": None,
    }


def _user_name(user: models.User | None) -> str:
    if user is None:
        return "Deleted user"
    return user.display_name or user.username


def member_json(member: models.StudyRoomMember, viewer_id: int | None, now: datetime) -> dict:
    last_seen = as_utc(member.last_seen_at)
    online = bool(last_seen and (now - last_seen).total_seconds() <= ONLINE_WINDOW_SECONDS)
    if viewer_id is not None and member.user_id == viewer_id:
        online = True
    return {
        "id": member.id,
        "userId": member.user_id,
        "name": member.display_name or f"User {member.user_id}",
        "role": member.role,
        "status": member.status,
        "online": online and member.status == "active",
        "isYou": viewer_id is not None and member.user_id == viewer_id,
        "joinedAt": iso(member.joined_at),
        "lastSeenAt": iso(member.last_seen_at),
    }


def message_json(message: models.StudyRoomMessage, author: str = "") -> dict:
    return {
        "id": message.id,
        "kind": message.kind or "chat",
        "body": message.body or "",
        "author": author or "Member",
        "userId": message.user_id,
        "createdAt": iso(message.created_at),
    }


def task_json(
    task: models.StudyRoomTask, viewer_id: int | None, is_host: bool = False
) -> dict:
    return {
        "id": task.id,
        "title": task.title or "",
        "done": bool(task.done),
        "createdBy": task.created_by,
        "doneBy": task.done_by,
        "doneAt": iso(task.done_at),
        "position": task.position,
        "createdAt": iso(task.created_at),
        "canEdit": is_host or (viewer_id is not None and task.created_by == viewer_id),
    }


def room_json(
    db: Session,
    room: models.StudyRoom,
    viewer_id: int | None,
    member: models.StudyRoomMember | None,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    member_count = int(
        db.scalar(
            select(func.count())
            .select_from(models.StudyRoomMember)
            .where(
                models.StudyRoomMember.room_id == room.id,
                models.StudyRoomMember.status == "active",
            )
        )
        or 0
    )
    members = list(
        db.scalars(
            select(models.StudyRoomMember).where(
                models.StudyRoomMember.room_id == room.id,
                models.StudyRoomMember.status == "active",
            )
        ).all()
    )
    online_count = 0
    for row in members:
        last_seen = as_utc(row.last_seen_at)
        if last_seen and (now - last_seen).total_seconds() <= ONLINE_WINDOW_SECONDS:
            online_count += 1
    if viewer_id is not None and any(row.user_id == viewer_id for row in members):
        online_count = max(1, online_count)

    last = db.scalar(
        select(models.StudyRoomMessage)
        .where(models.StudyRoomMessage.room_id == room.id)
        .order_by(models.StudyRoomMessage.id.desc())
        .limit(1)
    )
    notes_user = db.get(models.User, room.notes_updated_by) if room.notes_updated_by else None
    return {
        "id": room.id,
        "name": room.name,
        "topic": room.topic,
        "code": room.join_code,
        "status": room.status,
        "role": member.role if member else ("host" if room.owner_id == viewer_id else "member"),
        "isHost": viewer_id is not None and room.owner_id == viewer_id,
        "notes": room.notes or "",
        "notesUpdatedAt": iso(room.notes_updated_at),
        "notesUpdatedBy": None if notes_user is None else _user_name(notes_user),
        "timer": timer_state(room, now),
        "memberCount": member_count,
        "onlineCount": online_count,
        "lastMessage": None
        if last is None
        else {
            "body": last.body or "",
            "userId": last.user_id,
            "createdAt": iso(last.created_at),
        },
        "createdAt": iso(room.created_at),
        "lastActiveAt": iso(room.last_active_at),
    }


def room_summary(
    db: Session, room: models.StudyRoom, member: models.StudyRoomMember, now: datetime | None = None
) -> dict:
    data = room_json(db, room, member.user_id, member, now)
    data.pop("notes", None)
    return data


def ensure_member(
    db: Session, room: models.StudyRoom, user: models.User
) -> models.StudyRoomMember:
    """Return the active membership, reactivating the owner when needed."""
    member = db.scalar(
        select(models.StudyRoomMember).where(
            models.StudyRoomMember.room_id == room.id,
            models.StudyRoomMember.user_id == user.id,
        )
    )
    if member is None:
        if room.owner_id != user.id:
            raise PermissionError("Join this room first")
        member = models.StudyRoomMember(
            room_id=room.id,
            user_id=user.id,
            role="host",
            display_name=_user_name(user),
            status="active",
        )
        db.add(member)
        db.flush()
        return member
    if member.status != "active":
        if room.owner_id != user.id:
            raise PermissionError("Join this room first")
        member.status = "active"
        member.role = "host"
    if room.owner_id == user.id:
        member.role = "host"
    return member


def touch_room(db: Session, room: models.StudyRoom, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    room.last_active_at = now
