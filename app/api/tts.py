"""Optional server-side text-to-speech via a Pocket TTS server.

Pocket TTS (https://github.com/kyutai-labs/pocket-tts) runs as a separate
service on the port right after QuizForge: 8001 when QuizForge is on 8000,
or 3002 for the dev package on 3001. Override with ``POCKET_TTS_URL`` or set
it to ``off`` to disable server voices. ``POST /tts`` accepts ``text`` and
``voice_url`` form fields and returns streaming ``audio/wav``.
Pocket TTS is the only voice engine; there is no browser speech fallback.
"""

from __future__ import annotations

import logging
import time

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app.api import ai as ai_api
from app.config import settings

log = logging.getLogger("quizforge.tts")
router = APIRouter(prefix="/api/v1", tags=["tts"])

MAX_TTS_CHARS = 4000

# Short health-probe cache so opening Settings never hammers the TTS server.
_PROBE_OK_TTL = 30.0
_PROBE_FAIL_TTL = 5.0
_probe_cache: dict[str, tuple[bool, float]] = {}


class SpeakIn(BaseModel):
    text: str = ""
    voice: str = ""


def _voice_label(voice_id: str) -> str:
    label = " ".join(part.capitalize() for part in voice_id.replace("-", "_").split("_") if part)
    return label or voice_id


def _base_url() -> str:
    return settings.pocket_tts_url.strip().rstrip("/")


def _configured() -> bool:
    return bool(_base_url())


def clear_probe_cache() -> None:
    _probe_cache.clear()


async def _probe(base: str, fresh: bool = False) -> bool:
    """Return True when the Pocket TTS server answers its /health endpoint."""
    now = time.monotonic()
    cached = _probe_cache.get(base)
    if not fresh and cached and cached[1] > now:
        return cached[0]
    ok = False
    try:
        timeout = httpx.Timeout(2.0, connect=1.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(f"{base}/health")
        ok = resp.status_code == 200
    except (httpx.HTTPError, ValueError):
        ok = False
    _probe_cache[base] = (ok, now + (_PROBE_OK_TTL if ok else _PROBE_FAIL_TTL))
    return ok


@router.get("/tts/voices")
async def tts_voices(fresh: bool = False):
    """List server voices only while Pocket TTS is configured and reachable."""
    enabled = _configured()
    base = _base_url()
    available = await _probe(base, fresh=fresh) if enabled else False
    voices = []
    default_voice = ""
    if available:
        voices = [
            {"id": name, "name": _voice_label(name), "provider": "pocket-tts"}
            for name in settings.pocket_tts_voices
        ]
        if voices:
            default_voice = "alba" if any(v["id"] == "alba" for v in voices) else voices[0]["id"]
    return {
        "provider": "pocket-tts",
        "enabled": enabled,
        "available": available,
        "configured": available and bool(voices),
        "default": default_voice,
        "voices": voices,
    }


@router.post("/tts/speak")
async def tts_speak(request: Request, data: SpeakIn):
    """Generate speech on the configured Pocket TTS server and return WAV audio."""
    ai_api._check_rate(request, "tts", limit=120)
    text = (data.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text is empty.")
    text = text[:MAX_TTS_CHARS]

    base = _base_url()
    if not base:
        raise HTTPException(status_code=503, detail="Server voice is not configured.")

    voice = (data.voice or "").strip()
    if voice and voice not in settings.pocket_tts_voices:
        raise HTTPException(status_code=400, detail="Unknown voice.")

    form = {"text": text}
    if voice:
        form["voice_url"] = voice

    timeout = httpx.Timeout(float(settings.pocket_tts_timeout), connect=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            upstream = await client.post(f"{base}/tts", data=form)
    except httpx.TimeoutException as exc:
        log.warning("Pocket TTS timed out: %s", exc)
        raise HTTPException(status_code=504, detail="Server voice timed out.") from exc
    except httpx.HTTPError as exc:
        log.warning("Pocket TTS request failed: %s", exc)
        raise HTTPException(status_code=502, detail="Server voice is unavailable right now.") from exc

    if upstream.status_code >= 400:
        log.warning("Pocket TTS returned %s: %s", upstream.status_code, upstream.text[:200])
        raise HTTPException(status_code=502, detail="Server voice could not generate audio.")

    audio = upstream.content
    if not audio:
        raise HTTPException(status_code=502, detail="Server voice returned no audio.")

    media_type = (upstream.headers.get("content-type", "audio/wav") or "audio/wav").split(";")[0].strip()
    return Response(content=audio, media_type=media_type or "audio/wav", headers={"Cache-Control": "no-store"})
