"""FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app import __version__, models
from app.api import admin as admin_api
from app.api import ai as ai_api
from app.accounts import api_auth as auth_api
from app.api import bank as bank_api
from app.api import bulk_io as bulk_io_api
from app.api import classrooms as classrooms_api
from app.api import community as community_api
from app.api import learning as learning_api
from app.api import live_quiz as live_quiz_api
from app.api import converse as converse_api
from app.api import courses as courses_api
from app.api import gclass as gclass_api
from app.api import mailings as mailings_api
from app.api import media as media_api
from app.api import notes as notes_api
from app.accounts import api_oauth as oauth_api
from app.api import og as og_api
from app.api import parent as parent_api
from app.api import public as public_api
from app.api import quizzes as quizzes_api
from app.api import research as research_api
from app.api import scheduled_tests as scheduled_tests_api
from app.api import study_rooms as study_rooms_api
from app.api import surveys as surveys_api
from app.api import sync as sync_api
from app.api import stt as stt_api
from app.api import tts as tts_api
from app.api.errors import (
    APIError,
    handle_api_error,
    handle_generic_exception,
)
from app.config import settings
from app.db import get_db, init_db
from app.services import meta
from app.services.ai import provider_preference

log = logging.getLogger("quizforge")
logging.basicConfig(
    level=getattr(logging, settings.log_level, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

STATIC_DIR = settings.base_dir / "website" / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    init_db()
    if settings.migrate_on_start and settings.legacy_data_dir.exists():
        from app.migrate import migrate_legacy

        summary = migrate_legacy(settings.legacy_data_dir)
        log.info("Legacy migration: %s", summary)
    try:
        from app.services.backups import create_backup

        create_backup(force=False, keep=14)
    except Exception:
        log.warning("Daily SQLite backup skipped", exc_info=True)
    log.info("QuizForge %s ready (env=%s)", __version__, settings.app_env)
    yield


app = FastAPI(
    title="QuizForge",
    version=__version__,
    lifespan=lifespan,
    docs_url="/api/v1/docs" if settings.is_dev else None,
    redoc_url=None,
    openapi_url="/api/v1/openapi.json" if settings.is_dev else None,
)

app.include_router(auth_api.router)
app.include_router(oauth_api.router)
app.include_router(og_api.router)
app.include_router(public_api.router)
app.include_router(sync_api.router)
app.include_router(bulk_io_api.router)
app.include_router(bank_api.router)
app.include_router(quizzes_api.router)
app.include_router(ai_api.router)
app.include_router(learning_api.router)
app.include_router(converse_api.router)
app.include_router(research_api.router)
app.include_router(media_api.router)
app.include_router(tts_api.router)
app.include_router(stt_api.router)
app.include_router(notes_api.router)
app.include_router(mailings_api.router)
app.include_router(surveys_api.router)
app.include_router(courses_api.router)
app.include_router(classrooms_api.router)
app.include_router(gclass_api.router)
app.include_router(scheduled_tests_api.router)
app.include_router(parent_api.router)
app.include_router(community_api.router)
app.include_router(study_rooms_api.router)
app.include_router(live_quiz_api.router)
app.include_router(admin_api.router)


# Exception handlers for standardized errors
@app.exception_handler(APIError)
async def api_error_handler(request: Request, exc: APIError):
    return handle_api_error(request, exc)


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    return handle_generic_exception(request, exc)


# Request body size limit (10MB default, 25MB for upload endpoints)
MAX_BODY_SIZE = 10 * 1024 * 1024
UPLOAD_MAX_BODY_SIZE = 25 * 1024 * 1024


class BodySizeLimitMiddleware:
    """Cap request bodies for both Content-Length and chunked transfers."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        is_upload = (
            path.startswith("/api/v1/ai/upload")
            or path.startswith("/api/v1/media")
            or path.startswith("/api/v1/stt/")
        )
        max_size = UPLOAD_MAX_BODY_SIZE if is_upload else MAX_BODY_SIZE
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        content_length = headers.get("content-length")
        if content_length is not None:
            try:
                length = int(content_length)
                if length < 0:
                    raise ValueError
            except ValueError:
                response = JSONResponse({"detail": "Invalid Content-Length header"}, status_code=400)
                await response(scope, receive, send)
                return
            if length > max_size:
                response = JSONResponse(
                    {"detail": f"Request body too large. Maximum {max_size // (1024*1024)}MB"},
                    status_code=413,
                )
                await response(scope, receive, send)
                return

        if content_length is None:
            # Chunked/streamed request: buffer up to the cap before handing it
            # to the app so a missing Content-Length cannot bypass the limit.
            chunks: list[bytes] = []
            total = 0
            while True:
                message = await receive()
                if message.get("type") == "http.disconnect":
                    break
                if message.get("type") != "http.request":
                    continue
                chunk = message.get("body", b"")
                total += len(chunk)
                if total > max_size:
                    response = JSONResponse(
                        {"detail": f"Request body too large. Maximum {max_size // (1024*1024)}MB"},
                        status_code=413,
                    )
                    await response(scope, receive, send)
                    return
                chunks.append(chunk)
                if not message.get("more_body", False):
                    break
            body = b"".join(chunks)
            sent = False

            async def replay_receive():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return {"type": "http.disconnect"}

            await self.app(scope, replay_receive, send)
            return

        await self.app(scope, receive, send)


