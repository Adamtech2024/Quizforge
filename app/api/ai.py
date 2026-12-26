"""AI generation, file extraction, and import endpoints."""

from __future__ import annotations

import html
import ipaddress
import json
import logging
import re
import shutil
import socket
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Body, File, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.schemas import (
    AIGenerateIn,
    AITextIn,
    EssayIn,
    FeynmanIn,
    MindmapIn,
    PresentationIn,
    RewriteIn,
    RoadmapIn,
    SummarizeIn,
    WorksheetIn,
)
from app.security import sanitize_filename, validate_external_url
from app.services import extract as extract_service
from app.services import tools as tool_service
from app.services.ai import AIUnavailable, build_prompt, generate, parse_questions
from app.services.rate_limit import check_rate

# Backwards compatibility: several tool modules (surveys, community,
# study rooms, live quiz, courses, media, ...) call ``ai._check_rate``.
# Keep the alias so they all share the same limiter implementation.
_check_rate = check_rate

log = logging.getLogger("quizforge.ai")
router = APIRouter(prefix="/api/v1", tags=["ai"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_IMPORT_BYTES = 3 * 1024 * 1024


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
    check_rate(request, "upload", limit=60)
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
        try:
            shutil.rmtree(temp_dir)
        except Exception as exc:
            log.warning("Failed to cleanup temp directory %s: %s", temp_dir, exc)


@router.post("/import")
async def import_quiz(
    request: Request,
    data: dict[str, Any] = Body(...),
):
    check_rate(request, "import", limit=30)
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
            if not validate_external_url(str(response.url)):
                raise HTTPException(status_code=400, detail="The page redirected to a prohibited address.")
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
    check_rate(request, "generate")
    prompt = build_prompt(data.sources, data.model_dump())
    images = [source for source in data.sources if source.get("is_image")]

    try:
        raw, provider = await generate(prompt, images, requested=data.provider)
    except AIUnavailable as exc:
        log.warning("AI generation unavailable: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="No AI provider is available right now. Add GEMINI_API_KEY or OPENROUTER_API_KEY to .env, or start Ollama.",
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
        "models": {
            "openrouter": settings.openrouter_model,
            "gemini": settings.gemini_model,
            "ollama": settings.ollama_model,
        },
    }


@router.post("/ai/text")
async def ai_text(request: Request, data: AITextIn):
    """Generic text completion used by the study tools.

    The browser never sees provider keys; every tool goes through this route.
    """
    check_rate(request, "text", limit=80)
    try:
        raw, provider = await generate(
            data.prompt,
            [],
            requested=data.provider,
            system=data.system,
            temperature=data.temperature,
            max_tokens=data.max_tokens,
        )
    except AIUnavailable as exc:
        log.warning("AI text unavailable: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="No AI provider is available right now. Add GEMINI_API_KEY or OPENROUTER_API_KEY to .env, or start Ollama.",
        )
    except Exception as exc:  # pragma: no cover - defensive
        log.exception("AI text request failed")
        raise HTTPException(status_code=502, detail=f"AI request failed: {exc}")
    return {"text": raw, "provider": provider}


def _is_safe_host(hostname: str) -> bool:
    """Validate hostname resolves to a public IP (prevent DNS rebinding/SSRF)."""
    try:
        hostname = hostname.lower().rstrip(".")
        if not hostname:
            return False
        
        # Resolve hostname
        infos = socket.getaddrinfo(hostname, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
        for info in infos:
            ip_str = info[4][0]
            ip = ipaddress.ip_address(ip_str)
            # Reject private, loopback, link-local, multicast, reserved
            if not ip.is_global:
                return False
        return True
    except Exception:
        return False


async def _youtube_transcript(page: str) -> str:
    """Best-effort caption extraction from a YouTube watch page."""
    match = re.search(r'"captionTracks":(\[.*?\])', page)
    if not match:
        return ""
    try:
        tracks = json.loads(match.group(1))
    except Exception:
        return ""
    if not isinstance(tracks, list) or not tracks:
        return ""

    def rank(track: dict[str, Any]) -> tuple[int, int]:
        lang = str(track.get("languageCode") or "")
        return (0 if lang.startswith("en") else 1, 1 if track.get("kind") == "asr" else 0)

    tracks = [track for track in tracks if isinstance(track, dict) and track.get("baseUrl")]
    if not tracks:
        return ""
    track = sorted(tracks, key=rank)[0]
    url = html.unescape(str(track["baseUrl"]))
    parsed = urlparse(url)
    caption_host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"}:
        return ""
    if not (
        caption_host == "youtube.com"
        or caption_host.endswith(".youtube.com")
        or caption_host == "googlevideo.com"
        or caption_host.endswith(".googlevideo.com")
    ):
        return ""
    # Validate resolved IP is public (prevent DNS rebinding)
    if not _is_safe_host(caption_host):
        return ""
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            response = await client.get(url)
        final_host = (response.url.host or "").lower()
        if response.status_code != 200 or not (
            final_host == "youtube.com"
            or final_host.endswith(".youtube.com")
            or final_host == "googlevideo.com"
            or final_host.endswith(".googlevideo.com")
        ):
            return ""
        # Validate final redirect host too
        if not _is_safe_host(final_host):
            return ""
    except Exception:
        return ""
    rows = re.findall(r"<text[^>]*>(.*?)</text>", response.text, flags=re.DOTALL)
    lines = []
    for row in rows:
        value = html.unescape(re.sub(r"<[^>]+>", "", row)).strip()
        if value:
            lines.append(value)
    return " ".join(lines)


async def _fetch_web_source(url: str) -> tuple[str, str]:
    if not validate_external_url(url):
        raise HTTPException(status_code=400, detail="Invalid or prohibited URL for security reasons.")
    host = (urlparse(url).hostname or "").lower()
    
    # Pre-validate the initial host resolves to public IP
    if not _is_safe_host(host):
        raise HTTPException(status_code=400, detail="The host resolves to a private or invalid address.")
    
    try:
        async with httpx.AsyncClient(
            timeout=25,
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; QuizForge/2.0; +https://quizforge.tunnelmy.app)",
                "Accept-Language": "en",
            },
        ) as client:
            response = await client.get(url)
        if response.status_code != 200:
            raise HTTPException(status_code=400, detail="The page could not be fetched")
        final_url = str(response.url)
        if not validate_external_url(final_url):
            raise HTTPException(status_code=400, detail="The page redirected to a prohibited address.")
        # Validate final redirect host IP
        final_host = (urlparse(final_url).hostname or "").lower()
        if not _is_safe_host(final_host):
            raise HTTPException(status_code=400, detail="The redirect target resolves to a private address.")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="The page could not be fetched")

    raw = response.text[:MAX_IMPORT_BYTES * 2]
    if "youtube.com" in host or "youtu.be" in host:
        transcript = await _youtube_transcript(raw)
        if not transcript:
            raise HTTPException(
                status_code=400,
                detail="No captions were available for this video. Paste the transcript instead.",
            )
        return f"YouTube transcript ({url})", transcript

    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw, flags=re.DOTALL | re.IGNORECASE)
    title = html.unescape(re.sub(r"\s+", " ", title_match.group(1)).strip()) if title_match else host
    return f"{title} ({url})", _html_to_text(raw)


