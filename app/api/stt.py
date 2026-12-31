"""Server-side speech-to-text endpoint backed by whisper.cpp."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app import models
from app.accounts.auth import require_user
from app.api import ai as ai_api
from app.services import stt

log = logging.getLogger("quizforge.stt_api")
router = APIRouter(prefix="/api/v1/stt", tags=["stt"])


@router.get("/status")
def stt_status():
    """Report whether whisper.cpp STT is configured on this server."""
    return stt.status()


@router.post("/transcribe")
async def stt_transcribe(
    request: Request,
    file: UploadFile = File(...),
    language: str = Form(default=""),
    prompt: str = Form(default=""),
    user: models.User = Depends(require_user),
):
    """Transcribe a 16 kHz mono 16-bit WAV recording."""
    ai_api._check_rate(request, "stt", limit=300, identifier=str(user.id))
    data = await file.read(stt.MAX_AUDIO_BYTES + 1)
    if len(data) > stt.MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio is too large. Keep clips under 8 MB.")
    if not data:
        raise HTTPException(status_code=400, detail="Audio is empty.")
    try:
        return await run_in_threadpool(stt.transcribe_wav, data, language, prompt)
    except stt.InvalidAudio as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except stt.STTUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except stt.STTTimeout as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except stt.STTError as exc:
        log.warning("STT failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
