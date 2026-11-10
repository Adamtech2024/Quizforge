"""AI generation, file extraction, and import endpoints."""

from __future__ import annotations

import html
import json
import logging
import re
import shutil
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Body, File, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.schemas import AIGenerateIn
from app.security import sanitize_filename, validate_external_url
from app.services import extract as extract_service
from app.services.ai import AIUnavailable, build_prompt, generate, parse_questions

log = logging.getLogger("quizforge.ai")
router = APIRouter(prefix="/api", tags=["ai"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_IMPORT_BYTES = 3 * 1024 * 1024

# Small in-process guard. Real deployments should move this to Redis, but for a
# single bare-metal process it is enough to stop accidental loops and abuse.
_RATE_LIMIT: dict[str, list[float]] = {}
_RATE_WINDOW = 60 * 60
_RATE_MAX = 40


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


def _check_rate(request: Request, bucket: str, limit: int = _RATE_MAX) -> None:
    key = f"{bucket}:{_client_ip(request)}"
    now = time.time()
    stamps = [stamp for stamp in _RATE_LIMIT.get(key, []) if now - stamp < _RATE_WINDOW]
    if len(stamps) >= limit:
        raise HTTPException(status_code=429, detail="Too many requests. Try again later.")
    stamps.append(now)
    _RATE_LIMIT[key] = stamps
    if len(_RATE_LIMIT) > 5000:  # crude memory bound
        for stale in [k for k, v in _RATE_LIMIT.items() if not v or now - v[-1] > _RATE_WINDOW]:
            _RATE_LIMIT.pop(stale, None)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.chunks: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in {"script", "style", "noscript"}:
            self._skip += 1
        elif tag in {"p", "br", "div", "li", "h1", "h2", "h3", "h4", "tr"}:
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip and data.strip():
            self.chunks.append(data)


def _html_to_text(raw: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(raw)
    except Exception:
        return re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape("".join(parser.chunks))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]{2,}", " ", text)).strip()


def _pair_questions(text: str) -> list[dict[str, Any]]:
    questions: list[dict[str, Any]] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t") if "\t" in line else line.split("|")
        if len(parts) < 2:
            continue
        question = parts[0].strip()
        answer = parts[1].strip()
        if not question or not answer:
            continue
        questions.append(
            {
                "q": question,
                "options": [answer, "", "", ""],
                "correct": 0,
                "explanation": "",
                "type": "mcq",
                "image": "",
            }
        )
    return questions


def _quizlet_questions(raw: str) -> list[dict[str, Any]]:
    patterns = [
        r'window\.Quizlet\s*=\s*({.*?});\s*</script>',
        r'"termIdToTermMap"\s*:\s*({.*?}),\s*"',
        r'"terms"\s*:\s*(\[.*?\]),\s*"',
        r"SetPageData\s*=\s*({.*?});",
    ]
    found: Any = None
    for pattern in patterns:
        match = re.search(pattern, raw, re.DOTALL)
        if not match:
            continue
        try:
            found = json.loads(match.group(1))
            break
        except Exception:
            continue

    terms: list[Any] = []
    if isinstance(found, dict):
        for key in ("terms", "termIdToTermMap"):
            value = found.get(key)
            if isinstance(value, dict):
                terms = list(value.values())
            elif isinstance(value, list):
                terms = value
            if terms:
                break

    questions: list[dict[str, Any]] = []
    for term in terms:
        if not isinstance(term, dict):
            continue
        question = str(term.get("word") or term.get("term") or "").strip()
        answer = str(term.get("definition") or term.get("def") or "").strip()
        if question and answer:
            questions.append(
                {
                    "q": question,
                    "options": [answer, "", "", ""],
                    "correct": 0,
                    "explanation": "",
                    "type": "mcq",
                    "image": "",
                }
            )
    return questions


@router.post("/ai/upload")
async def upload_file(request: Request, file: UploadFile = File(...)):
    _check_rate(request, "upload", limit=60)
    safe_name = sanitize_filename(file.filename or "upload")
    temp_dir = Path(tempfile.mkdtemp(prefix="qf-upload-"))
    path = temp_dir / safe_name

    try:
        size = 0
        with path.open("wb") as handle:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="File is larger than 25 MB")
                handle.write(chunk)

        if size == 0:
            raise HTTPException(status_code=400, detail="File is empty")

        try:
            result = await run_in_threadpool(
                extract_service.extract, path, safe_name, file.content_type or ""
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        result["filename"] = safe_name
        return result
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


@router.post("/import")
async def import_quiz(
    request: Request,
    data: dict[str, Any] = Body(...),
):
    _check_rate(request, "import", limit=30)
    url = str(data.get("url") or "").strip()
    text = str(data.get("text") or "").strip()

    questions: list[dict[str, Any]] = []
    if text:
        questions = _pair_questions(text)

    if url and not questions:
        if not validate_external_url(url):
            raise HTTPException(status_code=400, detail="Invalid or prohibited URL for security reasons.")
        host = (urlparse(url).hostname or "").lower()
        try:
            async with httpx.AsyncClient(
                timeout=20,
                follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (compatible; QuizForge/2.0)"},
            ) as client:
                response = await client.get(url)
            if response.status_code != 200:
                raise HTTPException(status_code=400, detail="The page could not be fetched")
            raw = response.text[:MAX_IMPORT_BYTES]
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=400, detail="The page could not be fetched")

        if "quizlet." in host:
            questions = _quizlet_questions(raw)
        if not questions:
            questions = _pair_questions(_html_to_text(raw))

    if not questions:
        raise HTTPException(
            status_code=400,
            detail="Could not extract any questions. Use 'question | answer' lines or a Quizlet set URL.",
        )

    return {"questions": questions[:500], "count": len(questions[:500])}


@router.post("/ai/generate")
async def ai_generate(request: Request, data: AIGenerateIn):
    _check_rate(request, "generate")
    prompt = build_prompt(data.sources, data.model_dump())
    images = [source for source in data.sources if source.get("is_image")]

    try:
        raw, provider = await generate(prompt, images, requested=data.provider)
    except AIUnavailable as exc:
        log.warning("AI generation unavailable: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="No AI provider is available right now. Add an OpenRouter key or start Ollama.",
        )
    except Exception as exc:  # pragma: no cover - defensive
        log.exception("AI generation failed")
        raise HTTPException(status_code=502, detail=f"AI request failed: {exc}")

    questions = parse_questions(raw)
    if questions:
        return {"questions": questions, "provider": provider}
    return {"response": raw, "provider": provider}


@router.get("/ai/health")
def ai_health():
    """Report which providers are configured, without revealing any keys."""
    return {
        "order": list(settings.ai_provider_order),
        "openrouter": bool(settings.openrouter_api_key and settings.openrouter_model),
        "gemini": bool(settings.gemini_api_key),
        "ollama": bool(settings.ollama_base_url),
    }
