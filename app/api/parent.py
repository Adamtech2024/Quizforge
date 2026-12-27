"""Parent Portal: invite codes, progress sharing, pausing, message threads.

A student generates a single-use code; a parent redeems it to gain read access
to that student's classroom report cards and quiz history. Teachers of the
student's classes can join the same message thread. All local, no AI needed.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.api import ai as ai_api
from app.accounts.auth import require_user
from app.db import get_db
from app.schemas import ParentLinkCodeIn, ParentLinkStatusIn, ParentMessageIn
from app.services import classrooms as svc
from app.services.classrooms import new_id

log = logging.getLogger("quizforge.parent")
router = APIRouter(prefix="/api/v1/parent", tags=["parent"])

LINK_STATUSES = ("active", "paused", "revoked")


# ────────────────────────────── helpers ──────────────────────────────


def _link(db: Session, link_id: str) -> models.ParentLink:
    row = db.get(models.ParentLink, link_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Parent link not found")
    return row


def _user(db: Session, user_id: int | None) -> models.User | None:
    return db.get(models.User, user_id) if user_id else None


def _person(user: models.User | None) -> dict:
    if user is None:
        return {"id": None, "username": "", "displayName": "Deleted user", "avatarUrl": ""}
    return {
        "id": user.id,
        "username": user.username,
        "displayName": user.display_name or user.username,
        "avatarUrl": user.avatar_url or "",
    }


def _teaches_student(db: Session, user: models.User, student_id: int) -> bool:
    return (
        db.scalar(
            select(models.ClassroomMember.id)
            .join(models.Classroom, models.Classroom.id == models.ClassroomMember.classroom_id)
            .where(
                models.Classroom.owner_id == user.id,
                models.ClassroomMember.user_id == student_id,
            )
            .limit(1)
        )
        is not None
    )


def _role(db: Session, user: models.User, link: models.ParentLink) -> str:
    if link.parent_id == user.id:
        return "parent"
    if link.student_id == user.id:
        return "student"
    if _teaches_student(db, user, link.student_id):
        return "teacher"
    raise HTTPException(status_code=404, detail="Parent link not found")


def _link_json(db: Session, link: models.ParentLink, viewer_id: int | None = None) -> dict:
    student = _user(db, link.student_id)
    parent = _user(db, link.parent_id)
    unread_query = select(models.ParentMessage.id).where(
        models.ParentMessage.link_id == link.id,
        models.ParentMessage.read_at.is_(None),
    )
    if viewer_id is not None:
        unread_query = unread_query.where(models.ParentMessage.sender_id != viewer_id)
    unread = db.scalar(unread_query.limit(1))
    return {
        "id": link.id,
        "status": link.status,
        "student": _person(student),
        "parent": _person(parent),
        "hasUnread": unread is not None,
        "createdAt": svc._iso(link.created_at),
        "updatedAt": svc._iso(link.updated_at),
    }


def _student_classrooms(db: Session, student_id: int) -> list[models.Classroom]:
    rows = db.scalars(
        select(models.ClassroomMember).where(models.ClassroomMember.user_id == student_id)
    ).all()
    ids = [row.classroom_id for row in rows]
    if not ids:
        return []
    return list(
        db.scalars(select(models.Classroom).where(models.Classroom.id.in_(ids))).all()
    )


def _classroom_summary(db: Session, classroom: models.Classroom, student_id: int) -> dict:
    member = db.scalar(
        select(models.ClassroomMember).where(
            models.ClassroomMember.classroom_id == classroom.id,
            models.ClassroomMember.user_id == student_id,
        )
    )
    assignments = list(
        db.scalars(
            select(models.ClassroomAssignment).where(
                models.ClassroomAssignment.classroom_id == classroom.id
            )
        ).all()
    )
    submissions = []
    if member is not None and assignments:
        submissions = list(
            db.scalars(
                select(models.ClassroomSubmission).where(
                    models.ClassroomSubmission.member_id == member.id,
                    models.ClassroomSubmission.assignment_id.in_([a.id for a in assignments]),
                )
            ).all()
        )
    attendance = list(
        db.scalars(
            select(models.AttendanceRecord).where(
                models.AttendanceRecord.classroom_id == classroom.id,
                models.AttendanceRecord.member_id == (member.id if member else -1),
            )
        ).all()
    )
    card = (
        svc.report_card(member, assignments, submissions, attendance, _user(db, student_id))
        if member
        else None
    )
    teacher = _user(db, classroom.owner_id)
    return {
        "id": classroom.id,
        "name": classroom.name,
        "subject": classroom.subject,
        "status": classroom.status,
        "teacher": _person(teacher),
        "assignmentCount": len(assignments),
        "submitted": card["submitted"] if card else 0,
        "average": card["average"] if card else None,
        "letter": card["letter"] if card else "—",
        "attendanceRate": card["attendance"]["rate"] if card else None,
        "reportCard": card,
    }


# ─────────────────────────── student: invites ───────────────────────────


@router.get("/invite")
def get_invite(
    user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    invite = db.scalar(
        select(models.ParentInvite)
        .where(
            models.ParentInvite.student_id == user.id,
            models.ParentInvite.used_by.is_(None),
        )
        .order_by(models.ParentInvite.created_at.desc())
    )
    links = list(
        db.scalars(
            select(models.ParentLink)
            .where(models.ParentLink.student_id == user.id)
            .order_by(models.ParentLink.created_at.desc())
        ).all()
    )
    return {
        "invite": {
            "code": invite.code,
            "createdAt": svc._iso(invite.created_at),
        }
        if invite
        else None,
        "parents": [_link_json(db, link, user.id) for link in links],
    }


@router.post("/invite")
def create_invite(
    user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    invite = db.scalar(
        select(models.ParentInvite)
        .where(
            models.ParentInvite.student_id == user.id,
            models.ParentInvite.used_by.is_(None),
        )
        .order_by(models.ParentInvite.created_at.desc())
    )
    if invite is None:
        invite = models.ParentInvite(
            id=new_id("pi"),
            student_id=user.id,
            code=svc.new_parent_code(db),
        )
        db.add(invite)
        db.commit()
        db.refresh(invite)
    return {"code": invite.code, "createdAt": svc._iso(invite.created_at)}


@router.delete("/invite")
def revoke_invite(
    user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    invite = db.scalar(
        select(models.ParentInvite).where(
            models.ParentInvite.student_id == user.id,
            models.ParentInvite.used_by.is_(None),
        )
    )
    if invite is not None:
        db.delete(invite)
        db.commit()
    return {"ok": True}


# ──────────────────────────── parent: links ────────────────────────────


@router.post("/link", status_code=201)
def redeem_code(
    data: ParentLinkCodeIn,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "parent-link", limit=30)
    code = svc.clean_text(data.code, 20).upper().replace(" ", "")
    if not code:
        raise HTTPException(status_code=400, detail="Enter the invite code")
    invite = db.scalar(select(models.ParentInvite).where(models.ParentInvite.code == code))
    if invite is None:
        raise HTTPException(status_code=404, detail="That invite code is not valid")
    if invite.student_id == user.id:
        raise HTTPException(status_code=400, detail="You cannot link your own account")
    if invite.used_by is not None:
        if invite.used_by == user.id:
            existing = db.scalar(
                select(models.ParentLink).where(
                    models.ParentLink.parent_id == user.id,
                    models.ParentLink.student_id == invite.student_id,
                )
            )
            if existing is not None:
                return _link_json(db, existing, user.id)
        raise HTTPException(status_code=400, detail="That invite code has already been used")
    existing = db.scalar(
        select(models.ParentLink).where(
            models.ParentLink.parent_id == user.id,
            models.ParentLink.student_id == invite.student_id,
        )
    )
    if existing is not None:
        invite.used_by = user.id
        invite.used_at = datetime.now(timezone.utc)
        db.commit()
        return _link_json(db, existing, user.id)
    link = models.ParentLink(
        id=new_id("pl"),
        parent_id=user.id,
        student_id=invite.student_id,
        status="active",
    )
    invite.used_by = user.id
    invite.used_at = datetime.now(timezone.utc)
    db.add(link)
    db.commit()
    db.refresh(link)
    return _link_json(db, link, user.id)


@router.get("/children")
def list_children(
    user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    links = list(
        db.scalars(
            select(models.ParentLink)
            .where(models.ParentLink.parent_id == user.id)
            .order_by(models.ParentLink.created_at.desc())
        ).all()
    )
    out = []
    for link in links:
        data = _link_json(db, link, user.id)
        class_count = len(_student_classrooms(db, link.student_id))
        attempts = list(
            db.scalars(select(models.Attempt).where(models.Attempt.user_id == link.student_id)).all()
        )
        stats = svc.summarize_attempts(attempts, limit=1)
        data["classroomCount"] = class_count
        data["quizAverage"] = stats["average"]
        data["quizCount"] = stats["count"]
        out.append(data)
    return {"children": out}


def _child_access(link_id: str, user: models.User, db: Session):
    link = _link(db, link_id)
    role = _role(db, user, link)
    return link, role


@router.get("/children/{link_id}")
def child_detail(
    link_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    link, role = _child_access(link_id, user, db)
    student = _user(db, link.student_id)
    attempts = list(
        db.scalars(
            select(models.Attempt)
            .where(models.Attempt.user_id == link.student_id)
            .order_by(models.Attempt.created_at.desc())
        ).all()
    )
    classrooms = _student_classrooms(db, link.student_id)
    data = _link_json(db, link, user.id)
    data.update(
        {
            "role": role,
            "quizStats": svc.summarize_attempts(attempts, limit=8),
            "classrooms": [
                _classroom_summary(db, classroom, link.student_id) for classroom in classrooms
            ],
        }
    )
    if role == "parent" and link.status != "active":
        data["classrooms"] = []
        data["quizStats"] = {"count": 0, "average": None, "best": None, "recent": []}
        data["paused"] = link.status == "paused"
        data["revoked"] = link.status == "revoked"
    if student is None:
        data["student"] = _person(None)
    return data


@router.patch("/children/{link_id}")
def update_link(
    link_id: str,
    data: ParentLinkStatusIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    link, role = _child_access(link_id, user, db)
    status = svc.clean_text(data.status, 20).lower()
    if status not in LINK_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown link status")
    if role == "teacher":
        raise HTTPException(status_code=403, detail="Teachers cannot change this link")
    if role == "parent" and status == "revoked":
        raise HTTPException(status_code=403, detail="Only the student can revoke this link")
    if role == "parent" and link.status == "revoked":
        raise HTTPException(status_code=403, detail="This link was revoked by the student")
    if role == "student" and status != "revoked":
        raise HTTPException(status_code=403, detail="Students can only revoke a parent link")
    link.status = status
    db.commit()
    db.refresh(link)
    return _link_json(db, link, user.id)


# ─────────────────────────── message threads ───────────────────────────


def _messages_json(db: Session, link: models.ParentLink, viewer: models.User) -> list[dict]:
    rows = list(
        db.scalars(
            select(models.ParentMessage)
            .where(models.ParentMessage.link_id == link.id)
            .order_by(models.ParentMessage.created_at)
        ).all()
    )
    senders = {row.sender_id: _user(db, row.sender_id) for row in rows}
    changed = False
    for row in rows:
        if row.sender_id != viewer.id and row.read_at is None:
            row.read_at = datetime.now(timezone.utc)
            changed = True
    if changed:
        db.commit()
    out = []
    for row in rows:
        sender = senders.get(row.sender_id)
        out.append(
            {
                "id": row.id,
                "body": row.body,
                "sender": _person(sender),
                "mine": row.sender_id == viewer.id,
                "createdAt": svc._iso(row.created_at),
                "readAt": svc._iso(row.read_at),
            }
        )
    return out


@router.get("/children/{link_id}/messages")
def list_messages(
    link_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    link, _role_name = _child_access(link_id, user, db)
    return {"messages": _messages_json(db, link, user)}


@router.post("/children/{link_id}/messages", status_code=201)
def send_message(
    link_id: str,
    data: ParentMessageIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    link = _link(db, link_id)
    _role(db, user, link)
    body = svc.clean_text(data.body, 4_000)
    if not body:
        raise HTTPException(status_code=400, detail="Write a message first")
    row = models.ParentMessage(
        id=new_id("pm"),
        link_id=link.id,
        sender_id=user.id,
        body=body,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "body": row.body,
        "sender": _person(user),
        "mine": True,
        "createdAt": svc._iso(row.created_at),
        "readAt": None,
    }


@router.post("/children/{link_id}/messages/read")
def mark_read(
    link_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    link, _role_name = _child_access(link_id, user, db)
    rows = db.scalars(
        select(models.ParentMessage).where(
            models.ParentMessage.link_id == link.id,
            models.ParentMessage.sender_id != user.id,
            models.ParentMessage.read_at.is_(None),
        )
    ).all()
    now = datetime.now(timezone.utc)
    for row in rows:
        row.read_at = now
    db.commit()
    return {"ok": True, "read": len(rows)}

