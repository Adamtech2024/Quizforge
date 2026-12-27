"""Admin endpoints, compatible with the existing admin panel."""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.accounts.auth import require_admin
from app.config import settings
from app.db import get_db
from app.security import validate_username
from app.services import backups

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


@router.post("/toggle-featured")
def toggle_featured(
    data: dict[str, Any] = Body(...),
    admin: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Mark/unmark a quiz as a public landing-page sample quiz."""
    quiz_id = str(data.get("quizId") or "").strip()[:80]
    if not quiz_id:
        raise HTTPException(status_code=400, detail="Missing quizId")
    quiz = db.get(models.Quiz, quiz_id)
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found")
    if not quiz.is_public and not quiz.is_featured:
        raise HTTPException(status_code=400, detail="Make this quiz public before featuring it.")
    quiz.is_featured = not bool(quiz.is_featured)
    _audit(
        db,
        admin,
        "feature_quiz" if quiz.is_featured else "unfeature_quiz",
        quiz.id,
        {"title": quiz.title, "public": bool(quiz.is_public)},
    )
    db.commit()
    return {
        "status": "ok",
        "quizId": quiz.id,
        "featured": bool(quiz.is_featured),
        "public": bool(quiz.is_public),
        "message": "Featured on landing page" if quiz.is_featured else "Removed from landing page",
    }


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


@router.get("/health")
def admin_health(
    _admin: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Ops health snapshot: DB size, disk free space, AI provider status, active sessions, backups."""
    db_size = 0
    url = str(settings.database_url or "")
    if url.startswith("sqlite:///"):
        db_path = Path(url[len("sqlite:///"):])
        if not db_path.is_absolute():
            db_path = settings.base_dir / db_path
        if db_path.exists():
            db_size = db_path.stat().st_size

    usage = shutil.disk_usage(settings.base_dir)
    now = datetime.now(timezone.utc)
    active_sessions = int(
        db.scalar(
            select(func.count())
            .select_from(models.AuthSession)
            .where(models.AuthSession.expires_at > now)
        )
        or 0
    )
    users_count = int(db.scalar(select(func.count()).select_from(models.User)) or 0)
    quizzes_count = int(db.scalar(select(func.count()).select_from(models.Quiz)) or 0)
    attempts_count = int(db.scalar(select(func.count()).select_from(models.Attempt)) or 0)

    return {
        "dbSizeBytes": db_size,
        "dbSizeMB": round(db_size / (1024 * 1024), 2),
        "diskFreeBytes": usage.free,
        "diskFreeGB": round(usage.free / (1024 ** 3), 2),
        "diskTotalGB": round(usage.total / (1024 ** 3), 2),
        "activeSessions": active_sessions,
        "users": users_count,
        "quizzes": quizzes_count,
        "attempts": attempts_count,
        "ai": {
            "order": list(settings.ai_provider_order),
            "geminiConfigured": bool(settings.gemini_api_key),
            "geminiModel": settings.gemini_model,
            "openrouterConfigured": bool(settings.openrouter_api_key),
            "ollamaBaseUrl": settings.ollama_base_url,
        },
        "backups": backups.backup_summary(),
    }


@router.post("/backup")
def admin_run_backup(
    admin: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    result = backups.create_backup(force=True)
    _audit(db, admin, "manual_backup", str(result.get("path") or ""), result)
    db.commit()
    return result
