"""Application configuration, loaded from .env once at import time."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _str(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _bool(name: str, default: bool = False) -> bool:
    raw = _str(name)
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(_str(name) or default)
    except ValueError:
        return default


def _csv(name: str) -> tuple[str, ...]:
    raw = _str(name)
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _absolute_path(name: str, default: str) -> Path:
    raw = _str(name, default)
    path = Path(raw)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path.resolve()


def _sqlite_url(raw: str) -> str:
    prefix = "sqlite:///"
    if not raw.startswith(prefix):
        return raw
    path = raw[len(prefix):]
    if path.startswith("./"):
        path = path[2:]
    if not os.path.isabs(path):
        path = str(BASE_DIR / path)
    return prefix + path


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    app_env: str
    app_base_url: str
    app_host: str
    app_port: int
    log_level: str

    session_secret: str
    cookie_secure: bool
    cookie_samesite: str

    database_url: str
    upload_dir: Path
    backup_dir: Path

    google_client_id: str
    google_client_secret: str
    oauth_google_enabled: bool
    github_client_id: str
    github_client_secret: str
    oauth_github_enabled: bool
    google_classroom_enabled: bool

    ai_provider_order: tuple[str, ...]
    openrouter_api_key: str
    openrouter_base_url: str
    openrouter_model: str
    openrouter_fallback_model: str
    openrouter_site_url: str
    openrouter_app_name: str
    gemini_api_key: str
    gemini_model: str
    ollama_base_url: str
    ollama_model: str

    searxng_url: str
    tavily_api_key: str
    sources_contact_email: str

    email_provider: str
    email_from: str
    resend_api_key: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_tls: bool

    admin_emails: tuple[str, ...]
    legacy_data_dir: Path
    migrate_on_start: bool
    redis_url: str

    @property
    def is_dev(self) -> bool:
        return self.app_env.lower() in {"dev", "development", "local"}


settings = Settings(
    base_dir=BASE_DIR,
    app_env=_str("APP_ENV", "development"),
    app_base_url=_str("APP_BASE_URL", "http://127.0.0.1:8000").rstrip("/"),
    app_host=_str("APP_HOST", "127.0.0.1"),
    app_port=_int("APP_PORT", 8000),
    log_level=_str("LOG_LEVEL", "INFO").upper(),

    session_secret=_str("SESSION_SECRET"),
    cookie_secure=_bool("COOKIE_SECURE", True) and _str("APP_ENV", "development").lower() not in {"dev", "development", "local"},
    cookie_samesite=_str("COOKIE_SAMESITE", "lax"),

    database_url=_sqlite_url(_str("DATABASE_URL", "sqlite:///./var/quizforge.db")),
    upload_dir=_absolute_path("UPLOAD_DIR", "var/uploads"),
    backup_dir=_absolute_path("BACKUP_DIR", "var/backups"),

    google_client_id=_str("GOOGLE_CLIENT_ID"),
    google_client_secret=_str("GOOGLE_CLIENT_SECRET"),
    oauth_google_enabled=_bool("OAUTH_GOOGLE_ENABLED", False),
    github_client_id=_str("GITHUB_CLIENT_ID"),
    github_client_secret=_str("GITHUB_CLIENT_SECRET"),
    oauth_github_enabled=_bool("OAUTH_GITHUB_ENABLED", False),
    google_classroom_enabled=_bool("GOOGLE_CLASSROOM_ENABLED", False),

    ai_provider_order=tuple(p.strip().lower() for p in _csv("AI_PROVIDER_ORDER")) or ("openrouter", "gemini", "ollama"),
    openrouter_api_key=_str("OPENROUTER_API_KEY"),
    openrouter_base_url=_str("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"),
    openrouter_model=_str("OPENROUTER_MODEL"),
    openrouter_fallback_model=_str("OPENROUTER_FALLBACK_MODEL"),
    openrouter_site_url=_str("OPENROUTER_SITE_URL", _str("APP_BASE_URL")),
    openrouter_app_name=_str("OPENROUTER_APP_NAME", "QuizForge"),
    gemini_api_key=_str("GEMINI_API_KEY"),
    gemini_model=_str("GEMINI_MODEL", "gemini-3.5-flash-lite"),
    ollama_base_url=_str("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"),
    ollama_model=_str("OLLAMA_MODEL", "llama3.2:3b"),

    # AuTron Real Sources: all optional. Wikipedia and OpenAlex need no key.
    searxng_url=_str("SEARXNG_URL").rstrip("/"),
    tavily_api_key=_str("TAVILY_API_KEY"),
    sources_contact_email=_str("SOURCES_CONTACT_EMAIL"),

    email_provider=_str("EMAIL_PROVIDER", "console").lower(),
    email_from=_str("EMAIL_FROM"),
    resend_api_key=_str("RESEND_API_KEY"),
    smtp_host=_str("SMTP_HOST", "smtp.gmail.com"),
    smtp_port=_int("SMTP_PORT", 587),
    smtp_user=_str("SMTP_USER"),
    smtp_password=_str("SMTP_PASSWORD"),
    smtp_tls=_bool("SMTP_TLS", True),

    admin_emails=tuple(e.lower() for e in _csv("ADMIN_EMAILS")),
    legacy_data_dir=_absolute_path("LEGACY_DATA_DIR", "quizforge-original/data"),
    migrate_on_start=_bool("MIGRATE_ON_START", False),
    redis_url=_str("REDIS_URL"),
)
