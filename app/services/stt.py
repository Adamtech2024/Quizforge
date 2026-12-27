"""Optional server-side speech-to-text via whisper.cpp.

The frontend records 16 kHz mono 16-bit WAV audio in the browser and posts it
to ``/api/v1/stt/transcribe``. This module validates the WAV, runs the
whisper.cpp CLI in a temporary directory without a shell, and returns the
transcript. No audio is stored after the request completes.
"""

from __future__ import annotations

import io
import logging
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

from app.config import settings

log = logging.getLogger("quizforge.stt")

PROVIDER = "whisper.cpp"
MAX_AUDIO_BYTES = 8 * 1024 * 1024
MAX_AUDIO_SECONDS = 300
SAMPLE_RATE = 16000


class STTError(RuntimeError):
    """Base error for speech-to-text failures."""


class STTUnavailable(STTError):
    """whisper.cpp or its model is not configured/executable."""


class InvalidAudio(STTError):
    """The uploaded file is not a supported 16 kHz mono 16-bit WAV."""


class STTTimeout(STTError):
    """whisper.cpp took too long."""


def _resolve_binary() -> str:
    raw = (settings.whisper_cpp_bin or "").strip()
    if raw:
        path = Path(raw).expanduser()
        if path.exists() and path.is_file():
            return str(path)
        found = shutil.which(raw)
        return found or raw
    for name in ("whisper-cli", "whisper-cpp"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def _resolve_model() -> str:
    raw = (settings.whisper_cpp_model or "").strip()
    if not raw:
        return ""
    path = Path(raw).expanduser()
    return str(path)


def _binary_ready(binary: str) -> bool:
    if not binary:
        return False
    path = Path(binary)
    if path.exists():
        return path.is_file() and os.access(path, os.X_OK)
    return bool(shutil.which(binary))


def status() -> dict[str, Any]:
    """Return public availability info without exposing server filesystem paths."""
    binary = _resolve_binary()
    model = _resolve_model()
    binary_ok = _binary_ready(binary) if binary else False
    model_ok = bool(model) and Path(model).is_file()
    if binary_ok and model_ok:
        reason = ""
    elif not binary_ok and not model_ok:
        reason = "Set WHISPER_CPP_BIN (whisper-cli) and WHISPER_CPP_MODEL (ggml .bin model)."
    elif not binary_ok:
        reason = "whisper.cpp binary not found. Set WHISPER_CPP_BIN to whisper-cli."
    else:
        reason = "whisper.cpp model not found. Set WHISPER_CPP_MODEL to a ggml .bin model."
    return {
        "provider": PROVIDER,
        "available": bool(binary_ok and model_ok),
        "configured": bool(binary_ok and model_ok),
        "reason": reason,
    }


def validate_wav(audio: bytes) -> int:
    """Validate 16 kHz mono 16-bit PCM WAV; return duration in seconds."""
    if not audio:
        raise InvalidAudio("Audio is empty.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise InvalidAudio("Audio is too large. Keep clips under 8 MB.")
    try:
        with wave.open(io.BytesIO(audio), "rb") as wav:
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            rate = wav.getframerate()
            frames = wav.getnframes()
    except (wave.Error, EOFError) as exc:
        raise InvalidAudio("Audio must be a WAV file.") from exc
    if channels != 1:
        raise InvalidAudio("Audio must be mono.")
    if width != 2:
        raise InvalidAudio("Audio must be 16-bit PCM.")
    if rate != SAMPLE_RATE:
        raise InvalidAudio("Audio must be 16 kHz.")
    if frames <= 0:
        raise InvalidAudio("Audio has no samples.")
    duration = frames / float(rate)
    if duration > MAX_AUDIO_SECONDS:
        raise InvalidAudio(f"Audio is too long. Maximum {MAX_AUDIO_SECONDS} seconds per request.")
    return int(duration)


def transcribe_wav(audio: bytes, language: str = "", prompt: str = "") -> dict[str, Any]:
    """Transcribe validated WAV bytes with the whisper.cpp CLI."""
    validate_wav(audio)
    binary = _resolve_binary()
    model = _resolve_model()
    if not (_binary_ready(binary) and model and Path(model).is_file()):
        raise STTUnavailable("whisper.cpp is not configured on this server.")

    lang = (language or "").strip().lower()[:16] or "auto"
    # whisper.cpp accepts ISO language codes like "en"; reject flags/odd values.
    if not lang.replace("-", "").replace("_", "").isalnum():
        lang = "auto"
    prompt_text = (prompt or "").strip()[:400]

    with tempfile.TemporaryDirectory(prefix="qf-stt-") as tmp:
        tmp_path = Path(tmp)
        wav_path = tmp_path / "audio.wav"
        out_prefix = tmp_path / "transcript"
        wav_path.write_bytes(audio)
        cmd = [
            binary,
            "-m", model,
            "-f", str(wav_path),
            "-l", lang,
            "-t", str(max(1, int(settings.whisper_cpp_threads))),
            "-nt",
            "-np",
            "-otxt",
            "-of", str(out_prefix),
        ]
        if prompt_text:
            cmd.extend(["--prompt", prompt_text])
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=max(10, int(settings.whisper_cpp_timeout)),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise STTTimeout("whisper.cpp timed out.") from exc
        except OSError as exc:
            raise STTUnavailable("whisper.cpp could not be started.") from exc
        if proc.returncode != 0:
            log.warning("whisper.cpp failed (%s): %s", proc.returncode, (proc.stderr or "")[:500])
            raise STTError("whisper.cpp could not transcribe the audio.")
        txt_path = Path(str(out_prefix) + ".txt")
        text = ""
        if txt_path.is_file():
            text = txt_path.read_text(encoding="utf-8", errors="replace")
        elif proc.stdout:
            text = proc.stdout
        text = " ".join(text.replace("\r", " ").replace("\n", " ").split())
        return {"text": text, "provider": PROVIDER, "language": lang}
