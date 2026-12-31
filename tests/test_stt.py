"""whisper.cpp speech-to-text service and endpoint tests."""

from __future__ import annotations

import io
import wave
from pathlib import Path

import pytest

from app.config import settings
from app.services import stt

ROOT = Path(__file__).resolve().parent.parent


def _wav(seconds: float = 0.2, rate: int = 16000, channels: int = 1, width: int = 2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds) * channels)
    return buf.getvalue()


@pytest.fixture
def whisper_settings():
    fields = ("whisper_cpp_bin", "whisper_cpp_model", "whisper_cpp_threads", "whisper_cpp_timeout")
    old = {name: getattr(settings, name) for name in fields}

    def apply(binary: str = "", model: str = ""):
        object.__setattr__(settings, "whisper_cpp_bin", str(binary))
        object.__setattr__(settings, "whisper_cpp_model", str(model))
        object.__setattr__(settings, "whisper_cpp_threads", 2)
        object.__setattr__(settings, "whisper_cpp_timeout", 30)

    yield apply
    for name, value in old.items():
        object.__setattr__(settings, name, value)


def _fake_whisper(tmp_path: Path) -> tuple[Path, Path, Path]:
    log = tmp_path / "args.log"
    script = tmp_path / "fake-whisper"
    script.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$@" > "{log}"\n'
        'out=""\n'
        'while [ $# -gt 0 ]; do\n'
        '  if [ "$1" = "-of" ]; then shift; out="$1"; fi\n'
        '  shift\n'
        'done\n'
        'printf "  hello from whisper  " > "$out.txt"\n'
        'exit 0\n'
    )
    script.chmod(0o755)
    model = tmp_path / "ggml-test.bin"
    model.write_bytes(b"fake-model")
    return script, model, log


def test_stt_status_unavailable_without_binary_or_model(whisper_settings, monkeypatch):
    whisper_settings("", "")
    monkeypatch.setattr(stt.shutil, "which", lambda name: None)
    data = stt.status()
    assert data["provider"] == "whisper.cpp"
    assert data["available"] is False
    assert "WHISPER_CPP_BIN" in data["reason"]


def test_validate_wav_rejects_bad_audio():
    with pytest.raises(stt.InvalidAudio):
        stt.validate_wav(b"")
    with pytest.raises(stt.InvalidAudio):
        stt.validate_wav(b"not a wav file")
    with pytest.raises(stt.InvalidAudio):
        stt.validate_wav(_wav(rate=8000))
    with pytest.raises(stt.InvalidAudio):
        stt.validate_wav(_wav(channels=2))
    with pytest.raises(stt.InvalidAudio):
        stt.validate_wav(_wav(seconds=301))
    assert stt.validate_wav(_wav()) == 0


def test_transcribe_runs_whisper_cli_without_shell(whisper_settings, tmp_path):
    script, model, log = _fake_whisper(tmp_path)
    whisper_settings(script, model)
    data = stt.status()
    assert data["available"] is True
    result = stt.transcribe_wav(_wav(), language="en", prompt="QuizForge")
    assert result == {"text": "hello from whisper", "provider": "whisper.cpp", "language": "en"}
    args = log.read_text().splitlines()
    assert args[args.index("-m") + 1] == str(model)
    assert args[args.index("-l") + 1] == "en"
    assert args[args.index("-t") + 1] == "2"
    assert "-nt" in args and "-np" in args and "-otxt" in args
    assert "--prompt" in args and "QuizForge" in args


def test_transcribe_rejects_unsafe_language_and_unconfigured(whisper_settings, tmp_path, monkeypatch):
    whisper_settings("", "")
    monkeypatch.setattr(stt.shutil, "which", lambda name: None)
    with pytest.raises(stt.STTUnavailable):
        stt.transcribe_wav(_wav())
    script, model, log = _fake_whisper(tmp_path)
    whisper_settings(script, model)
    result = stt.transcribe_wav(_wav(), language="--help;rm")
    assert result["language"] == "auto"
    args = log.read_text().splitlines()
    assert args[args.index("-l") + 1] == "auto"


def test_stt_endpoints(client, whisper_settings, tmp_path):
    from tests.helpers import auth_headers, signup

    whisper_settings("", "")
    res = client.get("/api/v1/stt/status")
    assert res.status_code == 200
    assert res.json()["available"] is False

    # Anonymous transcription is not allowed.
    client.cookies.clear()
    anon = client.post(
        "/api/v1/stt/transcribe",
        files={"file": ("speech.wav", _wav(), "audio/wav")},
        data={"language": "en"},
    )
    assert anon.status_code == 401

    headers = auth_headers(signup(client, "sttuser", "correct-horse-battery"))

    script, model, _ = _fake_whisper(tmp_path)
    whisper_settings(script, model)
    res = client.get("/api/v1/stt/status")
    assert res.status_code == 200 and res.json()["available"] is True

    res = client.post(
        "/api/v1/stt/transcribe",
        files={"file": ("speech.wav", _wav(), "audio/wav")},
        data={"language": "en"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["text"] == "hello from whisper"

    res = client.post(
        "/api/v1/stt/transcribe",
        files={"file": ("speech.wav", b"not-a-wav", "audio/wav")},
        headers=headers,
    )
    assert res.status_code == 400

    res = client.post("/api/v1/stt/transcribe", data={"language": "en"}, headers=headers)
    assert res.status_code == 422


def test_stt_endpoint_maps_service_errors(client, monkeypatch):
    from tests.helpers import auth_headers, signup

    headers = auth_headers(signup(client, "stterr", "correct-horse-battery"))

    def unavailable(*args, **kwargs):
        raise stt.STTUnavailable("not configured")

    monkeypatch.setattr(stt, "transcribe_wav", unavailable)
    res = client.post("/api/v1/stt/transcribe", files={"file": ("a.wav", _wav(), "audio/wav")}, headers=headers)
    assert res.status_code == 503

    def timeout(*args, **kwargs):
        raise stt.STTTimeout("timed out")

    monkeypatch.setattr(stt, "transcribe_wav", timeout)
    res = client.post("/api/v1/stt/transcribe", files={"file": ("a.wav", _wav(), "audio/wav")}, headers=headers)
    assert res.status_code == 504


def test_frontend_uses_whisper_stt_not_browser_recognition():
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    main = (ROOT / "app" / "main.py").read_text()
    assert "SpeechRecognition" not in js
    assert "webkitSpeechRecognition" not in js
    assert "/api/v1/stt/status" in js and "/api/v1/stt/transcribe" in js
    assert "qfStartRecording" in js and "qfTranscribeBlob" in js and "qfEncodeWav" in js
    assert 'id="ot-exam-btn"' in html
    assert "WHISPER_CPP_BIN" in (ROOT / ".env.example").read_text()
    assert (ROOT / "STT.md").exists()
    assert "microphone=(self)" in main
    assert "media-src 'self' blob: data:" in main
