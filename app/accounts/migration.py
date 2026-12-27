"""Portable QuizForge backup exporter and importer.

Used by ``upgrade.sh`` (export) and ``update.sh`` (import).

Supported sources:
  * old Version 2 / legacy file-tree installations (admins.json, per-user
    account.json + storage.json, avatars, reset_tokens.json)
  * older/newer SQLite databases (*.db / *.sqlite / *.sqlite3)
  * backup packages created by this module (manifest.json + exports + optional
    database snapshot + uploads)
  * standalone JSON exports (users.json / backup.json)

Safety rules:
  * the exporter opens source databases read-only and never modifies them
  * the importer snapshots the destination database before writing
  * imports never delete or overwrite existing destination records/uploads
  * duplicates are merged or skipped and reported
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import settings

BACKUP_FORMAT = "quizforge-backup"
BACKUP_FORMAT_VERSION = 1
CORE_TABLES = [
    "users",
    "user_storage",
    "quizzes",
    "questions",
    "attempts",
    "likes",
    "activity",
    "oauth_accounts",
    "password_resets",
]
LEGACY_SKIP_DIRS = {"avatars", "backups", "__pycache__", "uploads"}
LEGACY_ACCOUNT_FILES = {"account.json", "storage.json"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except Exception:
        return default


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", "utf-8")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _same_file(a: Path, b: Path) -> bool:
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
        return _sha256(a) == _sha256(b)
    except OSError:
        return False


def _copy_file_no_overwrite(src: Path, dst: Path) -> tuple[str, Path]:
    """Copy src to dst without ever overwriting an existing destination file.

    Returns (status, final_path): status is copied|unchanged|renamed.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists():
        shutil.copy2(src, dst)
        return "copied", dst
    if _same_file(src, dst):
        return "unchanged", dst
    stem, suffix = dst.stem, dst.suffix
    for index in range(1, 10000):
        alt = dst.with_name(f"{stem}.imported-{index}{suffix}")
        if not alt.exists():
            shutil.copy2(src, alt)
            return "renamed", alt
    raise RuntimeError(f"Could not find a free filename for {dst}")


def _copy_tree_no_overwrite(src_dir: Path, dst_dir: Path) -> dict[str, int]:
    counts = {"copied": 0, "unchanged": 0, "renamed": 0}
    if not src_dir.is_dir():
        return counts
    for src in sorted(src_dir.rglob("*")):
        if not src.is_file():
            continue
        rel = src.relative_to(src_dir)
        status, _ = _copy_file_no_overwrite(src, dst_dir / rel)
        counts[status] += 1
    return counts


# ───────────────────────── source detection ─────────────────────────


def _looks_like_legacy_dir(path: Path) -> bool:
    if not path.is_dir():
        return False
    if (path / "admins.json").exists() or (path / "reset_tokens.json").exists():
        return True
    try:
        for child in path.iterdir():
            if child.is_dir() and (child / "account.json").exists():
                return True
    except OSError:
        return False
    return False


def _find_legacy_dir(path: Path) -> Path | None:
    if not path.exists():
        return None
    if path.is_file():
        path = path.parent
    candidates = [
        path,
        path / "data",
        path / "var" / "legacy-data",
        path / "legacy-data",
        path / "data" / "legacy-data",
        path / "quizforge-original" / "data",
        path / "old-data",
    ]
    for candidate in candidates:
        if _looks_like_legacy_dir(candidate):
            return candidate.resolve()
    return None


def _sqlite_candidates(root: Path) -> list[Path]:
    if root.is_file():
        return [root.resolve()] if root.suffix.lower() in {".db", ".sqlite", ".sqlite3"} else []
    if not root.is_dir():
        return []
    preferred = [
        root / "var" / "quizforge.db",
        root / "data" / "database" / "quizforge.db",
        root / "quizforge.db",
        root / "data" / "quizforge.db",
        root / "quizforge-original" / "var" / "quizforge.db",
        root / "quizforge-original" / "data" / "quizforge.db",
    ]
    found: list[Path] = []
    seen: set[Path] = set()
    for path in preferred:
        if path.is_file() and path.resolve() not in seen:
            found.append(path.resolve())
            seen.add(path.resolve())
    try:
        for path in sorted(root.rglob("*.db")):
            if not path.is_file():
                continue
            resolved = path.resolve()
            if resolved in seen:
                continue
            if any(part.lower() in {"backups", "__pycache__", "node_modules", ".git"} for part in path.parts):
                continue
            found.append(resolved)
            seen.add(resolved)
            if len(found) >= 10:
                break
    except OSError:
        pass
    return found


def _upload_dirs(root: Path) -> list[Path]:
    if root.is_file():
        root = root.parent
    candidates = [
        root / "data" / "uploads",
        root / "var" / "uploads",
        root / "uploads",
        root / "static" / "uploads",
        root / "website" / "static" / "uploads",
        root / "quizforge-original" / "data" / "uploads",
        root / "quizforge-original" / "uploads",
    ]
    out: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        if candidate.is_dir():
            resolved = candidate.resolve()
            if resolved not in seen:
                out.append(resolved)
                seen.add(resolved)
    return out


def _inspect_source(path: Path) -> dict[str, Any]:
    path = path.expanduser().resolve()
    legacy_dir = _find_legacy_dir(path)
    db_candidates = _sqlite_candidates(path)
    # If the folder contains both current and legacy data, keep the main DB only.
    db_path = db_candidates[0] if db_candidates else None
    uploads = _upload_dirs(path)
    if not legacy_dir and not db_path:
        return {"root": str(path), "kind": "none", "legacy_dir": None, "db_path": None, "uploads": []}
    kind = "mixed" if legacy_dir and db_path else ("legacy-v2" if legacy_dir else "sqlite")
    return {
        "root": str(path),
        "kind": kind,
        "legacy_dir": str(legacy_dir) if legacy_dir else None,
        "db_path": str(db_path) if db_path else None,
        "uploads": [str(p) for p in uploads],
    }


def discover_sources(search_root: Path | None = None) -> list[dict[str, Any]]:
    """Search likely locations for old QuizForge installations."""
    cwd = Path.cwd().resolve()
    repo_root = Path(__file__).resolve().parents[2]
    candidates: list[Path] = []
    for env_name in ("OLD_QUIZFORGE_DIR", "QUIZFORGE_OLD_DIR"):
        value = os.environ.get(env_name)
        if value:
            candidates.append(Path(value))
    if search_root:
        candidates.append(Path(search_root))
    home = Path.home()
    candidates.extend(
        [
            cwd / "quizforge-original",
            cwd.parent / "quizforge-original",
            cwd / "quizforge",
            cwd.parent / "quizforge",
            cwd.parent / "QuizForge",
            home / "quizforge-original",
            home / "quizforge",
            home / "QuizForge",
            home / "quizforge-old",
            repo_root / "data" / "legacy-data",
            repo_root / "var" / "legacy-data",
            repo_root / "quizforge-original" / "data",
        ]
    )
    # Sibling folders that look like other QuizForge checkouts.
    try:
        for sibling in cwd.parent.iterdir():
            if sibling.is_dir() and "quizforge" in sibling.name.lower() and sibling.resolve() != repo_root:
                candidates.append(sibling)
    except OSError:
        pass

    sources: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    current_db = (repo_root / "data" / "database" / "quizforge.db").resolve()
    for candidate in candidates:
        try:
            info = _inspect_source(candidate)
        except OSError:
            continue
        if info["kind"] == "none":
            continue
        # Don't treat the live current database as an "old" installation.
        if info["db_path"] and Path(info["db_path"]).resolve() == current_db and info["kind"] == "sqlite":
            continue
        key = (info.get("legacy_dir"), info.get("db_path"))
        if key in seen:
            continue
        seen.add(key)
        sources.append(info)
    return sources


