"""Optional server-side TTS (Pocket TTS) endpoints and port pairing."""

from __future__ import annotations

import pytest

from app.api import tts as tts_api
from app.config import _default_pocket_tts_url, _resolve_pocket_tts_url, settings


@pytest.fixture()
def pocket_settings(monkeypatch):
    """Temporarily configure Pocket TTS settings on the frozen settings object."""
    original = {
        "pocket_tts_url": settings.pocket_tts_url,
        "pocket_tts_voices": settings.pocket_tts_voices,
        "pocket_tts_timeout": settings.pocket_tts_timeout,
    }

    def apply(url="", voices=("alba", "marius"), timeout=30):
        object.__setattr__(settings, "pocket_tts_url", url)
        object.__setattr__(settings, "pocket_tts_voices", tuple(voices))
        object.__setattr__(settings, "pocket_tts_timeout", timeout)
        tts_api.clear_probe_cache()

    apply()
    yield apply
    tts_api.clear_probe_cache()
    for key, value in original.items():
        object.__setattr__(settings, key, value)


class _FakeResponse:
    def __init__(self, status_code=200, content=b"RIFFfakewav", headers=None, text=""):
        self.status_code = status_code
        self.content = content
        self.headers = headers or {"content-type": "audio/wav"}
        self.text = text


class _FakeAsyncClient:
    post_calls: list[dict] = []
    get_calls: list[dict] = []
    response = _FakeResponse()
    health_response = _FakeResponse(
        content=b'{"status":"healthy"}', headers={"content-type": "application/json"}
    )
    health_error: Exception | None = None
    error: Exception | None = None

    def __init__(self, *args, **kwargs):
        self.timeout = kwargs.get("timeout")

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kwargs):
        _FakeAsyncClient.get_calls.append({"url": url})
        if _FakeAsyncClient.health_error is not None:
            raise _FakeAsyncClient.health_error
        return _FakeAsyncClient.health_response

    async def post(self, url, data=None):
        _FakeAsyncClient.post_calls.append({"url": url, "data": data})
        if _FakeAsyncClient.error is not None:
            raise _FakeAsyncClient.error
        return _FakeAsyncClient.response


@pytest.fixture()
def fake_upstream(monkeypatch):
    _FakeAsyncClient.post_calls = []
    _FakeAsyncClient.get_calls = []
    _FakeAsyncClient.response = _FakeResponse()
    _FakeAsyncClient.health_response = _FakeResponse(
        content=b'{"status":"healthy"}', headers={"content-type": "application/json"}
    )
    _FakeAsyncClient.health_error = None
    _FakeAsyncClient.error = None
    monkeypatch.setattr(tts_api.httpx, "AsyncClient", _FakeAsyncClient)
    return _FakeAsyncClient


def test_default_pocket_tts_port_pairing():
    assert _default_pocket_tts_url(8000) == "http://127.0.0.1:8001"
    assert _default_pocket_tts_url(3001) == "http://127.0.0.1:3002"


def test_pocket_tts_url_env_override(monkeypatch):
    monkeypatch.delenv("POCKET_TTS_URL", raising=False)
    assert _resolve_pocket_tts_url(3001) == "http://127.0.0.1:3002"
    monkeypatch.setenv("POCKET_TTS_URL", "http://tts.local:9000/")
    assert _resolve_pocket_tts_url(8000) == "http://tts.local:9000"
    for value in ("off", "OFF", "none", "disabled", "0", "false"):
        monkeypatch.setenv("POCKET_TTS_URL", value)
        assert _resolve_pocket_tts_url(8000) == ""


def test_voices_disabled_by_default(client, pocket_settings, fake_upstream):
    pocket_settings(url="")
    r = client.get("/api/v1/tts/voices")
    assert r.status_code == 200
    body = r.json()
    assert body["configured"] is False
    assert body["enabled"] is False
    assert body["available"] is False
    assert body["voices"] == []
    assert fake_upstream.get_calls == []


def test_voices_lists_catalog_when_pocket_tts_is_up(client, pocket_settings, fake_upstream):
    pocket_settings(url="http://127.0.0.1:8090", voices=("alba", "bill_boerst"))
    r = client.get("/api/v1/tts/voices")
    assert r.status_code == 200
    body = r.json()
    assert body["enabled"] is True
    assert body["available"] is True
    assert body["configured"] is True
    assert [v["id"] for v in body["voices"]] == ["alba", "bill_boerst"]
    assert body["voices"][1]["name"] == "Bill Boerst"
    assert fake_upstream.get_calls == [{"url": "http://127.0.0.1:8090/health"}]


