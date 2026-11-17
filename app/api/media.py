"""Media & language endpoints: OTranslator, Podcast, Lecture."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from app.api import ai as ai_api
from app.schemas import LectureIn, PodcastIn, TranslateIn
from app.services import media as media_service
from app.services.ai import AIUnavailable, generate

log = logging.getLogger("quizforge.media")
router = APIRouter(prefix="/api/v1", tags=["media"])


# ─────────────────────────── OTranslator ───────────────────────────


@router.post("/tools/translate")
async def translate(request: Request, data: TranslateIn):
    """Translate text, with a keyless fallback when no AI provider is set."""
    ai_api._check_rate(request, "translate", limit=30)
    text = media_service.clean_text(data.text)
    if not text:
        raise HTTPException(status_code=400, detail="Paste some text to translate first.")
    source = media_service.resolve_language(data.source, "auto", allow_auto=True)
    target = media_service.resolve_language(data.target, "en", allow_auto=False)
    if target == "auto":
        target = "en"
    register = data.formality if data.formality in media_service.REGISTERS else "neutral"
    text = text[: media_service.MAX_TRANSLATE_CHARS]

    if source != "auto" and source == target:
        result = media_service.local_translation(text, source, target, translated=text, provider="local")
        result["note"] = "Source and target are the same language — nothing to translate."
        return result

    try:
        raw, provider = await generate(
            media_service.translate_prompt(text, source, target, register, data.glossary),
            [],
            system=(
                "You are a meticulous professional translator. Preserve meaning, register, and "
                "formatting exactly. Return JSON only."
            ),
            temperature=0.2,
            max_tokens=8192,
        )
        parsed = media_service.parse_translation(raw, text, source, target)
        if parsed:
            parsed["provider"] = provider
            return parsed
    except AIUnavailable as exc:
        log.info("Translate falling back to keyless translator: %s", exc)
    except Exception:
        log.exception("Translate generation failed; using keyless fallback")

    translated = ""
    try:
        translated = await media_service.mymemory_translate(text, source, target)
    except media_service.TranslateUnavailable as exc:
        log.info("Keyless translator unavailable: %s", exc)
    except Exception:
        log.exception("Keyless translator failed")

    result = media_service.local_translation(text, source, target, translated=translated)
    if translated:
        result["note"] = (
            "AI was unavailable, so this used the built-in keyless translator. "
            "Check names, idioms, and specialised vocabulary."
        )
    else:
        result["note"] = (
            "AI was unavailable and no offline translator could be reached, so the text is "
            "shown unchanged with its formatting preserved."
        )
    return result


# ─────────────────────────── Podcast ───────────────────────────


@router.post("/tools/podcast")
async def podcast(request: Request, data: PodcastIn):
    """Turn material into a two-host script you can play for free."""
    ai_api._check_rate(request, "podcast", limit=15)
    topic = media_service.clean_text(data.topic)[:200]
    text = media_service.clean_text(data.text)
    if not topic and len(text) < 40:
        raise HTTPException(status_code=400, detail="Give a topic or paste some material first.")
    hosts = media_service.normalize_hosts(data.hosts)
    style = data.style if data.style in media_service.PODCAST_STYLES else "conversation"
    level = data.level if data.level in media_service.PODCAST_LEVELS else "standard"
    minutes = max(1, min(20, int(data.minutes)))

    fallback = media_service.local_podcast(topic, text, hosts, minutes, style)
    try:
        raw, provider = await generate(
            media_service.podcast_prompt(topic, text, hosts, minutes, style, level),
            [],
            system=(
                "You write warm, accurate two-host study podcasts. Stay grounded in the supplied "
                "material. Return JSON only."
            ),
            temperature=0.7,
            max_tokens=8192,
        )
        parsed = media_service.parse_podcast(raw, topic, hosts, style)
        if parsed:
            parsed["provider"] = provider
            parsed["minutes"] = minutes
            parsed["level"] = level
            return parsed
    except AIUnavailable as exc:
        log.info("Podcast falling back to local script: %s", exc)
    except Exception:
        log.exception("Podcast generation failed; using local script")

    fallback["minutes"] = minutes
    fallback["level"] = level
    fallback["note"] = (
        "AI was unavailable, so this is a ready-to-play script assembled from your own material."
    )
    return fallback


# ─────────────────────────── Lecture ───────────────────────────


@router.post("/tools/lecture")
async def lecture(request: Request, data: LectureIn):
    """Turn a lecture transcript into notes, highlights, terms, and questions."""
    ai_api._check_rate(request, "lecture", limit=20)
    transcript = media_service.clean_text(data.transcript)
    if len(transcript) < 20:
        raise HTTPException(status_code=400, detail="Paste or dictate a little more of the lecture first.")
    title = media_service.clean_text(data.title)[:160]
    focus = media_service.clean_text(data.focus)[:200]
    style = data.style if data.style in media_service.LECTURE_STYLES else "notes"

    fallback = media_service.local_lecture(title, transcript, focus, style)
    try:
        raw, provider = await generate(
            media_service.lecture_prompt(title, transcript, focus, style),
            [],
            system=(
                "You turn spoken lectures into faithful, well-structured study notes. Never invent "
                "facts or names. Return JSON only."
            ),
            temperature=0.3,
            max_tokens=8192,
        )
        parsed = media_service.parse_lecture(raw, title, transcript)
        if parsed:
            parsed["provider"] = provider
            parsed["style"] = style
            return parsed
    except AIUnavailable as exc:
        log.info("Lecture falling back to local notes: %s", exc)
    except Exception:
        log.exception("Lecture generation failed; using local notes")

    fallback["note"] = (
        "AI was unavailable, so these notes were extracted directly from your transcript."
    )
    return fallback
