"""Admin endpoints, compatible with the existing admin panel."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.auth import require_admin
from app.db import get_db
from app.security import validate_username

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

# The original site's primary admin. Kept protected so migration cannot lock
# the owner out of the panel.
PRIMARY_ADMIN = "adamtech2024"


def _audit(db: Session, actor: models.User, action: str, target: str, meta: dict | None = None) -> None:
    db.add(
        models.AuditLog(
            actor_id=actor.id,
            action=action,
            target=target[:120],
            meta=meta or {},
        )
    )


@router.get("/users")
def list_users(
    _admin: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(models.User, func.count(models.Quiz.id))
        .outerjoin(models.Quiz, models.Quiz.owner_id == models.User.id)
        .group_by(models.User.id)
        .order_by(models.User.username.asc())
    ).all()

    users = []
    for user, quiz_count in rows:
        users.append(
            {
                "username": user.username,
                "displayName": user.display_name or user.username,
                "email": user.email or "",
                "quizCount": int(quiz_count or 0),
                "isAdmin": bool(user.is_admin),
                "isBanned": bool(user.is_banned),
                "joinedAt": int(user.created_at.timestamp()) if user.created_at else 0,
            }
        )
    return {"users": users}


@router.post("/delete-user")
def delete_user(
    data: dict[str, Any] = Body(...),
    admin: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        target_name = validate_username(str(data.get("username") or ""))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid target username")

    if target_name == PRIMARY_ADMIN:
        raise HTTPException(status_code=400, detail="Cannot delete primary admin account")
    if target_name == admin.username:
        raise HTTPException(status_code=400, detail="You cannot delete your own account here")

    target = db.scalar(select(models.User).where(models.User.username == target_name))
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")

    _audit(db, admin, "delete_user", target.username)
    db.delete(target)
    db.commit()
    return {"status": "ok", "message": f"Deleted user {target_name}"}


@router.post("/delete-quiz")
def delete_quiz(
    data: dict[str, Any] = Body(...),
    admin: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    quiz_id = str(data.get("quizId") or "").strip()[:80]
    if not quiz_id:
        raise HTTPException(status_code=400, detail="Missing quizId")

    quiz = db.get(models.Quiz, quiz_id)
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found")

    owner_name = str(data.get("username") or "").strip().lower()
    if owner_name and quiz.owner and quiz.owner.username != owner_name:
        raise HTTPException(status_code=400, detail="Quiz does not belong to that user")

    _audit(db, admin, "delete_quiz", quiz.id, {"title": quiz.title, "owner": owner_name})
    db.delete(quiz)
    db.commit()
    return {"status": "ok", "message": "Quiz deleted successfully"}


@router.post("/toggle-admin")
def toggle_admin(
    data: dict[str, Any] = Body(...),
    admin: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        target_name = validate_username(str(data.get("username") or ""))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid target username")

    if target_name == PRIMARY_ADMIN:
        raise HTTPException(status_code=400, detail="Cannot change primary admin permissions")
    if target_name == admin.username:
        raise HTTPException(status_code=400, detail="You cannot change your own admin status")

    target = db.scalar(select(models.User).where(models.User.username == target_name))
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")

    target.is_admin = not target.is_admin
    action = "grant_admin" if target.is_admin else "revoke_admin"
    _audit(db, admin, action, target.username)
    db.commit()
    verb = "Granted admin privileges to" if target.is_admin else "Revoked admin privileges from"
    return {"status": "ok", "message": f"{verb} {target_name}", "isAdmin": bool(target.is_admin)}


@router.post("/ban-user")
def ban_user(
    data: dict[str, Any] = Body(...),
    admin: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        target_name = validate_username(str(data.get("username") or ""))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid target username")
    if target_name in {PRIMARY_ADMIN, admin.username}:
        raise HTTPException(status_code=400, detail="Cannot ban this account")

    target = db.scalar(select(models.User).where(models.User.username == target_name))
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")

    target.is_banned = not target.is_banned
    if target.is_banned:
        for session in list(target.sessions):
            db.delete(session)
    _audit(db, admin, "ban_user" if target.is_banned else "unban_user", target.username)
    db.commit()
    return {"status": "ok", "isBanned": bool(target.is_banned)}


@router.get("/audit")
def audit_log(
    _admin: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(models.AuditLog).order_by(models.AuditLog.created_at.desc()).limit(200)).all()
    return {
        "entries": [
            {
                "action": row.action,
                "target": row.target,
                "meta": row.meta or {},
                "at": int(row.created_at.timestamp()) if row.created_at else 0,
            }
            for row in rows
        ]
    }
