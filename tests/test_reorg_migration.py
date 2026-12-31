"""Repository reorganisation and upgrade/update migration script tests."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from app.security import verify_password

ROOT = Path(__file__).resolve().parent.parent


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _legacy_tree(base: Path) -> Path:
    data = base / "old-quizforge" / "data"
    salt = "0123456789abcdef"
    password = "legacy-pass"
    _write_json(data / "admins.json", ["Legacy_User"])
    _write_json(data / "reset_tokens.json", {"tok123": {"identity": "legacy_user", "expires": 4102444800}})
    _write_json(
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
    _write_json(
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
                        {"q": "Old question?", "options": ["A", "B", "C", "D"], "correct": 2, "type": "mcq"}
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
            "activity": [{"type": "play", "text": 'Played <strong>"Legacy quiz"</strong>', "ts": 1_700_000_200_000}],
            "scores": [100],
            "progress": [],
            "settings": {"theme": "dark"},
            "streak": {"days": ["2026-12-26"]},
        },
    )
    (data / "avatars").mkdir(parents=True)
    (data / "avatars" / "Legacy_User.png").write_bytes(b"PNGFAKE")
    return data


def _env(tmp_path: Path, name: str = "dest") -> dict[str, str]:
    dest = tmp_path / name
    dest.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "PYTHON": sys.executable,
            "APP_ENV": "development",
            "DATABASE_URL": f"sqlite:///{dest / 'quizforge.db'}",
            "UPLOAD_DIR": str(dest / "uploads"),
            "BACKUP_DIR": str(dest / "backups"),
            "SESSION_SECRET": "test-secret",
            "ADMIN_EMAILS": "",
            "MIGRATE_ON_START": "false",
            "AI_PROVIDER_ORDER": "openrouter,gemini,ollama",
            "OPENROUTER_API_KEY": "",
            "GEMINI_API_KEY": "",
        }
    )
    return env


def _run_script(script: str, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["sh", str(ROOT / script), *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_new_repository_layout_and_paths():
    for folder in (
        "website/templates",
        "website/static/css",
        "website/static/js",
        "database-updates/versions",
        "improvement-list/ui-bugs-and-screenshots",
        "improvement-list/ideas",
        "improvement-list/requested-features",
        "improvement-list/completed",
        "app/accounts",
        "data/database",
        "data/uploads",
        "data/backups",
        "data/logs",
    ):
        assert (ROOT / folder).is_dir(), folder
    for old in ("templates", "static", "migrations", "var", "screenshots"):
        assert not (ROOT / old).exists(), old
    assert (ROOT / "website" / "templates" / "index.html").is_file()
    assert (ROOT / "website" / "static" / "js" / "app.js").is_file()
    assert (ROOT / "database-updates" / "alembic.ini").is_file()
    assert (ROOT / "database-updates" / "env.py").is_file()
    assert (ROOT / "upgrade.sh").is_file() and (ROOT / "update.sh").is_file()
    assert os.access(ROOT / "upgrade.sh", os.X_OK) and os.access(ROOT / "update.sh", os.X_OK)
    for module in ("auth.py", "oauth.py", "api_auth.py", "api_oauth.py", "migration.py"):
        assert (ROOT / "app" / "accounts" / module).is_file(), module
    for old_module in ("app/auth.py", "app/oauth.py", "app/api/auth.py", "app/api/oauth.py"):
        assert not (ROOT / old_module).exists(), old_module
    gitignore = (ROOT / ".gitignore").read_text()
    assert "data/" in gitignore
    assert "\nscreenshots/\n" not in "\n" + gitignore
    readme = (ROOT / "README.md").read_text()
    for token in ("website/", "database-updates/", "improvement-list/", "data/", "app/accounts/", "upgrade.sh", "update.sh"):
        assert token in readme, token
    assert (ROOT / "improvement-list" / "README.md").is_file()
    # Alembic config resolves the moved migrations folder.
    heads = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "database-updates/alembic.ini", "heads"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert heads.returncode == 0, heads.stderr
    assert "f39633c8b4f3 (head)" in heads.stdout


def test_export_and_import_legacy_installation(tmp_path):
    data = _legacy_tree(tmp_path)
    account_before = (data / "Legacy_User" / "account.json").read_bytes()
    storage_before = (data / "Legacy_User" / "storage.json").read_bytes()
    avatar_before = (data / "avatars" / "Legacy_User.png").read_bytes()

    backup = tmp_path / "backup-package"
    export = _run_script("upgrade.sh", ["--source", str(data.parent), "--output", str(backup)], _env(tmp_path, "exporter"))
    assert export.returncode == 0, export.stdout + export.stderr
    manifest = json.loads((backup / "manifest.json").read_text())
    assert manifest["format"] == "quizforge-backup"
    assert manifest["source"]["kind"] == "legacy-v2"
    assert manifest["counts"] == {
        "users": 1,
        "quizzes": 1,
        "questions": 1,
        "attempts": 1,
        "likes": 1,
        "activity": 1,
        "uploads": 1,
        "resetTokens": 1,
    }
    assert manifest["validation"]["ok"] is True
    for rel in (
        "exports/users.json",
        "exports/quizzes.json",
        "exports/results.json",
        "exports/settings.json",
        "exports/reset_tokens.json",
        "legacy/Legacy_User/account.json",
        "legacy/Legacy_User/storage.json",
        "uploads/avatars/Legacy_User.png",
    ):
        assert (backup / rel).is_file(), rel
    assert not (backup / "database" / "quizforge.db").exists()
    # Original installation is untouched.
    assert (data / "Legacy_User" / "account.json").read_bytes() == account_before
    assert (data / "Legacy_User" / "storage.json").read_bytes() == storage_before
    assert (data / "avatars" / "Legacy_User.png").read_bytes() == avatar_before

    env = _env(tmp_path, "dest")
    imported = _run_script("update.sh", ["--source", str(backup), "--yes"], env)
    assert imported.returncode == 0, imported.stdout + imported.stderr
    dest = tmp_path / "dest"
    conn = sqlite3.connect(dest / "quizforge.db")
    conn.row_factory = sqlite3.Row
    try:
        user = dict(conn.execute("SELECT * FROM users").fetchone())
        assert user["username"] == "legacy_user"
        assert user["email"] == "legacy@example.com"
        assert user["is_admin"] == 1
        assert user["password_hash"].startswith("legacy_sha256$")
        assert verify_password(user["password_hash"], "legacy-pass") is True
        quiz = dict(conn.execute("SELECT * FROM quizzes").fetchone())
        assert quiz["id"] == "qf3_legacy_quiz" and quiz["plays"] == 12 and quiz["owner_id"] == user["id"]
        assert conn.execute("SELECT count(*) FROM questions").fetchone()[0] == 1
        attempt = dict(conn.execute("SELECT * FROM attempts").fetchone())
        assert attempt["user_id"] == user["id"] and attempt["quiz_id"] == "qf3_legacy_quiz"
        assert attempt["percentage"] == 100 and attempt["duration_ms"] == 30000
        assert conn.execute("SELECT count(*) FROM likes").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM activity").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM password_resets").fetchone()[0] == 1
        storage = json.loads(conn.execute("SELECT data FROM user_storage").fetchone()[0])
        assert storage["settings"] == {"theme": "dark"}
        assert storage["streak"] == {"days": ["2026-12-26"]}
    finally:
        conn.close()
    assert (dest / "uploads" / "avatars" / "Legacy_User.png").read_bytes() == b"PNGFAKE"

    # Running again backs up the destination first and creates no duplicates.
    again = _run_script("update.sh", ["--source", str(backup), "--yes"], env)
    assert again.returncode == 0, again.stdout + again.stderr
    assert list((dest / "backups").glob("quizforge-pre-import-*.db"))
    conn = sqlite3.connect(dest / "quizforge.db")
    try:
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM quizzes").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM likes").fetchone()[0] == 1
    finally:
        conn.close()


def test_import_direct_db_merges_and_preserves_ids(tmp_path):
    # Build a source database by importing the legacy package first.
    data = _legacy_tree(tmp_path)
    backup = tmp_path / "backup-package"
    env_src = _env(tmp_path, "source-dest")
    assert _run_script("upgrade.sh", ["--source", str(data.parent), "--output", str(backup)], env_src).returncode == 0
    assert _run_script("update.sh", ["--source", str(backup), "--yes"], env_src).returncode == 0
    source_db = tmp_path / "source-dest" / "quizforge.db"

    # Seed a destination with an existing user/quiz using the same id as the source user.
    env_dst = _env(tmp_path, "merge-dest")
    seed = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app.db import init_db, SessionLocal; from app import models; from app.security import hash_password; "
            "init_db(); db=SessionLocal(); "
            "u=models.User(username='alice', email='alice@example.com', display_name='Alice', password_hash=hash_password('alicepass1'), is_admin=True); "
            "db.add(u); db.flush(); db.add(models.UserStorage(user_id=u.id, data={'scores':[50], 'theme':'light'})); "
            "q=models.Quiz(id='alice-quiz', owner_id=u.id, title='Alice quiz', share_slug='alice-quiz', category='Maths'); "
            "db.add(q); db.flush(); db.add(models.Question(quiz_id=q.id, position=0, prompt='1+1?', options=['1','2'], correct=1)); "
            "db.commit(); db.close()",
        ],
        cwd=ROOT,
        env=env_dst,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert seed.returncode == 0, seed.stderr

    imported = _run_script("update.sh", ["--source", str(source_db), "--yes"], env_dst)
    assert imported.returncode == 0, imported.stdout + imported.stderr
    dest = tmp_path / "merge-dest"
    conn = sqlite3.connect(dest / "quizforge.db")
    conn.row_factory = sqlite3.Row
    try:
        users = [dict(r) for r in conn.execute("SELECT id, username, email, is_admin FROM users ORDER BY id")]
        assert users[0]["username"] == "alice" and users[0]["id"] == 1
        assert users[1]["username"] == "legacy_user" and users[1]["id"] != users[0]["id"]
        legacy_id = users[1]["id"]
        quizzes = {r["id"]: dict(r) for r in conn.execute("SELECT id, title, owner_id, plays FROM quizzes")}
        assert quizzes["alice-quiz"]["owner_id"] == 1
        assert quizzes["qf3_legacy_quiz"]["owner_id"] == legacy_id
        assert quizzes["qf3_legacy_quiz"]["plays"] == 12
        attempt = dict(conn.execute("SELECT * FROM attempts").fetchone())
        assert attempt["user_id"] == legacy_id and attempt["quiz_id"] == "qf3_legacy_quiz"
        storage = {r["user_id"]: json.loads(r["data"]) for r in conn.execute("SELECT user_id, data FROM user_storage")}
        assert storage[1]["theme"] == "light" and storage[1]["scores"] == [50]
        assert storage[legacy_id]["settings"] == {"theme": "dark"}
    finally:
        conn.close()
    assert list((dest / "backups").glob("quizforge-pre-import-*.db"))

    # Re-importing the same database is duplicate-safe.
    again = _run_script("update.sh", ["--source", str(source_db), "--yes"], env_dst)
    assert again.returncode == 0, again.stdout + again.stderr
    conn = sqlite3.connect(dest / "quizforge.db")
    try:
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM quizzes").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 1
    finally:
        conn.close()


def test_import_json_export_file(tmp_path):
    data = _legacy_tree(tmp_path)
    backup = tmp_path / "backup-package"
    env = _env(tmp_path, "json-dest")
    assert _run_script("upgrade.sh", ["--source", str(data.parent), "--output", str(backup)], env).returncode == 0
    imported = _run_script("update.sh", ["--source", str(backup / "exports" / "users.json"), "--yes"], env)
    assert imported.returncode == 0, imported.stdout + imported.stderr
    conn = sqlite3.connect(tmp_path / "json-dest" / "quizforge.db")
    try:
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM quizzes").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 1
    finally:
        conn.close()
