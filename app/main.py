"""FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import admin as admin_api
from app.api import ai as ai_api
from app.api import auth as auth_api
from app.api import classrooms as classrooms_api
from app.api import community as community_api
from app.api import live_quiz as live_quiz_api
from app.api import converse as converse_api
from app.api import courses as courses_api
from app.api import mailings as mailings_api
from app.api import media as media_api
from app.api import notes as notes_api
from app.api import oauth as oauth_api
from app.api import parent as parent_api
from app.api import public as public_api
from app.api import quizzes as quizzes_api
from app.api import research as research_api
from app.api import study_rooms as study_rooms_api
from app.api import surveys as surveys_api
from app.api import sync as sync_api
from app.api.errors import (
    APIError,
    handle_api_error,
    handle_generic_exception,
)
from app.config import settings
from app.db import init_db
from app.services.ai import provider_preference

log = logging.getLogger("quizforge")
logging.basicConfig(
    level=getattr(logging, settings.log_level, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

TEMPLATES_DIR = settings.base_dir / "templates"
STATIC_DIR = settings.base_dir / "static"
INDEX_PATH = TEMPLATES_DIR / "index.html"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    init_db()
    if settings.migrate_on_start and settings.legacy_data_dir.exists():
        from app.migrate import migrate_legacy

        summary = migrate_legacy(settings.legacy_data_dir)
        log.info("Legacy migration: %s", summary)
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
app.include_router(public_api.router)
app.include_router(sync_api.router)
app.include_router(quizzes_api.router)
app.include_router(ai_api.router)
app.include_router(converse_api.router)
app.include_router(research_api.router)
app.include_router(media_api.router)
app.include_router(notes_api.router)
app.include_router(mailings_api.router)
app.include_router(surveys_api.router)
app.include_router(courses_api.router)
app.include_router(classrooms_api.router)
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


@app.middleware("http")
async def limit_body_size(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length:
        length = int(content_length)
        is_upload = request.url.path.startswith("/api/v1/ai/upload") or request.url.path.startswith("/api/v1/media")
        max_size = UPLOAD_MAX_BODY_SIZE if is_upload else MAX_BODY_SIZE
        if length > max_size:
            return JSONResponse(
                {"detail": f"Request body too large. Maximum {max_size // (1024*1024)}MB"},
                status_code=413,
            )
    return await call_next(request)


@app.middleware("http")
async def ai_provider_choice(request: Request, call_next):
    """Honour the visitor's AI engine choice (qf_ai_provider cookie)."""
    token = provider_preference.set((request.cookies.get("qf_ai_provider") or "").strip().lower())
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
    exempt_prefixes = ("/api/v1/auth/", "/api/v1/public/", "/health")
    if any(request.url.path.startswith(p) for p in exempt_prefixes):
        return await call_next(request)
    
    # For API endpoints, require CSRF token
    if request.url.path.startswith("/api/"):
        # Try the cookie session first, then a bearer token. A stale value
        # in either place must not mask a valid session in the other.
        session_tokens = []
        cookie_token = request.cookies.get("qf_session")
        if cookie_token:
            session_tokens.append(cookie_token)
        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            bearer = auth_header[7:].strip()
            if bearer and bearer not in session_tokens:
                session_tokens.append(bearer)

        if not session_tokens:
            return JSONResponse(
                {"detail": "Sign in required"},
                status_code=401,
            )

        # Validate session and CSRF
        from app.db import SessionLocal
        from app import models
        from app.security import hash_token
        import hmac

        db = SessionLocal()
        try:
            session = None
            for token in session_tokens:
                session = db.query(models.AuthSession).filter(
                    models.AuthSession.token_hash == hash_token(token)
                ).first()
                if session:
                    break

            if not session:
                return JSONResponse(
                    {"detail": "Sign in required"},
                    status_code=401,
                )
            
            # Check CSRF token from header or cookie
            csrf_header = request.headers.get("x-csrf-token") or request.headers.get("X-CSRF-Token")
            csrf_cookie = request.cookies.get("qf_csrf")
            provided_csrf = csrf_header or csrf_cookie
            
            if not provided_csrf or not hmac.compare_digest(provided_csrf, session.csrf_token):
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
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    # CSP in all environments (dev uses 'unsafe-eval' for inline scripts)
    csp = (
        "default-src 'self'; "
        "img-src 'self' data: https:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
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
    
    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "version": __version__,
        "database": db_status,
    }


@app.get("/", response_class=HTMLResponse)
def index():
    if INDEX_PATH.exists():
        return HTMLResponse(INDEX_PATH.read_text("utf-8"))
    return HTMLResponse("<h1>QuizForge</h1><p>Frontend template is missing.</p>", status_code=500)


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/{path:path}", response_class=HTMLResponse, include_in_schema=False)
def spa_catch_all(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "API endpoint not found"}, status_code=404)
    if INDEX_PATH.exists():
        return HTMLResponse(INDEX_PATH.read_text("utf-8"))
    return HTMLResponse("<h1>QuizForge</h1>", status_code=500)