def test_voices_hidden_when_pocket_tts_is_down(client, pocket_settings, fake_upstream):
    pocket_settings(url="http://127.0.0.1:8090")
    fake_upstream.health_error = tts_api.httpx.ConnectError("refused")
    r = client.get("/api/v1/tts/voices")
    assert r.status_code == 200
    body = r.json()
    assert body["enabled"] is True
    assert body["available"] is False
    assert body["configured"] is False
    assert body["voices"] == []


def test_probe_is_cached_and_fresh_bypasses_cache(client, pocket_settings, fake_upstream):
    pocket_settings(url="http://127.0.0.1:8090", voices=("alba",))
    assert client.get("/api/v1/tts/voices").json()["configured"] is True
    assert client.get("/api/v1/tts/voices").json()["configured"] is True
    assert len(fake_upstream.get_calls) == 1
    assert client.get("/api/v1/tts/voices?fresh=1").json()["configured"] is True
    assert len(fake_upstream.get_calls) == 2


def test_speak_requires_configuration(client, pocket_settings):
    pocket_settings(url="")
    r = client.post("/api/v1/tts/speak", json={"text": "Hello", "voice": "alba"})
    assert r.status_code == 503


def test_speak_rejects_blank_text(client, pocket_settings):
    pocket_settings(url="http://127.0.0.1:8090")
    r = client.post("/api/v1/tts/speak", json={"text": "   ", "voice": "alba"})
    assert r.status_code == 400


def test_speak_rejects_unknown_voice(client, pocket_settings):
    pocket_settings(url="http://127.0.0.1:8090", voices=("alba",))
    r = client.post("/api/v1/tts/speak", json={"text": "Hello", "voice": "https://evil.example/voice.wav"})
    assert r.status_code == 400


def test_speak_proxies_to_pocket_tts(client, pocket_settings, fake_upstream):
    pocket_settings(url="http://127.0.0.1:8090/", voices=("alba", "marius"))
    r = client.post("/api/v1/tts/speak", json={"text": "Hello there", "voice": "marius"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("audio/wav")
    assert r.content == b"RIFFfakewav"
    assert fake_upstream.post_calls == [
        {"url": "http://127.0.0.1:8090/tts", "data": {"text": "Hello there", "voice_url": "marius"}}
    ]


def test_speak_omits_voice_for_default(client, pocket_settings, fake_upstream):
    pocket_settings(url="http://127.0.0.1:8090", voices=("alba",))
    r = client.post("/api/v1/tts/speak", json={"text": "Hello", "voice": ""})
    assert r.status_code == 200
    assert fake_upstream.post_calls[0]["data"] == {"text": "Hello"}


def test_speak_maps_upstream_failure(client, pocket_settings, fake_upstream):
    pocket_settings(url="http://127.0.0.1:8090", voices=("alba",))
    fake_upstream.response = _FakeResponse(status_code=500, text="boom")
    r = client.post("/api/v1/tts/speak", json={"text": "Hello", "voice": "alba"})
    assert r.status_code == 502


def test_speak_maps_connection_error(client, pocket_settings, fake_upstream):
    pocket_settings(url="http://127.0.0.1:8090", voices=("alba",))
    fake_upstream.error = tts_api.httpx.ConnectError("refused")
    r = client.post("/api/v1/tts/speak", json={"text": "Hello", "voice": "alba"})
    assert r.status_code == 502


def test_run_sh_uses_cpu_pocket_tts_install_and_uvx_index():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    script = (root / "run.sh").read_text()
    cpu_index = "https://download.pytorch.org/whl/cpu"
    assert f'TTS_CPU_INDEX="{cpu_index}"' in script
    assert f"pip install pocket-tts 'tokenizers<1' --extra-index-url $TTS_CPU_INDEX" in script
    assert f'uvx --with "tokenizers<1" --index "$TTS_CPU_INDEX" pocket-tts' in script
    assert f'uv tool run --with "tokenizers<1" --index "$TTS_CPU_INDEX" pocket-tts' in script
    # Never run plain uvx/pip without pinning the CPU PyTorch index.
    assert "start_tts uvx pocket-tts" not in script
    assert "start_tts uv tool run pocket-tts" not in script
    # tokenizers 1.x removed get_vocab_size used by pocket-tts 4.x.
    assert "ensure_pocket_tts_tokenizers" in script
    assert "hasattr(tokenizers.Tokenizer, 'get_vocab_size')" in script
    assert "tokenizers<1" in script
    docs = (root / "VOICE.md").read_text()
    assert f'pip install pocket-tts "tokenizers<1" --extra-index-url {cpu_index}' in docs
    assert f'uvx --with "tokenizers<1" --index {cpu_index} pocket-tts' in docs
    env = (root / ".env.example").read_text()
    assert f'pip install pocket-tts "tokenizers<1" --extra-index-url {cpu_index}' in env
