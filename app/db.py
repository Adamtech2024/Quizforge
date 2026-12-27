"""Database engine, session factory, and SQLite pragmas."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings

if settings.database_url.startswith("sqlite:///") and not settings.database_url.endswith(":memory:"):
    from pathlib import Path as _Path

    _db_path = _Path(settings.database_url[len("sqlite:///"):])
    if _db_path.parent:
        _db_path.parent.mkdir(parents=True, exist_ok=True)


class Base(DeclarativeBase):
    pass


def _make_engine(url: str):
    kwargs: dict = {"future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        if url in {"sqlite://", "sqlite:///:memory:"}:
            kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


engine = _make_engine(settings.database_url)

if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _connection_record):  # pragma: no cover - driver hook
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA cache_size=-64000")
        cursor.execute("PRAGMA mmap_size=268435456")
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
        except Exception:
            pass
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_additive_columns() -> None:
    """Additive SQLite migrations for columns added after initial schema."""
    if not str(engine.url).startswith("sqlite"):
        return
    with engine.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(quizzes)")}
        if cols and "is_featured" not in cols:
            conn.exec_driver_sql(
                "ALTER TABLE quizzes ADD COLUMN is_featured BOOLEAN NOT NULL DEFAULT 0"
            )
        if cols:
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_quizzes_is_featured ON quizzes (is_featured)"
            )


def init_db() -> None:
    from app import models  # noqa: F401  (register mappers)

    Base.metadata.create_all(engine)
    _ensure_additive_columns()