@router.post("/tools/summarize")
async def summarize_source(request: Request, data: SummarizeIn):
    """Summarise pasted text, an uploaded extract, or a public URL."""
    check_rate(request, "summarize", limit=40)
    text = tool_service.clean_text(data.text)
    source = "Pasted text"
    if data.url.strip():
        source, fetched = await _fetch_web_source(data.url.strip())
        text = tool_service.clean_text((text + "\n\n" + fetched).strip())

    if len(text) < 40:
        raise HTTPException(status_code=400, detail="Add at least a paragraph, a file, or a public URL.")

    length = data.length if data.length in {"brief", "standard", "detailed"} else "standard"
    fallback = tool_service.local_summary(text, source, length)

    try:
        raw, provider = await generate(
            tool_service.summary_prompt(text, source, length, data.style),
            [],
            system="You are a precise study assistant. Ground every statement in the supplied source.",
            temperature=0.25,
            max_tokens=4096,
        )
        parsed = tool_service.parse_summary(raw, text, source)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Summary falling back to local extraction: %s", exc)
    except Exception:
        log.exception("Summary generation failed; using local extraction")

    fallback["note"] = "AI was unavailable, so this is an extractive summary. Every quote is copied from the source."
    return fallback


@router.post("/tools/mindmap")
async def build_mindmap(request: Request, data: MindmapIn):
    """Expand a topic or notes into a checked, depth-limited tree."""
    check_rate(request, "mindmap", limit=40)
    topic = data.topic.strip()
    text = tool_service.clean_text(data.text)
    if not topic and not text:
        raise HTTPException(status_code=400, detail="Add a topic or some notes first.")

    fallback = tool_service.local_mindmap(topic, text)
    try:
        raw, provider = await generate(
            tool_service.mindmap_prompt(topic, text, data.depth),
            [],
            system="You build accurate, compact study mind maps. Return JSON only.",
            temperature=0.35,
            max_tokens=4096,
        )
        parsed = tool_service.parse_mindmap(raw, topic, text)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Mind map falling back to local outline: %s", exc)
    except Exception:
        log.exception("Mind map generation failed; using local outline")

    fallback["provider"] = "local"
    if not fallback.get("children"):
        fallback["note"] = "Add notes or an outline for branches, or configure an AI provider."
    return fallback