app.add_middleware(BodySizeLimitMiddleware)


@app.middleware("http")
async def ai_provider_choice(request: Request, call_next):
    """Default AI provider chain is Gemini (3.1 Flash Lite) -> OpenRouter -> Ollama."""
    token = provider_preference.set("")
    try:
        return await call_next(request)
    finally:
        provider_preference.reset(token)


# Paths exempt from CSRF validation (OAuth callbacks, webhooks, etc.)
CSRF_EXEMPT_PATHS = {
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/reset-password",
    "/api/v1/auth/signup",
    "/api/v1/auth/signin",
    "/api/v1/auth/signout",
    "/api/v1/sync",
}


@app.middleware("http")
async def csrf_protection(request: Request, call_next):
    # Only validate CSRF for unsafe methods
    if request.method in {"GET", "HEAD", "OPTIONS", "TRACE"}:
        return await call_next(request)
    
    # Exempt certain paths
    if request.url.path in CSRF_EXEMPT_PATHS:
        return await call_next(request)
    
    # Exempt paths starting with these prefixes
    # (auth endpoints run pre-session so CSRF can't apply; /health is at root)
    exempt_prefixes = ("/api/v1/public/", "/health")
    if any(request.url.path.startswith(p) for p in exempt_prefixes):
        return await call_next(request)
    
    # CSRF protection applies to ambient cookie-authenticated requests only.
    # An explicit Authorization: Bearer header is not attached automatically
    # by a browser, so it is not forgeable cross-site. Anonymous requests
    # (public tools, survey responses, live-quiz joins, shared notes) pass
    # through and are gated by each route's own auth dependency.
    if request.url.path.startswith("/api/"):
        import hmac
        from datetime import datetime, timezone

        from app import models
        from app.accounts.auth import SESSION_COOKIE
        from app.db import SessionLocal
        from app.security import hash_token

        def _active_session(db, token: str):
            if not token:
                return None
            session = db.query(models.AuthSession).filter(
                models.AuthSession.token_hash == hash_token(token)
            ).first()
            if session is None:
                return None
            expires = session.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= datetime.now(timezone.utc):
                return None
            return session

        db = SessionLocal()
        try:
            auth_header = request.headers.get("authorization", "")
            bearer = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
            if bearer and _active_session(db, bearer) is not None:
                # Explicit, valid bearer identity: nothing ambient to protect.
                pass
            else:
                cookie_token = request.cookies.get(SESSION_COOKIE)
                session = _active_session(db, cookie_token) if cookie_token else None
                if session is not None:
                    csrf_header = request.headers.get("x-csrf-token") or request.headers.get("X-CSRF-Token")
                    csrf_cookie = request.cookies.get("qf_csrf")
                    if not csrf_header or not csrf_cookie:
                        return JSONResponse(
                            {"detail": "Invalid CSRF token"},
                            status_code=403,
                        )
                    header_bytes = csrf_header.encode("utf-8")
                    if not (
                        hmac.compare_digest(header_bytes, session.csrf_token.encode("utf-8"))
                        and hmac.compare_digest(header_bytes, csrf_cookie.encode("utf-8"))
                    ):
                        return JSONResponse(
                            {"detail": "Invalid CSRF token"},
                            status_code=403,
                        )
        finally:
            db.close()
    
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(self), geolocation=()")
    # CSP in all environments (dev uses 'unsafe-eval' for inline scripts)
    # TODO(security hardening): inline event handlers throughout app.js require
    # 'unsafe-inline' here; move handlers to delegated listeners so CSP can use
    # nonces/hashes and drop 'unsafe-inline'.
    csp = (
        "default-src 'self'; "
        "img-src 'self' data: https:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "media-src 'self' blob: data:; "
        "script-src 'self' 'unsafe-inline'"
    )
    if settings.is_dev:
        csp += " 'unsafe-eval'"
    csp += "; connect-src 'self'; frame-ancestors 'none'"
    response.headers.setdefault("Content-Security-Policy", csp)
    return response


