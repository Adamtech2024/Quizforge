"""Study rooms: shared notes, chat, goals, presence, and a group timer.

Signed-in users create or join a room with a short code. Everyone polls the
state endpoint every few seconds; no WebSocket or external service is used.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import models
from app.api import ai as ai_api
from app.accounts.auth import require_user
from app.db import get_db
from app.schemas import (
    StudyRoomIn,
    StudyRoomJoinIn,
    StudyRoomMessageIn,
    StudyRoomNotesIn,
    StudyRoomPatchIn,
    StudyRoomTaskIn,
    StudyRoomTaskPatchIn,
    StudyRoomTimerIn,
)
from app.services import study_rooms as svc
from app.services.study_rooms import new_id

log = logging.getLogger("quizforge.study_rooms")
router = APIRouter(prefix="/api/v1/study-rooms", tags=["study-rooms"])


def _room(db: Session, room_id: str) -> models.StudyRoom:
    row = db.get(models.StudyRoom, room_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Study room not found")
    return row


def _member(
    db: Session, room: models.StudyRoom, user: models.User
) -> models.StudyRoomMember:
    try:
        return svc.ensure_member(db, room, user)
    except PermissionError:
        raise HTTPException(status_code=403, detail="Join this room first")


def _host(room: models.StudyRoom, user: models.User) -> None:
    if room.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Only the room host can do that")


def _state(
    db: Session,
    room: models.StudyRoom,
    user: models.User,
    after_message_id: int = 0,
) -> dict:
    member = _member(db, room, user)
    now = datetime.now(timezone.utc)
    member.last_seen_at = now
    room.last_active_at = now

    if after_message_id > 0:
        messages = list(
            db.scalars(
                select(models.StudyRoomMessage)
                .where(
                    models.StudyRoomMessage.room_id == room.id,
                    models.StudyRoomMessage.id > after_message_id,
                )
                .order_by(models.StudyRoomMessage.id.asc())
                .limit(100)
            ).all()
        )
    else:
        messages = list(
            db.scalars(
                select(models.StudyRoomMessage)
                .where(models.StudyRoomMessage.room_id == room.id)
                .order_by(models.StudyRoomMessage.id.desc())
                .limit(50)
            ).all()
        )
        messages.reverse()

    tasks = list(
        db.scalars(
            select(models.StudyRoomTask)
            .where(models.StudyRoomTask.room_id == room.id)
            .order_by(models.StudyRoomTask.position, models.StudyRoomTask.created_at)
        ).all()
    )
    members = list(
        db.scalars(
            select(models.StudyRoomMember)
            .where(
                models.StudyRoomMember.room_id == room.id,
                models.StudyRoomMember.status == "active",
            )
            .order_by(models.StudyRoomMember.joined_at)
        ).all()
    )
    db.commit()
    author_ids = {row.user_id for row in messages if row.user_id is not None}
    authors = {
        row.id: (row.display_name or row.username)
        for row in db.scalars(
            select(models.User).where(models.User.id.in_(author_ids))
        ).all()
    } if author_ids else {}
    return {
        "room": svc.room_json(db, room, user.id, member, now),
        "members": [svc.member_json(row, user.id, now) for row in members],
        "messages": [svc.message_json(row, authors.get(row.user_id, "")) for row in messages],
        "tasks": [
            svc.task_json(row, user.id, is_host=room.owner_id == user.id) for row in tasks
        ],
        "lastMessageId": messages[-1].id if messages else after_message_id,
        "serverTime": svc.iso(now),
    }


@router.get("")
def list_rooms(
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    member_room_ids = select(models.StudyRoomMember.room_id).where(
        models.StudyRoomMember.user_id == user.id,
        models.StudyRoomMember.status == "active",
    )
    rooms = list(
        db.scalars(
            select(models.StudyRoom)
            .where(
                or_(
                    models.StudyRoom.owner_id == user.id,
                    models.StudyRoom.id.in_(member_room_ids),
                )
            )
            .order_by(models.StudyRoom.last_active_at.desc())
            .limit(60)
        ).all()
    )
    now = datetime.now(timezone.utc)
    out = []
    for room in rooms:
        try:
            member = svc.ensure_member(db, room, user)
        except PermissionError:
            continue
        out.append(svc.room_summary(db, room, member, now))
    db.commit()
    return {"rooms": out}


@router.post("")
def create_room(
    data: StudyRoomIn,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "study-room-create", limit=30)
    name = svc.clean_text(data.name, 160)
    if not name:
        raise HTTPException(status_code=400, detail="Give the room a name")
    room = models.StudyRoom(
        id=new_id("room"),
        owner_id=user.id,
        name=name,
        topic=svc.clean_text(data.topic, 240),
        join_code=svc.new_join_code(db),
        status="open",
        timer_seconds=1500,
    )
    db.add(room)
    db.flush()
    db.add(
        models.StudyRoomMember(
            room_id=room.id,
            user_id=user.id,
            role="host",
            display_name=user.display_name or user.username,
            status="active",
            last_seen_at=datetime.now(timezone.utc),
        )
    )
    db.flush()
    return _state(db, room, user)


@router.post("/join")
def join_room(
    data: StudyRoomJoinIn,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "study-room-join", limit=60)
    code = svc.clean_text(data.code, 20).upper()
    room = db.scalar(select(models.StudyRoom).where(models.StudyRoom.join_code == code))
    if room is None:
        raise HTTPException(status_code=404, detail="No room with that code")
    if room.status != "open":
        raise HTTPException(status_code=400, detail="This room is closed")
    member = db.scalar(
        select(models.StudyRoomMember).where(
            models.StudyRoomMember.room_id == room.id,
            models.StudyRoomMember.user_id == user.id,
        )
    )
    if member is None:
        member = models.StudyRoomMember(
            room_id=room.id,
            user_id=user.id,
            role="member",
            display_name=user.display_name or user.username,
            status="active",
        )
        db.add(member)
    else:
        member.status = "active"
        member.display_name = user.display_name or user.username
        if room.owner_id == user.id:
            member.role = "host"
    room.last_active_at = datetime.now(timezone.utc)
    db.flush()
    return _state(db, room, user)


@router.get("/{room_id}/state")
def room_state(
    room_id: str,
    afterMessageId: int = Query(default=0, ge=0, le=10_000_000),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    room = _room(db, room_id)
    return _state(db, room, user, afterMessageId)


@router.patch("/{room_id}")
def patch_room(
    room_id: str,
    data: StudyRoomPatchIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    room = _room(db, room_id)
    _host(room, user)
    if data.name is not None:
        name = svc.clean_text(data.name, 160)
        if not name:
            raise HTTPException(status_code=400, detail="Give the room a name")
        room.name = name
    if data.topic is not None:
        room.topic = svc.clean_text(data.topic, 240)
    if data.status is not None:
        status = svc.clean_text(data.status, 20).lower()
        if status not in {"open", "closed"}:
            raise HTTPException(status_code=400, detail="Unknown room status")
        room.status = status
    db.commit()
    member = _member(db, room, user)
    return {"room": svc.room_json(db, room, user.id, member)}


@router.post("/{room_id}/leave")
def leave_room(
    room_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    room = _room(db, room_id)
    member = db.scalar(
        select(models.StudyRoomMember).where(
            models.StudyRoomMember.room_id == room.id,
            models.StudyRoomMember.user_id == user.id,
        )
    )
    if member is not None:
        member.status = "left"
        room.last_active_at = datetime.now(timezone.utc)
        db.commit()
    return {"ok": True}


@router.delete("/{room_id}")
def delete_room(
    room_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    room = _room(db, room_id)
    _host(room, user)
    db.delete(room)
    db.commit()
    return {"ok": True}


@router.post("/{room_id}/messages")
def send_message(
    room_id: str,
    data: StudyRoomMessageIn,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "study-room-message", limit=120)
    room = _room(db, room_id)
    _member(db, room, user)
    body = svc.clean_text(data.body, 2_000)
    if not body:
        raise HTTPException(status_code=400, detail="Write a message first")
    message = models.StudyRoomMessage(
        room_id=room.id,
        user_id=user.id,
        kind="chat",
        body=body,
    )
    room.last_active_at = datetime.now(timezone.utc)
    db.add(message)
    db.commit()
    db.refresh(message)
    return {
        "message": svc.message_json(message, user.display_name or user.username),
        "lastMessageId": message.id,
    }


@router.patch("/{room_id}/notes")
def save_notes(
    room_id: str,
    data: StudyRoomNotesIn,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "study-room-notes", limit=120)
    room = _room(db, room_id)
    _member(db, room, user)
    room.notes = svc.clean_text(data.notes, 40_000)
    room.notes_updated_by = user.id
    room.notes_updated_at = datetime.now(timezone.utc)
    room.last_active_at = datetime.now(timezone.utc)
    db.commit()
    return {
        "notes": room.notes,
        "notesUpdatedAt": svc.iso(room.notes_updated_at),
        "notesUpdatedBy": user.display_name or user.username,
    }


@router.post("/{room_id}/tasks")
def add_task(
    room_id: str,
    data: StudyRoomTaskIn,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "study-room-task", limit=60)
    room = _room(db, room_id)
    _member(db, room, user)
    title = svc.clean_text(data.title, 200)
    if not title:
        raise HTTPException(status_code=400, detail="Write a task first")
    position = int(
        db.scalar(
            select(func.coalesce(func.max(models.StudyRoomTask.position), 0)).where(
                models.StudyRoomTask.room_id == room.id
            )
        )
        or 0
    ) + 1
    task = models.StudyRoomTask(
        room_id=room.id,
        created_by=user.id,
        title=title,
        position=position,
    )
    room.last_active_at = datetime.now(timezone.utc)
    db.add(task)
    db.commit()
    db.refresh(task)
    return {"task": svc.task_json(task, user.id, is_host=room.owner_id == user.id)}


@router.patch("/{room_id}/tasks/{task_id}")
def patch_task(
    room_id: str,
    task_id: int,
    data: StudyRoomTaskPatchIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    room = _room(db, room_id)
    _member(db, room, user)
    task = db.get(models.StudyRoomTask, task_id)
    if task is None or task.room_id != room.id:
        raise HTTPException(status_code=404, detail="Task not found")
    if data.title is not None:
        if task.created_by != user.id and room.owner_id != user.id:
            raise HTTPException(status_code=403, detail="Only the creator or host can rename a task")
        title = svc.clean_text(data.title, 200)
        if not title:
            raise HTTPException(status_code=400, detail="Task title cannot be empty")
        task.title = title
    if data.done is not None:
        task.done = bool(data.done)
        task.done_by = user.id if task.done else None
        task.done_at = datetime.now(timezone.utc) if task.done else None
    room.last_active_at = datetime.now(timezone.utc)
    db.commit()
    return {"task": svc.task_json(task, user.id, is_host=room.owner_id == user.id)}


@router.delete("/{room_id}/tasks/{task_id}")
def delete_task(
    room_id: str,
    task_id: int,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    room = _room(db, room_id)
    _member(db, room, user)
    task = db.get(models.StudyRoomTask, task_id)
    if task is None or task.room_id != room.id:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.created_by != user.id and room.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Only the creator or host can delete a task")
    db.delete(task)
    room.last_active_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True}


@router.post("/{room_id}/timer")
def timer_action(
    room_id: str,
    data: StudyRoomTimerIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    room = _room(db, room_id)
    _host(room, user)
    action = svc.clean_text(data.action, 20).lower()
    now = datetime.now(timezone.utc)
    if action == "start":
        seconds = int(data.seconds or room.timer_seconds or 1500)
        room.timer_seconds = seconds
        room.timer_ends_at = now + timedelta(seconds=seconds)
        room.timer_remaining = None
    elif action == "pause":
        ends = svc.as_utc(room.timer_ends_at)
        if ends is not None:
            room.timer_remaining = max(0, int((ends - now).total_seconds()))
            room.timer_ends_at = None
        elif room.timer_remaining is None:
            room.timer_remaining = int(room.timer_seconds or 0)
    elif action == "resume":
        ends = svc.as_utc(room.timer_ends_at)
        if ends is None:
            remaining = int(room.timer_remaining if room.timer_remaining is not None else room.timer_seconds or 0)
            if remaining <= 0:
                remaining = int(room.timer_seconds or 0)
            room.timer_ends_at = now + timedelta(seconds=remaining)
            room.timer_remaining = None
    elif action == "reset":
        room.timer_ends_at = None
        room.timer_remaining = int(room.timer_seconds or 0)
    else:
        raise HTTPException(status_code=400, detail="Unknown timer action")
    room.last_active_at = now
    db.commit()
    return {"timer": svc.timer_state(room, now)}