# ───────────────────────── exporters ─────────────────────────


def _parse_legacy_dir(data_dir: Path) -> dict[str, Any]:
    admins_raw = _read_json(data_dir / "admins.json", [])
    admins = [str(x).strip() for x in admins_raw if isinstance(x, str)] if isinstance(admins_raw, list) else []
    admin_names = {x.lower() for x in admins}
    users: list[dict[str, Any]] = []
    quizzes: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    likes: list[dict[str, Any]] = []
    activity: list[dict[str, Any]] = []
    scores: list[dict[str, Any]] = []
    progress: list[dict[str, Any]] = []
    user_settings: dict[str, Any] = {}
    warnings: list[str] = []
    known = {"quizzes", "attempts", "likes", "activity", "scores", "progress"}

    for user_dir in sorted(data_dir.iterdir()):
        if not user_dir.is_dir() or user_dir.name in LEGACY_SKIP_DIRS:
            continue
        account = _read_json(user_dir / "account.json", None)
        if not isinstance(account, dict) or not account:
            if any(user_dir.iterdir()):
                warnings.append(f"Skipped folder without account.json: {user_dir.name}")
            continue
        username = str(account.get("username") or user_dir.name).strip()
        storage = _read_json(user_dir / "storage.json", {})
        if not isinstance(storage, dict):
            storage = {}
        extra = {k: v for k, v in storage.items() if k not in known}
        if extra:
            user_settings[username] = extra
        users.append(
            {
                "username": username,
                "displayName": account.get("displayName") or username,
                "email": account.get("email") or "",
                "joinedAt": account.get("joinedAt"),
                "isAdmin": username.lower() in admin_names,
                "passwordHash": account.get("passwordHash"),
                "password_hash": account.get("password_hash"),
                "salt": account.get("salt"),
                "hashAlgorithm": account.get("hashAlgorithm"),
                "account": account,
                "storage": storage,
            }
        )
        for quiz in storage.get("quizzes") if isinstance(storage.get("quizzes"), list) else []:
            if isinstance(quiz, dict):
                record = dict(quiz)
                record["ownerUsername"] = username
                quizzes.append(record)
        for attempt in storage.get("attempts") if isinstance(storage.get("attempts"), list) else []:
            if isinstance(attempt, dict):
                record = dict(attempt)
                record["username"] = username
                attempts.append(record)
        for quiz_id in storage.get("likes") if isinstance(storage.get("likes"), list) else []:
            likes.append({"username": username, "quizId": str(quiz_id)})
        for item in storage.get("activity") if isinstance(storage.get("activity"), list) else []:
            if isinstance(item, dict):
                record = dict(item)
                record["username"] = username
                activity.append(record)
        for item in storage.get("scores") if isinstance(storage.get("scores"), list) else []:
            scores.append({"username": username, "score": item})
        for item in storage.get("progress") if isinstance(storage.get("progress"), list) else []:
            progress.append({"username": username, "value": item})

    return {
        "admins": admins,
        "users": users,
        "quizzes": quizzes,
        "attempts": attempts,
        "likes": likes,
        "activity": activity,
        "scores": scores,
        "progress": progress,
        "userSettings": user_settings,
        "resetTokens": _read_json(data_dir / "reset_tokens.json", {}) or {},
        "warnings": warnings,
    }


def _copy_legacy_assets(data_dir: Path, package: Path) -> tuple[int, list[str]]:
    """Copy legacy avatars and per-user files into package/legacy and package/uploads."""
    legacy_out = package / "legacy"
    legacy_out.mkdir(parents=True, exist_ok=True)
    # Copy the raw legacy tree so app.migrate.migrate_legacy can replay it exactly.
    for item in data_dir.iterdir():
        target = legacy_out / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)
    uploads_out = package / "uploads"
    uploads_out.mkdir(parents=True, exist_ok=True)
    copied = 0
    if (data_dir / "avatars").is_dir():
        counts = _copy_tree_no_overwrite(data_dir / "avatars", uploads_out / "avatars")
        copied += sum(counts.values())
    for user_dir in sorted(data_dir.iterdir()):
        if not user_dir.is_dir() or user_dir.name in LEGACY_SKIP_DIRS:
            continue
        if not (user_dir / "account.json").exists():
            continue
        for item in sorted(user_dir.rglob("*")):
            if not item.is_file():
                continue
            rel = item.relative_to(user_dir)
            if len(rel.parts) == 1 and rel.name in LEGACY_ACCOUNT_FILES:
                continue
            if "backups" in rel.parts:
                continue
            _copy_file_no_overwrite(item, uploads_out / "users" / user_dir.name / rel)
            copied += 1
    return copied, []


def _sqlite_ro(path: Path) -> sqlite3.Connection:
    uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def _snapshot_sqlite(source: Path, target: Path) -> dict[str, Any]:
    target.parent.mkdir(parents=True, exist_ok=True)
    src = _sqlite_ro(source)
    try:
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
            integrity = dst.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            dst.close()
    finally:
        src.close()
    return {"integrity": integrity}


def _export_sqlite(db_path: Path, package: Path) -> dict[str, Any]:
    snapshot = package / "database" / "quizforge.db"
    snap_info = _snapshot_sqlite(db_path, snapshot)
    conn = _sqlite_ro(snapshot)
    warnings: list[str] = []
    try:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        table_counts: dict[str, int] = {}
        rows: dict[str, list[dict[str, Any]]] = {}
        for table in tables:
            try:
                data = [dict(row) for row in conn.execute(f'SELECT * FROM "{table}"')]
            except sqlite3.Error as exc:
                warnings.append(f"Could not read table {table}: {exc}")
                data = []
            rows[table] = data
            table_counts[table] = len(data)

        users_raw = rows.get("users", [])
        storage_by_user: dict[int, Any] = {}
        for row in rows.get("user_storage", []):
            storage_by_user[int(row.get("user_id") or 0)] = row.get("data")
        users = []
        for row in users_raw:
            item = dict(row)
            raw_storage = storage_by_user.get(int(row.get("id") or 0))
            if isinstance(raw_storage, str):
                raw_storage = _read_json_text(raw_storage, {})
            item["storage"] = raw_storage if isinstance(raw_storage, dict) else {}
            users.append(item)
        owner_by_id = {int(u["id"]): u.get("username") for u in users if u.get("id") is not None}

        questions_by_quiz: dict[str, list[dict[str, Any]]] = {}
        for row in rows.get("questions", []):
            questions_by_quiz.setdefault(str(row.get("quiz_id") or ""), []).append(dict(row))
        quizzes = []
        for row in rows.get("quizzes", []):
            item = dict(row)
            item["ownerUsername"] = owner_by_id.get(int(row.get("owner_id") or 0), "")
            item["questions"] = questions_by_quiz.get(str(row.get("id") or ""), [])
            quizzes.append(item)

        results = {
            "attempts": [
                {**dict(row), "username": owner_by_id.get(int(row.get("user_id") or 0), "")}
                for row in rows.get("attempts", [])
            ],
            "likes": [
                {**dict(row), "username": owner_by_id.get(int(row.get("user_id") or 0), "")}
                for row in rows.get("likes", [])
            ],
            "activity": [
                {**dict(row), "username": owner_by_id.get(int(row.get("user_id") or 0), "")}
                for row in rows.get("activity", [])
            ],
        }
        settings_payload = {
            "admins": [u.get("username") for u in users if u.get("is_admin")],
            "userSettings": {u.get("username"): u.get("storage") for u in users if u.get("storage")},
            "oauthAccounts": rows.get("oauth_accounts", []),
            "passwordResets": rows.get("password_resets", []),
        }
        reset_tokens = rows.get("password_resets", [])
        unsupported = [t for t in tables if t not in CORE_TABLES and table_counts.get(t, 0) > 0]
        if unsupported:
            warnings.append(
                "Tables not yet merged by update.sh (preserved in database/quizforge.db): " + ", ".join(unsupported)
            )
    finally:
        conn.close()

    _write_json(package / "exports" / "users.json", users)
    _write_json(package / "exports" / "quizzes.json", quizzes)
    _write_json(package / "exports" / "results.json", results)
    _write_json(package / "exports" / "settings.json", settings_payload)
    _write_json(package / "exports" / "reset_tokens.json", reset_tokens)
    _write_json(package / "exports" / "tables.json", table_counts)
    return {
        "counts": {
            "users": len(users),
            "quizzes": len(quizzes),
            "questions": sum(len(q.get("questions", [])) for q in quizzes),
            "attempts": len(results["attempts"]),
            "likes": len(results["likes"]),
            "activity": len(results["activity"]),
            "uploads": 0,
            "resetTokens": len(reset_tokens),
        },
        "tables": table_counts,
        "unsupported": unsupported,
        "warnings": warnings,
        "integrity": snap_info["integrity"],
    }