@app.get("/health")
def health():
    # Check database connectivity
    db_status = "ok"
    try:
        from app.db import engine
        from sqlalchemy import text
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"
    
    return JSONResponse(
        {
            "status": "ok" if db_status == "ok" else "degraded",
            "version": __version__,
            "database": db_status,
        },
        status_code=200 if db_status == "ok" else 503,
    )


def _render_index(
    *,
    title: str | None = None,
    description: str | None = None,
    image_path: str = "/api/v1/og/brand.png",
    path: str = "/",
    page_type: str = "website",
) -> HTMLResponse:
    """Serve the SPA shell with per-page title and social meta tags."""
    kwargs = {"image_path": image_path, "path": path, "page_type": page_type}
    if title is not None:
        kwargs["title"] = title
    if description is not None:
        kwargs["description"] = description
    body = meta.render_index_html(**kwargs)
    if body is None:
        return HTMLResponse(
            "<h1>QuizForge</h1><p>Frontend template is missing.</p>", status_code=500
        )
    return HTMLResponse(body)


def _public_quiz_for_meta(db: Session, value: str) -> models.Quiz | None:
    key = (value or "").strip()[:80]
    if not key:
        return None
    return db.scalar(
        select(models.Quiz)
        .options(selectinload(models.Quiz.owner))
        .where(or_(models.Quiz.id == key, models.Quiz.share_slug == key))
    )


@app.get("/", response_class=HTMLResponse)
def index():
    return _render_index(path="/")


@app.get("/quiz/{quiz_id}", response_class=HTMLResponse, include_in_schema=False)
def quiz_share_page(quiz_id: str, db: Session = Depends(get_db)):
    """Server-rendered share shell so social crawlers see a rich quiz card."""
    quiz = _public_quiz_for_meta(db, quiz_id)
    if quiz is None or not quiz.is_public:
        return _render_index(path=f"/quiz/{quiz_id}")
    question_count = int(
        db.scalar(
            select(func.count())
            .select_from(models.Question)
            .where(models.Question.quiz_id == quiz.id)
        )
        or 0
    )
    author = quiz.owner.username if quiz.owner else ""
    description = (quiz.description or "").strip()
    if not description:
        bits = []
        if question_count:
            bits.append(f"{question_count} question{'s' if question_count != 1 else ''}")
        bits.append(f"on {quiz.category or 'General'}")
        if author:
            bits.append(f"by @{author}")
        description = " ".join(bits) + ". Play free on QuizForge — no signup required."
    return _render_index(
        title=f"{quiz.title} · QuizForge",
        description=description[:300],
        image_path=f"/api/v1/og/quiz/{quiz.id}.png",
        path=f"/quiz/{quiz.id}",
        page_type="article",
    )


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/{path:path}", response_class=HTMLResponse, include_in_schema=False)
def spa_catch_all(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "API endpoint not found"}, status_code=404)
    return _render_index(path="/" + path)
