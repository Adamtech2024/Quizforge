"""Automated SQLite backup & rotation (safe online copy via sqlite3.backup)."""

from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings

log = logging.getLogger("quizforge.backups")


def _sqlite_db_path() -> Path | None:
    url = str(settings.database_url or "")
    if not url.startswith("sqlite:///"):
        return None
    raw = url[len("sqlite:///"):]
    path = Path(raw)
    if not path.is_absolute():
        path = settings.base_dir / path
    return path if path.exists() else None


def list_backups() -> list[Path]:
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    return sorted(
        settings.backup_dir.glob("quizforge-*.db"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )


def rotate_backups(keep: int = 14) -> int:
    """Keep the newest ``keep`` backup files and remove older ones."""
    removed = 0
    for old in list_backups()[max(1, keep):]:
        try:
            old.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def create_backup(*, force: bool = False, keep: int = 14) -> dict:
    """Create a daily SQLite backup if one does not exist for today (UTC)."""
    src_path = _sqlite_db_path()
    if src_path is None:
        return {"ok": False, "reason": "not_sqlite"}

    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    dest = settings.backup_dir / f"quizforge-{today}.db"
    if dest.exists() and not force:
        return {"ok": True, "created": False, "path": dest.name, "sizeBytes": dest.stat().st_size}

    if force and dest.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
        dest = settings.backup_dir / f"quizforge-{stamp}.db"

    tmp = dest.with_name(f"{dest.name}.{uuid.uuid4().hex}.tmp")
    src = sqlite3.connect(str(src_path))
    dst = sqlite3.connect(str(tmp))
    try:
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        tmp.replace(dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    removed = rotate_backups(keep=keep)
    log.info("Created SQLite backup %s (%d bytes, rotated=%d)", dest.name, dest.stat().st_size, removed)
    return {
        "ok": True,
        "created": True,
        "path": dest.name,
        "sizeBytes": dest.stat().st_size,
        "rotated": removed,
    }


def backup_summary() -> dict:
    files = list_backups()
    latest = files[0] if files else None
    return {
        "count": len(files),
        "latest": latest.name if latest else None,
        "latestSizeBytes": latest.stat().st_size if latest else 0,
    }
