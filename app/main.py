"""FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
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
from app.config import settings
from app.db import init_db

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
    docs_url="/api/docs" if settings.is_dev else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if settings.is_dev else None,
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


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if not settings.is_dev:
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: https:; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "script-src 'self' 'unsafe-inline'; connect-src 'self'; "
            "frame-ancestors 'none'",
        )
    return response


@app.get("/health")
def health():
    return {"status": "ok", "version": __version__}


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