@router.post("/tools/presentation")
async def build_presentation(request: Request, data: PresentationIn):
    """Turn a topic or notes into a slide deck with speaker notes."""
    check_rate(request, "presentation", limit=30)
    topic = data.topic.strip()
    text = tool_service.clean_text(data.text)
    if not topic and not text:
        raise HTTPException(status_code=400, detail="Add a topic or some notes first.")

    fallback = tool_service.local_presentation(topic, text, data.slides)
    try:
        raw, provider = await generate(
            tool_service.presentation_prompt(topic, text, data.slides, data.style, data.audience),
            [],
            system="You build accurate, concise presentation decks. Return JSON only.",
            temperature=0.4,
            max_tokens=4096,
        )
        parsed = tool_service.parse_presentation(raw, topic, text, data.slides)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Presentation falling back to local outline: %s", exc)
    except Exception:
        log.exception("Presentation generation failed; using local outline")

    fallback["provider"] = "local"
    fallback["note"] = "AI was unavailable, so this deck was built from your notes. Edit any slide."
    return fallback


@router.post("/tools/roadmap")
async def build_roadmap(request: Request, data: RoadmapIn):
    """Build a day-by-day study roadmap, with a local planner fallback."""
    check_rate(request, "roadmap", limit=30)
    topic = data.topic.strip()
    text = tool_service.clean_text(data.text)
    if not topic and not text:
        raise HTTPException(status_code=400, detail="Add a topic or some notes first.")

    fallback = tool_service.local_roadmap(
        topic, text, data.deadline, data.days, data.hours_per_day, data.level
    )
    try:
        raw, provider = await generate(
            tool_service.roadmap_prompt(
                topic, text, data.deadline, data.days, data.hours_per_day, data.level
            ),
            [],
            system="You build realistic, accurate study roadmaps. Return JSON only.",
            temperature=0.35,
            max_tokens=4096,
        )
        parsed = tool_service.parse_roadmap(
            raw, topic, text, data.deadline, data.days, data.hours_per_day, data.level
        )
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Roadmap falling back to local planner: %s", exc)
    except Exception:
        log.exception("Roadmap generation failed; using local planner")

    fallback["provider"] = "local"
    fallback["note"] = "AI was unavailable, so this plan was built locally. Edit any day."
    return fallback


@router.post("/tools/rewrite")
async def rewrite_text(request: Request, data: RewriteIn):
    """Rewrite text in a target tone, returning the changes for a diff view."""
    check_rate(request, "rewrite", limit=40)
    text = tool_service.clean_text(data.text)
    if len(text) < 10:
        raise HTTPException(status_code=400, detail="Add at least a sentence to rewrite.")

    tone = data.tone if data.tone in tool_service.TONE_PRESETS else "neutral"
    fallback = tool_service.local_rewrite(text, tone, data.strength)
    try:
        raw, provider = await generate(
            tool_service.rewrite_prompt(text, tone, data.strength, data.keep_meaning),
            [],
            system="You rewrite text while preserving meaning. Return JSON only.",
            temperature=0.4,
            max_tokens=4096,
        )
        parsed = tool_service.parse_rewrite(raw, text, tone, data.strength)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Rewrite falling back to local rules: %s", exc)
    except Exception:
        log.exception("Rewrite failed; using local rules")

    fallback["note"] = "AI was unavailable, so a light local rewrite was applied. Add a provider for a stronger pass."
    return fallback


