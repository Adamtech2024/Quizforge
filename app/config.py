"""Application configuration, loaded from .env once at import time."""

from __future__ import annotations

import logging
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


def _default_pocket_tts_url(app_port: int) -> str:
    """Pocket TTS lives on the port right after the app's own port.

    QuizForge 8000 -> Pocket TTS 8001 (default), and the dev package on
    QuizForge 3001 -> Pocket TTS 3002.
    """
    return f"http://127.0.0.1:{app_port + 1}"


def _resolve_pocket_tts_url(app_port: int) -> str:
    raw = _str("POCKET_TTS_URL")
    if raw.lower() in {"0", "off", "false", "none", "disabled"}:
        return ""
    return raw.rstrip("/") or _default_pocket_tts_url(app_port)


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

    pocket_tts_url: str
    pocket_tts_voices: tuple[str, ...]
    pocket_tts_timeout: int

    whisper_cpp_bin: str
    whisper_cpp_model: str
    whisper_cpp_threads: int
    whisper_cpp_timeout: int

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


# Optional single "provider:model" setting. When set it takes priority for
# the first provider and that provider's model; existing per-provider env vars
# remain the fallback so current deployments keep working unchanged.
_ai_model_raw = _str("AI_MODEL")
_ai_provider_order = tuple(p.strip().lower() for p in _csv("AI_PROVIDER_ORDER")) or ("gemini", "openrouter", "ollama")
_openrouter_model = _str("OPENROUTER_MODEL")
_gemini_model = _str("GEMINI_MODEL", "gemini-3.1-flash-lite")
_ollama_model = _str("OLLAMA_MODEL", "llama3.2:3b")
if _ai_model_raw and ":" in _ai_model_raw:
    _ai_provider, _ai_model = _ai_model_raw.split(":", 1)
    _ai_provider, _ai_model = _ai_provider.strip().lower(), _ai_model.strip()
    if _ai_provider in {"gemini", "openrouter", "ollama"} and _ai_model:
        _ai_provider_order = (_ai_provider,) + tuple(p for p in _ai_provider_order if p != _ai_provider)
        if _ai_provider == "gemini":
            _gemini_model = _ai_model
        elif _ai_provider == "openrouter":
            _openrouter_model = _ai_model
        else:
            _ollama_model = _ai_model


def validate_security_settings(app_env: str, cookie_secure: bool, session_secret: str) -> None:
    """Refuse insecure production configuration; warn in local dev.

    SESSION_SECRET signs OAuth/Classroom state cookies, so a weak or empty
    value in a production-like environment is a hard startup error.
    """
    dev = app_env.lower() in {"dev", "development", "local"}
    secret = (session_secret or "").strip()
    weak_secret = (
        not secret
        or len(secret) < 32
        or secret.lower() in {"change-me", "changeme", "change_me", "secret"}
    )
    if weak_secret:
        message = "SESSION_SECRET must be a random value of at least 32 characters."
        if not dev:
            raise RuntimeError(message)
        logging.getLogger("quizforge.config").warning("Insecure development config: %s", message)
    if not dev and not cookie_secure:
        raise RuntimeError("COOKIE_SECURE must be true in production-like environments.")


_app_port = _int("APP_PORT", 8000)

settings = Settings(
    base_dir=BASE_DIR,
    app_env=_str("APP_ENV", "development"),
    app_base_url=_str("APP_BASE_URL", "http://127.0.0.1:8000").rstrip("/"),
    app_host=_str("APP_HOST", "127.0.0.1"),
    app_port=_app_port,
    log_level=_str("LOG_LEVEL", "INFO").upper(),

    session_secret=_str("SESSION_SECRET"),
    cookie_secure=_bool("COOKIE_SECURE", True) and _str("APP_ENV", "development").lower() not in {"dev", "development", "local"},
    cookie_samesite=_str("COOKIE_SAMESITE", "lax"),

    database_url=_sqlite_url(_str("DATABASE_URL", "sqlite:///./data/database/quizforge.db")),
    upload_dir=_absolute_path("UPLOAD_DIR", "data/uploads"),
    backup_dir=_absolute_path("BACKUP_DIR", "data/backups"),

    google_client_id=_str("GOOGLE_CLIENT_ID"),
    google_client_secret=_str("GOOGLE_CLIENT_SECRET"),
    oauth_google_enabled=_bool("OAUTH_GOOGLE_ENABLED", False),
    github_client_id=_str("GITHUB_CLIENT_ID"),
    github_client_secret=_str("GITHUB_CLIENT_SECRET"),
    oauth_github_enabled=_bool("OAUTH_GITHUB_ENABLED", False),
    google_classroom_enabled=_bool("GOOGLE_CLASSROOM_ENABLED", False),

    ai_provider_order=_ai_provider_order,
    openrouter_api_key=_str("OPENROUTER_API_KEY"),
    openrouter_base_url=_str("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"),
    openrouter_model=_openrouter_model,
    openrouter_fallback_model=_str("OPENROUTER_FALLBACK_MODEL"),
    openrouter_site_url=_str("OPENROUTER_SITE_URL", _str("APP_BASE_URL")),
    openrouter_app_name=_str("OPENROUTER_APP_NAME", "QuizForge"),
    gemini_api_key=_str("GEMINI_API_KEY"),
    gemini_model=_gemini_model,
    ollama_base_url=_str("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"),
    ollama_model=_ollama_model,

    # Optional server-side TTS via a Pocket TTS instance. Unset = paired
    # local port (8000 -> 8001, dev package 3001 -> 3002); "off" disables it.
    pocket_tts_url=_resolve_pocket_tts_url(_app_port),
    pocket_tts_voices=_csv("POCKET_TTS_VOICES") or (
        "alba", "anna", "cosette", "eve", "fantine", "george",
        "jane", "marius", "mary", "michael", "paul", "vera",
    ),
    pocket_tts_timeout=_int("POCKET_TTS_TIMEOUT", 120),

    # Optional server-side STT via whisper.cpp (16 kHz mono WAV input).
    whisper_cpp_bin=_str("WHISPER_CPP_BIN"),
    whisper_cpp_model=_str("WHISPER_CPP_MODEL"),
    whisper_cpp_threads=max(1, min(32, _int("WHISPER_CPP_THREADS", 4))),
    whisper_cpp_timeout=max(10, _int("WHISPER_CPP_TIMEOUT", 120)),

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
    legacy_data_dir=_absolute_path("LEGACY_DATA_DIR", "data/legacy-data"),
    migrate_on_start=_bool("MIGRATE_ON_START", False),
    redis_url=_str("REDIS_URL"),
)

validate_security_settings(settings.app_env, settings.cookie_secure, settings.session_secret)