def _read_json_text(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return default


def _package_files(package: Path) -> dict[str, Any]:
    files: dict[str, Any] = {}
    for path in sorted(package.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(package).as_posix()
        if rel == "manifest.json":
            continue
        files[rel] = {"bytes": path.stat().st_size, "sha256": _sha256(path)}
    return files


def export_backup(source: Path, output: Path) -> dict[str, Any]:
    """Export an old QuizForge installation into a portable backup directory."""
    source = source.expanduser().resolve()
    output = output.expanduser().resolve()
    info = _inspect_source(source)
    if info["kind"] == "none":
        raise RuntimeError(f"No QuizForge installation or database found at {source}")
    if output.exists() and any(output.iterdir()):
        raise RuntimeError(f"Output folder already exists and is not empty: {output}")
    if source.is_dir() and (output == source or source in output.parents):
        raise RuntimeError("Choose an output folder outside the old installation so the export cannot modify it.")
    output.mkdir(parents=True, exist_ok=True)
    for sub in ("exports", "database", "uploads", "legacy"):
        (output / sub).mkdir(parents=True, exist_ok=True)

    warnings: list[str] = []
    unsupported: list[str] = []
    counts = {"users": 0, "quizzes": 0, "questions": 0, "attempts": 0, "likes": 0, "activity": 0, "uploads": 0, "resetTokens": 0}
    source_types: list[str] = []
    legacy_counts = None
    db_info = None

    if info.get("legacy_dir"):
        legacy_dir = Path(info["legacy_dir"])
        parsed = _parse_legacy_dir(legacy_dir)
        _write_json(output / "exports" / "users.json", parsed["users"])
        _write_json(output / "exports" / "quizzes.json", parsed["quizzes"])
        _write_json(
            output / "exports" / "results.json",
            {
                "attempts": parsed["attempts"],
                "likes": parsed["likes"],
                "activity": parsed["activity"],
                "scores": parsed["scores"],
                "progress": parsed["progress"],
            },
        )
        _write_json(
            output / "exports" / "settings.json",
            {"admins": parsed["admins"], "userSettings": parsed["userSettings"]},
        )
        _write_json(output / "exports" / "reset_tokens.json", parsed["resetTokens"])
        copied_assets, asset_warnings = _copy_legacy_assets(legacy_dir, output)
        warnings.extend(parsed["warnings"])
        warnings.extend(asset_warnings)
        source_types.append("legacy-v2")
        legacy_counts = {
            "users": len(parsed["users"]),
            "quizzes": len(parsed["quizzes"]),
            "questions": sum(len(q.get("questions", [])) for q in parsed["quizzes"] if isinstance(q.get("questions"), list)),
            "attempts": len(parsed["attempts"]),
            "likes": len(parsed["likes"]),
            "activity": len(parsed["activity"]),
            "uploads": copied_assets,
            "resetTokens": len(parsed["resetTokens"]) if isinstance(parsed["resetTokens"], dict) else 0,
        }
        for key, value in legacy_counts.items():
            counts[key] = max(counts[key], value)

    if info.get("db_path"):
        db_path = Path(info["db_path"])
        db_info = _export_sqlite(db_path, output)
        source_types.append("sqlite")
        unsupported.extend(db_info["unsupported"])
        warnings.extend(db_info["warnings"])
        for key, value in db_info["counts"].items():
            counts[key] = max(counts[key], value)

    # Copy uploads directories from the old installation.
    upload_copied = 0
    for upload_dir in info.get("uploads", []):
        up = Path(upload_dir)
        if up.is_dir():
            status = _copy_tree_no_overwrite(up, output / "uploads")
            upload_copied += sum(status.values())
    if upload_copied:
        counts["uploads"] = max(counts["uploads"], upload_copied)
    if not info.get("uploads") and not info.get("legacy_dir"):
        warnings.append("No uploads folder was found; uploaded files may not have been exported.")
    if not info.get("legacy_dir") and not info.get("db_path"):
        warnings.append("No user accounts or database were found in the selected folder.")

    manifest = {
        "format": BACKUP_FORMAT,
        "formatVersion": BACKUP_FORMAT_VERSION,
        "createdAt": _now_iso(),
        "generator": "QuizForge upgrade.sh",
        "source": {
            "path": str(source),
            "kind": info["kind"],
            "types": source_types,
            "legacyDir": info.get("legacy_dir"),
            "database": info.get("db_path"),
            "uploads": info.get("uploads", []),
        },
        "counts": counts,
        "unsupported": unsupported,
        "warnings": warnings,
    }
    manifest["files"] = _package_files(output)
    _write_json(output / "manifest.json", manifest)
    validation = validate_package(output)
    manifest["validation"] = validation
    _write_json(output / "manifest.json", manifest)
    return manifest


def validate_package(package: Path) -> dict[str, Any]:
    package = Path(package)
    checks: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []
    manifest = _read_json(package / "manifest.json", None)
    if not isinstance(manifest, dict) or manifest.get("format") != BACKUP_FORMAT:
        return {"ok": False, "checks": [], "errors": ["manifest.json is missing or invalid"], "warnings": []}
    checks.append({"name": "manifest", "ok": True, "detail": f"format {manifest.get('formatVersion')}"})

    exports_dir = package / "exports"
    export_counts: dict[str, int] = {}
    for name in ("users", "quizzes", "results", "settings", "reset_tokens"):
        path = exports_dir / f"{name}.json"
        if not path.exists():
            errors.append(f"Missing export: exports/{name}.json")
            continue
        data = _read_json(path, None)
        if data is None:
            errors.append(f"Invalid JSON: exports/{name}.json")
        else:
            if name == "users" and isinstance(data, list):
                export_counts["users"] = len(data)
            elif name == "quizzes" and isinstance(data, list):
                export_counts["quizzes"] = len(data)
                export_counts["questions"] = sum(
                    len(q.get("questions", [])) for q in data if isinstance(q, dict) and isinstance(q.get("questions"), list)
                )
            elif name == "results" and isinstance(data, dict):
                export_counts["attempts"] = len(data.get("attempts", []) or [])
                export_counts["likes"] = len(data.get("likes", []) or [])
                export_counts["activity"] = len(data.get("activity", []) or [])
    checks.append({"name": "exports", "ok": not any("exports/" in e for e in errors), "detail": export_counts})

    db_path = package / "database" / "quizforge.db"
    if db_path.exists():
        try:
            conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                tables = conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            finally:
                conn.close()
            ok = integrity == "ok"
            checks.append({"name": "database", "ok": ok, "detail": {"integrity": integrity, "tables": tables}})
            if not ok:
                errors.append(f"Database snapshot failed integrity check: {integrity}")
        except sqlite3.Error as exc:
            errors.append(f"Database snapshot could not be read: {exc}")
    else:
        legacy_dir = package / "legacy"
        if legacy_dir.is_dir() and any(legacy_dir.iterdir()):
            checks.append({"name": "legacy", "ok": True, "detail": "legacy tree present"})
        else:
            errors.append("Package contains neither database/quizforge.db nor legacy/")

    uploads = package / "uploads"
    upload_count = sum(1 for p in uploads.rglob("*") if p.is_file()) if uploads.is_dir() else 0
    checks.append({"name": "uploads", "ok": True, "detail": upload_count})

    manifest_counts = manifest.get("counts") or {}
    for key in ("users", "quizzes", "attempts"):
        if key in export_counts and key in manifest_counts and int(manifest_counts[key]) != int(export_counts[key]):
            warnings.append(f"Manifest {key} count {manifest_counts[key]} differs from exports {export_counts[key]}")
    for warning in manifest.get("warnings") or []:
        if warning not in warnings:
            warnings.append(warning)
    if manifest.get("unsupported"):
        warnings.append("Unsupported tables preserved in database snapshot: " + ", ".join(manifest["unsupported"]))
    return {"ok": not errors, "checks": checks, "errors": errors, "warnings": warnings, "counts": export_counts}


# ───────────────────────── importer ─────────────────────────


def _destination_paths() -> tuple[Path, Path, Path]:
    url = settings.database_url
    if not url.startswith("sqlite:///") or url.endswith(":memory:"):
        raise RuntimeError("update.sh currently supports file-based SQLite databases only.")
    db_path = Path(url[len("sqlite:///"):]).expanduser()
    if not db_path.is_absolute():
        db_path = (Path.cwd() / db_path).resolve()
    return db_path, settings.backup_dir, settings.upload_dir


def _backup_destination(db_path: Path, backup_dir: Path) -> Path | None:
    if not db_path.exists():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"quizforge-pre-import-{_stamp()}.db"
    index = 1
    while target.exists():
        target = backup_dir / f"quizforge-pre-import-{_stamp()}-{index}.db"
        index += 1
    src = sqlite3.connect(str(db_path))
    try:
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return target


def _merge_user_storage(dest_raw: Any, src_raw: Any) -> dict[str, Any]:
    dest = _read_json_text(dest_raw, {})
    src = _read_json_text(src_raw, {})
    if not isinstance(dest, dict):
        dest = {}
    if not isinstance(src, dict):
        return dest
    merged = dict(dest)
    for key, value in src.items():
        if key not in merged or merged[key] in (None, "", [], {}):
            merged[key] = value
        elif isinstance(merged[key], list) and isinstance(value, list):
            seen = {json.dumps(x, sort_keys=True, default=str) for x in merged[key]}
            for item in value:
                sig = json.dumps(item, sort_keys=True, default=str)
                if sig not in seen:
                    merged[key].append(item)
                    seen.add(sig)
        elif isinstance(merged[key], dict) and isinstance(value, dict):
            sub = dict(merged[key])
            for k, v in value.items():
                sub.setdefault(k, v)
            merged[key] = sub
    return merged


def _merge_sqlite_into_destination(source_db: Path, dest_db: Path) -> dict[str, Any]:
    from app.db import init_db
    from app.services.quizzes import new_id

    init_db()
    src = _sqlite_ro(source_db)
    dst = sqlite3.connect(str(dest_db), timeout=30)
    dst.row_factory = sqlite3.Row
    dst.execute("PRAGMA foreign_keys=ON")
    summary: dict[str, Any] = {
        "imported": {k: 0 for k in ("users", "user_storage", "quizzes", "questions", "attempts", "likes", "activity", "oauth_accounts", "password_resets")},
        "duplicates": {k: 0 for k in ("users", "quizzes", "attempts", "likes", "activity", "oauth_accounts", "password_resets")},
        "skipped": {},
        "warnings": [],
        "unsupported": [],
    }
    try:
        def table_cols(conn: sqlite3.Connection, table: str) -> list[str]:
            return [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]

        def table_exists(conn: sqlite3.Connection, table: str) -> bool:
            return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None

        def table_info(conn: sqlite3.Connection, table: str) -> list[tuple]:
            return [tuple(row) for row in conn.execute(f'PRAGMA table_info("{table}")')]

        def default_value(name: str, col_type: str) -> Any:
            typ = (col_type or "").upper()
            if "DATETIME" in typ or "TIMESTAMP" in typ or "DATE" in typ or name.endswith("_at"):
                return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
            if "BOOL" in typ or "INT" in typ:
                return 0
            if "REAL" in typ or "FLOAT" in typ or "NUM" in typ:
                return 0
            if "JSON" in typ:
                return "[]" if name.endswith("s") else "{}"
            return ""

        def insert_row(conn: sqlite3.Connection, table: str, data: dict[str, Any], *, preserve_id: bool = True) -> int | None:
            info = table_info(conn, table)
            all_cols = [col[1] for col in info]

            def attempt(include_id: bool) -> int | None:
                row = dict(data)
                for _, name, col_type, notnull, dflt, pk in info:
                    if pk or name in row:
                        continue
                    if not include_id and name == "id":
                        continue
                    if notnull and dflt is None:
                        row[name] = default_value(name, col_type)
                cols = [c for c in all_cols if c in row and (include_id or c != "id")]
                if not cols:
                    return None
                values = [row[c] for c in cols]
                placeholders = ",".join("?" for _ in cols)
                col_sql = ",".join(f'"{c}"' for c in cols)
                cur = conn.execute(f'INSERT INTO "{table}" ({col_sql}) VALUES ({placeholders})', values)
                return int(cur.lastrowid) if cur.lastrowid is not None else None

            try:
                return attempt(preserve_id)
            except sqlite3.IntegrityError:
                if preserve_id and "id" in data:
                    return attempt(False)
                raise

        src_tables = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        unsupported = []
        for table in src_tables:
            if table in CORE_TABLES:
                continue
            try:
                count = src.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
            except sqlite3.Error:
                count = 0
            if count:
                unsupported.append(table)
        if unsupported:
            summary["unsupported"] = unsupported
            summary["warnings"].append(
                "These source tables are preserved in the backup but not merged by this version: " + ", ".join(unsupported)
            )
        dst.execute("BEGIN IMMEDIATE")
        try:
            # users
            user_map: dict[int, int] = {}
            user_cols = table_cols(dst, "users")
            if "users" in src_tables:
                for row in src.execute("SELECT * FROM users ORDER BY id"):
                    data = dict(row)
                    source_id = int(data.get("id") or 0)
                    username = str(data.get("username") or "").strip()
                    email = (str(data.get("email")).strip().lower() if data.get("email") else None)
                    existing = None
                    if username:
                        existing = dst.execute("SELECT * FROM users WHERE lower(username)=lower(?)", (username,)).fetchone()
                    if existing is None and email:
                        existing = dst.execute("SELECT * FROM users WHERE lower(email)=lower(?)", (email,)).fetchone()
                    if existing is not None:
                        dest_id = int(existing["id"])
                        # Fill only empty fields; never overwrite existing account data.
                        updates: dict[str, Any] = {}
                        for field in ("display_name", "bio", "avatar_url", "password_hash"):
                            if field in user_cols and not existing[field] and data.get(field):
                                updates[field] = data[field]
                        if email and not existing["email"]:
                            clash = dst.execute("SELECT id FROM users WHERE lower(email)=lower(?) AND id<>?", (email, dest_id)).fetchone()
                            if not clash:
                                updates["email"] = email
                        if data.get("is_admin") and not existing["is_admin"]:
                            updates["is_admin"] = 1
                        if data.get("email_verified") and not existing["email_verified"]:
                            updates["email_verified"] = 1
                        if updates:
                            sets = ",".join(f'"{k}"=?' for k in updates)
                            dst.execute(f'UPDATE users SET {sets} WHERE id=?', [*updates.values(), dest_id])
                        user_map[source_id] = dest_id
                        summary["duplicates"]["users"] += 1
                        continue
                    payload = {c: data[c] for c in user_cols if c in data}
                    if "id" in payload and dst.execute("SELECT 1 FROM users WHERE id=?", (payload["id"],)).fetchone():
                        payload.pop("id", None)
                    try:
                        inserted_id = insert_row(dst, "users", payload)
                    except sqlite3.IntegrityError as exc:
                        summary["warnings"].append(f"Could not import user {username}: {exc}")
                        continue
                    if inserted_id is None:
                        continue
                    user_map[source_id] = int(inserted_id)
                    summary["imported"]["users"] += 1

            # user_storage
            if "user_storage" in src_tables:
                for row in src.execute("SELECT * FROM user_storage"):
                    data = dict(row)
                    dest_uid = user_map.get(int(data.get("user_id") or 0))
                    if not dest_uid:
                        continue
                    existing = dst.execute("SELECT data FROM user_storage WHERE user_id=?", (dest_uid,)).fetchone()
                    if existing is None:
                        insert_row(
                            dst,
                            "user_storage",
                            {
                                "user_id": dest_uid,
                                "data": json.dumps(_read_json_text(data.get("data"), {}), ensure_ascii=False),
                                "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f"),
                            },
                            preserve_id=False,
                        )
                        summary["imported"]["user_storage"] += 1
                    else:
                        merged = _merge_user_storage(existing["data"], data.get("data"))
                        dst.execute(
                            "UPDATE user_storage SET data=? WHERE user_id=?",
                            (json.dumps(merged, ensure_ascii=False), dest_uid),
                        )

            # quizzes + questions
            quiz_map: dict[str, str] = {}
            imported_quiz_ids: set[str] = set()
            if "quizzes" in src_tables:
                for row in src.execute("SELECT * FROM quizzes ORDER BY created_at"):
                    data = dict(row)
                    source_qid = str(data.get("id") or "")
                    owner = user_map.get(int(data.get("owner_id") or 0))
                    if not source_qid or not owner:
                        summary["warnings"].append(f"Skipped quiz without a mapped owner: {source_qid}")
                        continue
                    existing = dst.execute("SELECT id FROM quizzes WHERE id=?", (source_qid,)).fetchone()
                    if existing is not None:
                        quiz_map[source_qid] = str(existing["id"])
                        summary["duplicates"]["quizzes"] += 1
                        continue
                    payload = {c: data[c] for c in table_cols(dst, "quizzes") if c in data}
                    payload["owner_id"] = owner
                    payload["id"] = source_qid
                    payload.setdefault("legacy_id", source_qid)
                    if not payload.get("share_slug"):
                        payload["share_slug"] = source_qid
                    slug = str(payload.get("share_slug"))
                    if dst.execute("SELECT 1 FROM quizzes WHERE share_slug=?", (slug,)).fetchone():
                        payload["share_slug"] = f"{slug}-import-{uuid.uuid4().hex[:6]}"
                    try:
                        insert_row(dst, "quizzes", payload, preserve_id=True)
                    except sqlite3.IntegrityError:
                        payload["id"] = new_id()
                        payload["legacy_id"] = source_qid
                        payload["share_slug"] = f"import-{uuid.uuid4().hex[:10]}"
                        try:
                            insert_row(dst, "quizzes", payload, preserve_id=True)
                        except sqlite3.IntegrityError as exc2:
                            summary["warnings"].append(f"Could not import quiz {source_qid}: {exc2}")
                            continue
                    quiz_map[source_qid] = str(payload["id"])
                    imported_quiz_ids.add(str(payload["id"]))
                    summary["imported"]["quizzes"] += 1

            if "questions" in src_tables:
                q_cols = table_cols(dst, "questions")
                for row in src.execute("SELECT * FROM questions ORDER BY id"):
                    data = dict(row)
                    mapped_quiz = quiz_map.get(str(data.get("quiz_id") or ""))
                    if not mapped_quiz or mapped_quiz not in imported_quiz_ids:
                        continue
                    payload = {c: data[c] for c in q_cols if c in data}
                    payload["quiz_id"] = mapped_quiz
                    try:
                        insert_row(dst, "questions", payload, preserve_id=True)
                        summary["imported"]["questions"] += 1
                    except sqlite3.IntegrityError as exc:
                        summary["warnings"].append(f"Could not import question {data.get('id')}: {exc}")

            # attempts
            if "attempts" in src_tables:
                cols = table_cols(dst, "attempts")
                for row in src.execute("SELECT * FROM attempts ORDER BY created_at"):
                    data = dict(row)
                    dest_uid = user_map.get(int(data.get("user_id") or 0))
                    if not dest_uid:
                        continue
                    aid = str(data.get("id") or "")
                    if aid and dst.execute("SELECT 1 FROM attempts WHERE id=?", (aid,)).fetchone():
                        summary["duplicates"]["attempts"] += 1
                        continue
                    payload = {c: data[c] for c in cols if c in data}
                    payload["user_id"] = dest_uid
                    src_qid = str(data.get("quiz_id") or "")
                    mapped_quiz = quiz_map.get(src_qid) if src_qid else None
                    if mapped_quiz:
                        payload["quiz_id"] = mapped_quiz
                    elif src_qid and dst.execute("SELECT 1 FROM quizzes WHERE id=?", (src_qid,)).fetchone():
                        payload["quiz_id"] = src_qid
                    else:
                        payload["quiz_id"] = None
                    if not payload.get("id"):
                        payload["id"] = "att_import_" + uuid.uuid4().hex[:20]
                    try:
                        insert_row(dst, "attempts", payload, preserve_id=True)
                        summary["imported"]["attempts"] += 1
                    except sqlite3.IntegrityError as exc:
                        summary["warnings"].append(f"Could not import attempt {aid}: {exc}")

            # likes
            if "likes" in src_tables:
                cols = table_cols(dst, "likes")
                for row in src.execute("SELECT * FROM likes ORDER BY id"):
                    data = dict(row)
                    dest_uid = user_map.get(int(data.get("user_id") or 0))
                    dest_qid = quiz_map.get(str(data.get("quiz_id") or ""))
                    if not dest_uid or not dest_qid:
                        continue
                    if dst.execute("SELECT 1 FROM likes WHERE user_id=? AND quiz_id=?", (dest_uid, dest_qid)).fetchone():
                        summary["duplicates"]["likes"] += 1
                        continue
                    payload = {c: data[c] for c in cols if c in data}
                    payload["user_id"] = dest_uid
                    payload["quiz_id"] = dest_qid
                    try:
                        insert_row(dst, "likes", payload, preserve_id=True)
                        summary["imported"]["likes"] += 1
                    except sqlite3.IntegrityError:
                        summary["duplicates"]["likes"] += 1

            # activity
            if "activity" in src_tables:
                cols = table_cols(dst, "activity")
                for row in src.execute("SELECT * FROM activity ORDER BY id"):
                    data = dict(row)
                    dest_uid = user_map.get(int(data.get("user_id") or 0))
                    if not dest_uid:
                        continue
                    existing = dst.execute(
                        "SELECT 1 FROM activity WHERE user_id=? AND kind=? AND message=? AND created_at=?",
                        (dest_uid, data.get("kind"), data.get("message"), data.get("created_at")),
                    ).fetchone()
                    if existing:
                        summary["duplicates"]["activity"] += 1
                        continue
                    payload = {c: data[c] for c in cols if c in data}
                    payload["user_id"] = dest_uid
                    try:
                        insert_row(dst, "activity", payload, preserve_id=True)
                        summary["imported"]["activity"] += 1
                    except sqlite3.IntegrityError:
                        summary["duplicates"]["activity"] += 1

            # oauth accounts
            if "oauth_accounts" in src_tables:
                cols = table_cols(dst, "oauth_accounts")
                for row in src.execute("SELECT * FROM oauth_accounts ORDER BY id"):
                    data = dict(row)
                    dest_uid = user_map.get(int(data.get("user_id") or 0))
                    if not dest_uid:
                        continue
                    if dst.execute(
                        "SELECT 1 FROM oauth_accounts WHERE provider=? AND provider_user_id=?",
                        (data.get("provider"), data.get("provider_user_id")),
                    ).fetchone():
                        summary["duplicates"]["oauth_accounts"] += 1
                        continue
                    payload = {c: data[c] for c in cols if c in data}
                    payload["user_id"] = dest_uid
                    try:
                        insert_row(dst, "oauth_accounts", payload, preserve_id=True)
                        summary["imported"]["oauth_accounts"] += 1
                    except sqlite3.IntegrityError:
                        summary["duplicates"]["oauth_accounts"] += 1

            # password resets
            if "password_resets" in src_tables:
                cols = table_cols(dst, "password_resets")
                for row in src.execute("SELECT * FROM password_resets"):
                    data = dict(row)
                    dest_uid = user_map.get(int(data.get("user_id") or 0))
                    if not dest_uid:
                        continue
                    token_hash = data.get("token_hash")
                    if token_hash and dst.execute("SELECT 1 FROM password_resets WHERE token_hash=?", (token_hash,)).fetchone():
                        summary["duplicates"]["password_resets"] += 1
                        continue
                    payload = {c: data[c] for c in cols if c in data}
                    payload["user_id"] = dest_uid
                    try:
                        insert_row(dst, "password_resets", payload, preserve_id=False)
                        summary["imported"]["password_resets"] += 1
                    except sqlite3.IntegrityError:
                        summary["duplicates"]["password_resets"] += 1

            dst.commit()
        except Exception:
            dst.rollback()
            raise
    finally:
        src.close()
        dst.close()

    # Validate mapped records exist in destination.
    check_conn = sqlite3.connect(str(dest_db), timeout=30)
    try:
        check_conn.row_factory = sqlite3.Row
        integrity = check_conn.execute("PRAGMA integrity_check").fetchone()[0]
        totals = {
            table: check_conn.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
            for table in ("users", "quizzes", "attempts", "likes", "activity")
        }
    finally:
        check_conn.close()
    summary["validation"] = {"ok": integrity == "ok", "integrity": integrity, "totals": totals}
    if integrity != "ok":
        summary["warnings"].append(f"Destination integrity check returned: {integrity}")
    return summary


def _import_legacy_directory(legacy_dir: Path, upload_dir: Path, uploads_source: Path | None = None) -> dict[str, Any]:
    from app.migrate import migrate_legacy
    from app.db import SessionLocal
    from sqlalchemy import select
    from app import models

    summary = migrate_legacy(legacy_dir)
    copied = {"copied": 0, "unchanged": 0, "renamed": 0}
    if uploads_source and uploads_source.is_dir():
        copied = _copy_tree_no_overwrite(uploads_source, upload_dir)
    elif (legacy_dir / "avatars").is_dir():
        copied = _copy_tree_no_overwrite(legacy_dir / "avatars", upload_dir / "avatars")
    # Verify imported users and totals through the app's session.
    db = SessionLocal()
    try:
        users = db.scalars(select(models.User)).all()
        usernames = {u.username.lower() for u in users}
        legacy_users = []
        for child in sorted(legacy_dir.iterdir()) if legacy_dir.is_dir() else []:
            account = _read_json(child / "account.json", None) if child.is_dir() else None
            if isinstance(account, dict):
                legacy_users.append(str(account.get("username") or child.name).lower())
        missing = [name for name in legacy_users if name not in usernames]
        totals = {
            "users": len(users),
            "quizzes": len(db.scalars(select(models.Quiz)).all()),
            "attempts": len(db.scalars(select(models.Attempt)).all()),
            "likes": len(db.scalars(select(models.Like)).all()),
            "activity": len(db.scalars(select(models.Activity)).all()),
        }
    finally:
        db.close()
    return {
        "migrate": summary,
        "uploads": copied,
        "validation": {"ok": not missing and not summary.get("error"), "missingUsers": missing, "totals": totals},
    }


def _legacy_tree_from_json(json_path: Path, data: Any) -> Path:
    """Rebuild a temporary legacy V2 data tree from structured JSON exports."""
    tmp = Path(tempfile.mkdtemp(prefix="qf-json-import-"))
    users_raw: list[Any] = []
    if isinstance(data, list):
        users_raw = data
    elif isinstance(data, dict):
        if isinstance(data.get("users"), list):
            users_raw = data["users"]
        elif data.get("format") == BACKUP_FORMAT:
            raise RuntimeError("Pass the backup folder (containing manifest.json), not manifest.json itself.")
    if not users_raw:
        raise RuntimeError("JSON file does not contain a list of users.")

    sibling_quizzes = _read_json(json_path.parent / "quizzes.json", [])
    sibling_results = _read_json(json_path.parent / "results.json", {})
    sibling_settings = _read_json(json_path.parent / "settings.json", {})
    sibling_tokens = _read_json(json_path.parent / "reset_tokens.json", {})
    if isinstance(data, dict):
        sibling_quizzes = data.get("quizzes", sibling_quizzes)
        sibling_results = data.get("results", sibling_results)
        sibling_settings = data.get("settings", sibling_settings)
        sibling_tokens = data.get("reset_tokens", sibling_tokens)
    if not isinstance(sibling_quizzes, list):
        sibling_quizzes = []
    if not isinstance(sibling_results, dict):
        sibling_results = {}
    if not isinstance(sibling_settings, dict):
        sibling_settings = {}

    admins = sibling_settings.get("admins") if isinstance(sibling_settings.get("admins"), list) else []
    _write_json(tmp / "admins.json", admins)
    _write_json(tmp / "reset_tokens.json", sibling_tokens or {})
    user_dirs: dict[str, Path] = {}
    for raw in users_raw:
        if not isinstance(raw, dict):
            continue
        account = raw.get("account") if isinstance(raw.get("account"), dict) else None
        if account is None:
            account = raw.get("rawAccount") if isinstance(raw.get("rawAccount"), dict) else None
        username = str((account or {}).get("username") or raw.get("username") or "").strip()
        if not username:
            continue
        if account is None:
            account = {
                "username": username,
                "displayName": raw.get("displayName") or username,
                "email": raw.get("email") or "",
                "joinedAt": raw.get("joinedAt") or raw.get("created_at"),
                "passwordHash": raw.get("passwordHash") or raw.get("password_hash"),
                "password_hash": raw.get("password_hash"),
                "salt": raw.get("salt"),
                "hashAlgorithm": raw.get("hashAlgorithm"),
            }
        storage = raw.get("storage") if isinstance(raw.get("storage"), dict) else {}
        user_dir = tmp / username
        user_dir.mkdir(parents=True, exist_ok=True)
        _write_json(user_dir / "account.json", account)
        _write_json(user_dir / "storage.json", storage)
        user_dirs[username.lower()] = user_dir

    for quiz in sibling_quizzes:
        if not isinstance(quiz, dict):
            continue
        owner = str(quiz.get("ownerUsername") or quiz.get("username") or "").strip().lower()
        if owner not in user_dirs:
            continue
        storage_path = user_dirs[owner] / "storage.json"
        storage = _read_json(storage_path, {}) or {}
        raw_quiz = {k: v for k, v in quiz.items() if k not in {"ownerUsername", "questions"}}
        if "questions" in quiz and isinstance(quiz["questions"], list) and quiz["questions"]:
            converted = []
            for q in quiz["questions"]:
                if not isinstance(q, dict):
                    continue
                if "q" in q or "prompt" in q:
                    converted.append(q)
                else:
                    converted.append(
                        {
                            "q": q.get("prompt") or q.get("q") or "",
                            "options": q.get("options") or [],
                            "correct": q.get("correct"),
                            "type": q.get("qtype") or q.get("type") or "mcq",
                            "explanation": q.get("explanation") or "",
                            "image": q.get("image") or "",
                        }
                    )
            raw_quiz["questions"] = converted
        existing_quizzes = storage.setdefault("quizzes", [])
        existing_ids = {str(q.get("id")) for q in existing_quizzes if isinstance(q, dict)}
        if str(raw_quiz.get("id")) not in existing_ids:
            existing_quizzes.append(raw_quiz)
        _write_json(storage_path, storage)

    for key, storage_key in (("attempts", "attempts"), ("likes", "likes"), ("activity", "activity")):
        for item in sibling_results.get(key, []) if isinstance(sibling_results.get(key), list) else []:
            if not isinstance(item, dict):
                continue
            owner = str(item.get("username") or item.get("ownerUsername") or "").strip().lower()
            if owner not in user_dirs:
                continue
            storage_path = user_dirs[owner] / "storage.json"
            storage = _read_json(storage_path, {}) or {}
            record = {k: v for k, v in item.items() if k not in {"username", "ownerUsername"}}
            if key == "likes":
                quiz_id = str(item.get("quizId") or item.get("quiz_id") or "")
                if quiz_id and quiz_id not in storage.setdefault("likes", []):
                    storage["likes"].append(quiz_id)
            else:
                items = storage.setdefault(storage_key, [])
                if key == "attempts":
                    sig = (str(record.get("quizId") or ""), str(record.get("date") or ""), str(record.get("score") or ""), str(record.get("total") or ""))
                    existing = {
                        (str(x.get("quizId") or ""), str(x.get("date") or ""), str(x.get("score") or ""), str(x.get("total") or ""))
                        for x in items if isinstance(x, dict)
                    }
                    if sig not in existing:
                        items.append(record)
                elif key == "activity":
                    sig = (str(record.get("text") or ""), str(record.get("ts") or ""))
                    existing = {(str(x.get("text") or ""), str(x.get("ts") or "")) for x in items if isinstance(x, dict)}
                    if sig not in existing:
                        items.append(record)
                else:
                    items.append(record)
            _write_json(storage_path, storage)
    return tmp


def _import_package(package: Path, db_path: Path, backup_dir: Path, upload_dir: Path, *, already_backed_up: bool = False) -> dict[str, Any]:
    manifest = _read_json(package / "manifest.json", None)
    if not isinstance(manifest, dict) or manifest.get("format") != BACKUP_FORMAT:
        raise RuntimeError("Not a QuizForge backup package (manifest.json missing or invalid).")
    validation = validate_package(package)
    backup_path = None if already_backed_up else _backup_destination(db_path, backup_dir)
    db_snapshot = package / "database" / "quizforge.db"
    legacy_dir = package / "legacy"
    uploads_source = package / "uploads"
    if db_snapshot.is_file():
        result = _merge_sqlite_into_destination(db_snapshot, db_path)
        upload_counts = _copy_tree_no_overwrite(uploads_source, upload_dir) if uploads_source.is_dir() else {"copied": 0, "unchanged": 0, "renamed": 0}
        result["method"] = "sqlite-database"
    elif legacy_dir.is_dir() and any(legacy_dir.iterdir()):
        result = _import_legacy_directory(legacy_dir, upload_dir, uploads_source if uploads_source.is_dir() else None)
        result["method"] = "legacy-v2"
    else:
        # Rebuild from structured exports when no raw tree/db snapshot exists.
        users = _read_json(package / "exports" / "users.json", [])
        tmp = _legacy_tree_from_json(package / "exports" / "users.json", users)
        try:
            result = _import_legacy_directory(tmp, upload_dir, uploads_source if uploads_source.is_dir() else None)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        result["method"] = "json-exports"
    result["packageValidation"] = validation
    result["backup"] = str(backup_path) if backup_path else None
    result["manifestCounts"] = manifest.get("counts", {})
    return result


def _import_json_file(json_path: Path, db_path: Path, backup_dir: Path, upload_dir: Path, *, already_backed_up: bool = False) -> dict[str, Any]:
    data = _read_json(json_path, None)
    if data is None:
        raise RuntimeError(f"Could not read JSON file: {json_path}")
    if isinstance(data, dict) and data.get("format") == BACKUP_FORMAT:
        return _import_package(json_path.parent, db_path, backup_dir, upload_dir, already_backed_up=already_backed_up)
    backup_path = None if already_backed_up else _backup_destination(db_path, backup_dir)
    tmp = _legacy_tree_from_json(json_path, data)
    try:
        result = _import_legacy_directory(tmp, upload_dir)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    result["method"] = "json-file"
    result["backup"] = str(backup_path) if backup_path else None
    return result


def _print_export_report(manifest: dict[str, Any], output: Path) -> None:
    counts = manifest.get("counts", {})
    validation = manifest.get("validation", {})
    print("\nBackup package created:")
    print(f"  {output}")
    print("  Contents:")
    for key in ("users", "quizzes", "questions", "attempts", "likes", "activity", "uploads", "resetTokens"):
        print(f"    {key:12s} {counts.get(key, 0)}")
    if manifest.get("unsupported"):
        print("  Unsupported data preserved but not imported automatically:")
        print("    " + ", ".join(manifest["unsupported"]))
    for warning in manifest.get("warnings") or []:
        print(f"  warning: {warning}")
    print(f"  Validation: {'OK' if validation.get('ok') else 'FAILED'}")
    for error in validation.get("errors") or []:
        print(f"    error: {error}")


def _print_import_report(result: dict[str, Any]) -> None:
    print("\nImport report:")
    if result.get("backup"):
        print(f"  Destination backup: {result['backup']}")
    if "method" in result:
        print(f"  Method: {result['method']}")
    if "imported" in result:
        for key, value in result["imported"].items():
            if value:
                print(f"    imported {key}: {value}")
        for key, value in result.get("duplicates", {}).items():
            if value:
                print(f"    duplicates skipped/merged {key}: {value}")
    if "migrate" in result:
        for key, value in result["migrate"].items():
            print(f"    {key}: {value}")
    if "uploads" in result and isinstance(result["uploads"], dict):
        print(f"    uploads: {result['uploads']}")
    for warning in result.get("warnings") or []:
        print(f"  warning: {warning}")
    validation = result.get("validation") or {}
    print(f"  Validation: {'OK' if validation.get('ok') else 'FAILED'}")
    if validation.get("totals"):
        print(f"  Destination totals: {validation['totals']}")
    if validation.get("missingUsers"):
        print(f"  Missing users: {validation['missingUsers']}")
    for error in validation.get("errors") or []:
        print(f"    error: {error}")


def import_source(source: Path, *, yes: bool = False) -> dict[str, Any]:
    source = source.expanduser().resolve()
    if not source.exists():
        raise RuntimeError(f"Source does not exist: {source}")
    db_path, backup_dir, upload_dir = _destination_paths()
    print(f"Destination database: {db_path}")
    print(f"Destination uploads:  {upload_dir}")
    print(f"Destination backups:  {backup_dir}")

    # Backup destination first (before any writes).
    backup_path = _backup_destination(db_path, backup_dir)
    if backup_path:
        print(f"Backed up current database to: {backup_path}")
    else:
        print("No existing destination database yet; a new one will be created after import.")

    if source.is_dir() and (source / "manifest.json").is_file():
        manifest = _read_json(source / "manifest.json", {})
        if manifest.get("format") == BACKUP_FORMAT:
            result = _import_package(source, db_path, backup_dir, upload_dir, already_backed_up=True)
            _print_import_report(result)
            return result
    if source.is_file() and source.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
        with tempfile.TemporaryDirectory(prefix="qf-db-import-") as tmp:
            package = Path(tmp) / "package"
            manifest = export_backup(source, package)
            if not manifest.get("validation", {}).get("ok"):
                raise RuntimeError("Source database validation failed; nothing was imported.")
            result = _import_package(package, db_path, backup_dir, upload_dir, already_backed_up=True)
        _print_import_report(result)
        return result
    if source.is_file() and source.suffix.lower() == ".json":
        result = _import_json_file(source, db_path, backup_dir, upload_dir, already_backed_up=True)
        _print_import_report(result)
        return result
    if source.is_dir():
        with tempfile.TemporaryDirectory(prefix="qf-folder-import-") as tmp:
            package = Path(tmp) / "package"
            manifest = export_backup(source, package)
            if not manifest.get("validation", {}).get("ok"):
                raise RuntimeError("Old installation validation failed; nothing was imported.")
            result = _import_package(package, db_path, backup_dir, upload_dir, already_backed_up=True)
        _print_import_report(result)
        return result
    raise RuntimeError("Unsupported source. Provide an old QuizForge folder, a .db file, a JSON file, or a backup package folder.")


# ───────────────────────── CLI ─────────────────────────


def _prompt_path(prompt: str) -> Path:
    while True:
        raw = input(prompt).strip().strip('"').strip("'")
        if not raw:
            print("Please enter a path (or press Ctrl+C to cancel).")
            continue
        path = Path(raw).expanduser()
        if path.exists():
            return path.resolve()
        print(f"Path not found: {path}")


def _cli_export(args: argparse.Namespace) -> int:
    print("QuizForge upgrade — export an old installation into a portable backup package.")
    print("The original folder is only read; nothing in it is changed.\n")
    source: Path | None = Path(args.source).expanduser() if args.source else None
    if source is None:
        found = discover_sources(Path(args.search_root).expanduser() if args.search_root else None)
        if found:
            print("Found possible old QuizForge installations:")
            for i, info in enumerate(found, 1):
                print(f"  {i}. {info['root']}  [{info['kind']}]")
            if len(found) == 1:
                choice = input("Use this folder? [Y/n]: ").strip().lower()
                if choice in {"", "y", "yes"}:
                    source = Path(found[0]["root"])
            if source is None:
                raw = input("Choose a number or enter another path: ").strip()
                if raw.isdigit() and 1 <= int(raw) <= len(found):
                    source = Path(found[int(raw) - 1]["root"])
                elif raw:
                    source = Path(raw).expanduser()
        if source is None:
            source = _prompt_path("Old QuizForge folder path: ")
    if not source.exists():
        print(f"Error: path not found: {source}", file=sys.stderr)
        return 1
    output = Path(args.output).expanduser() if args.output else Path.cwd() / f"quizforge-backup-{_stamp()}"
    if output.exists() and any(output.iterdir()):
        print(f"Error: output folder already exists and is not empty: {output}", file=sys.stderr)
        return 1
    print(f"Source: {source}")
    print(f"Output: {output}")
    try:
        manifest = export_backup(source, output)
    except Exception as exc:
        print(f"Export failed: {exc}", file=sys.stderr)
        return 1
    _print_export_report(manifest, output)
    if not manifest.get("validation", {}).get("ok"):
        print("Export validation failed — review the errors above.", file=sys.stderr)
        return 1
    print("\nDone. Keep this backup package safe. To import it, run ./update.sh and choose this folder.")
    return 0


def _cli_import(args: argparse.Namespace) -> int:
    print("QuizForge update — import an old installation or backup into this version.")
    print("A backup of the current database is made before anything is imported.")
    print("Existing data is never deleted or overwritten.\n")
    raw_source = args.source
    if not raw_source:
        raw_source = input("Old QuizForge folder, .db file, JSON file, or backup package path: ").strip().strip('"').strip("'")
    if not raw_source:
        print("No source provided.", file=sys.stderr)
        return 1
    source = Path(raw_source).expanduser()
    if not source.exists():
        print(f"Error: path not found: {source}", file=sys.stderr)
        return 1
    if not args.yes:
        print(f"\nReady to import from: {source.resolve()}")
        print("Your current database will be backed up first; existing records will be preserved.")
        answer = input("Type YES to continue: ").strip()
        if answer != "YES":
            print("Import cancelled. Nothing was changed.")
            return 1
    try:
        result = import_source(source, yes=True)
    except Exception as exc:
        print(f"Import failed: {exc}", file=sys.stderr)
        print("Your existing data is unchanged (a pre-import backup may have been created).", file=sys.stderr)
        return 1
    if not (result.get("validation") or {}).get("ok"):
        print("Import validation failed — review the report above.", file=sys.stderr)
        return 1
    print("\nDone. Start QuizForge with ./run.sh and sign in with your existing account.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export/import QuizForge installations and backups")
    sub = parser.add_subparsers(dest="command", required=True)
    p_export = sub.add_parser("export", help="Export an old QuizForge installation to a backup package")
    p_export.add_argument("--source", "-s", help="Old QuizForge folder or .db file")
    p_export.add_argument("--output", "-o", help="Backup package output folder")
    p_export.add_argument("--search-root", help="Folder to search for old installations")
    p_import = sub.add_parser("import", help="Import an old installation, .db, JSON or backup package")
    p_import.add_argument("--source", "-s", help="Old folder, .db, JSON, or backup package folder")
    p_import.add_argument("--yes", "-y", action="store_true", help="Skip the confirmation prompt")
    args = parser.parse_args(argv)
    if args.command == "export":
        return _cli_export(args)
    if args.command == "import":
        return _cli_import(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