@router.post("/tools/essay")
async def essay_feedback(request: Request, data: EssayIn):
    """Mark an essay against a simple rubric and return a rewrite plan."""
    check_rate(request, "essay", limit=30)
    text = tool_service.clean_text(data.text)
    if len(re.findall(r"[A-Za-z0-9'’-]+", text)) < 40:
        raise HTTPException(status_code=400, detail="Paste at least a short paragraph to mark.")

    question = data.question.strip()
    fallback = tool_service.local_essay_feedback(text, question, data.level)
    try:
        raw, provider = await generate(
            tool_service.essay_prompt(text, question, data.level),
            [],
            system="You are a fair, specific examiner and writing coach. Return JSON only.",
            temperature=0.35,
            max_tokens=4096,
        )
        parsed = tool_service.parse_essay(raw, text, question, data.level)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Essay marking falling back to heuristics: %s", exc)
    except Exception:
        log.exception("Essay marking failed; using heuristics")

    fallback["note"] = "AI was unavailable, so this is a heuristic review. Use it as a checklist, then ask a teacher for a full mark."
    return fallback


@router.post("/tools/feynman")
async def feynman_review(request: Request, data: FeynmanIn):
    """Evaluate a plain-English Feynman explanation and surface gaps."""
    check_rate(request, "feynman", limit=30)
    topic = tool_service.clean_text(data.topic)
    explanation = tool_service.clean_text(data.explanation)
    if len(re.findall(r"[A-Za-z0-9'’-]+", explanation)) < 12:
        raise HTTPException(status_code=400, detail="Write at least a sentence or two explaining the topic.")

    source = tool_service.clean_text(data.source)
    audience = data.audience.strip() or "12-year-old"
    fallback = tool_service.local_feynman(topic, explanation, source, audience)
    try:
        raw, provider = await generate(
            tool_service.feynman_prompt(topic, explanation, source, audience),
            [],
            system="You are a sharp, encouraging Feynman-technique tutor. Return JSON only.",
            temperature=0.35,
            max_tokens=2048,
        )
        parsed = tool_service.parse_feynman(raw, topic, explanation, source, audience)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Feynman Lab falling back to local check: %s", exc)
    except Exception:
        log.exception("Feynman Lab failed; using local check")

    fallback["note"] = "AI was unavailable, so this is a quick local clarity check."
    return fallback


@router.post("/tools/worksheet")
async def horizon_worksheet(request: Request, data: WorksheetIn):
    """Generate a stage-calibrated mastery worksheet for AuTron Horizon."""
    check_rate(request, "worksheet", limit=30)
    topic = tool_service.clean_text(data.topic)
    if not topic:
        raise HTTPException(status_code=400, detail="Enter a topic for the worksheet.")

    subject = data.subject.strip() or "General"
    grade = data.grade.strip() or "Grade 9"
    source = tool_service.clean_text(data.source)
    fallback = tool_service.local_worksheet(topic, subject, grade, data.stage, data.count, source)
    try:
        raw, provider = await generate(
            tool_service.worksheet_prompt(topic, subject, grade, data.stage, data.count, source),
            [],
            system="You are a curriculum designer writing stage-calibrated mastery worksheets. Return JSON only.",
            temperature=0.4,
            max_tokens=3072,
        )
        parsed = tool_service.parse_worksheet(raw, topic, subject, grade, data.stage, data.count, source)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Horizon worksheet falling back to local templates: %s", exc)
    except Exception:
        log.exception("Horizon worksheet failed; using local templates")

    fallback["note"] = "AI was unavailable, so a guided template worksheet was generated."
    return fallback
