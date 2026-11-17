"""Media & language tools: OTranslator, Podcast, Lecture."""

from __future__ import annotations

import pytest

from app.api import media as media_api
from app.services import media as media_service
from app.services.ai import AIUnavailable

LECTURE = (
    "Photosynthesis happens in two stages. The light reactions split water molecules and "
    "release oxygen while producing ATP and NADPH. The Calvin cycle then uses that energy to "
    "fix carbon dioxide into glucose. Chlorophyll in the chloroplast absorbs light energy. "
    "The rate of photosynthesis depends on light intensity, carbon dioxide, and temperature."
)


async def _no_ai(*args, **kwargs):
    raise AIUnavailable("no provider configured")


# ─────────────────────────── unit: parsing ───────────────────────────


def test_chunk_text_respects_limit():
    text = ("Sentence one is here. " * 40).strip()
    chunks = media_service._chunk_text(text, limit=120)
    assert chunks
    assert all(len(chunk) <= 120 for chunk in chunks)


def test_parse_translation_accepts_fenced_json():
    raw = '```json\n{"translation":"Hola mundo","notes":["kept register"],"terms":[{"source":"world","target":"mundo"}]}\n```'
    parsed = media_service.parse_translation(raw, "Hello world", "en", "es")
    assert parsed is not None
    assert parsed["translation"] == "Hola mundo"
    assert parsed["terms"][0]["target"] == "mundo"


def test_parse_translation_plain_text_fallback():
    parsed = media_service.parse_translation("Bonjour le monde", "Hello world", "en", "fr")
    assert parsed is not None
    assert parsed["translation"] == "Bonjour le monde"


def test_parse_podcast_rejects_too_few_lines():
    raw = '{"title":"x","lines":[{"speaker":"Alex","text":"hi"}]}'
    assert media_service.parse_podcast(raw, "topic", ["Alex", "Sam"]) is None


def test_parse_podcast_maps_unknown_speaker_to_first_host():
    raw = (
        '{"title":"Cells","lines":['
        '{"speaker":"Alex","text":"A"},{"speaker":"Ghost","text":"B"},{"speaker":"Sam","text":"C"}]}'
    )
    parsed = media_service.parse_podcast(raw, "Cells", ["Alex", "Sam"])
    assert parsed is not None
    assert parsed["lines"][1]["speaker"] == "Alex"


def test_parse_lecture_requires_content():
    assert media_service.parse_lecture('{"notes":""}', "", LECTURE) is None
    parsed = media_service.parse_lecture(
        '{"title":"Photosynthesis","summary":"Two stages.","notes":"## Stage 1\\n- light reactions","highlights":["Split water."],"terms":[{"term":"ATP","definition":"energy currency"}],"questions":["What splits water?"]}',
        "",
        LECTURE,
    )
    assert parsed is not None
    assert parsed["title"] == "Photosynthesis"
    assert parsed["terms"][0]["term"] == "ATP"


def test_normalize_hosts_defaults_and_dedupes():
    assert media_service.normalize_hosts([]) == ["Alex", "Sam"]
    assert media_service.normalize_hosts(["Ada", "Ada"]) == ["Ada", "Alex"]


def test_local_podcast_alternates_hosts():
    data = media_service.local_podcast("Cells", LECTURE, ["Ada", "Bo"], minutes=3)
    speakers = {line["speaker"] for line in data["lines"]}
    assert speakers == {"Ada", "Bo"}
    assert data["provider"] == "local"
    assert data["seconds"] > 0
    assert media_service.podcast_script(data).startswith("# Cells")


def test_local_lecture_builds_notes_and_questions():
    data = media_service.local_lecture("", LECTURE, "", "notes")
    assert data["provider"] == "local"
    assert data["highlights"]
    assert data["questions"]
    assert data["terms"]
    assert "##" in data["notes"]
    assert media_service.lecture_markdown(data).startswith("#")


# ─────────────────────────── OTranslator endpoint ───────────────────────────


def test_translate_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        assert "Spanish" in prompt
        return ('{"translation":"Hola mundo","notes":[],"terms":[]}', "openrouter")

    monkeypatch.setattr(media_api, "generate", fake_generate)
    response = client.post("/api/v1/tools/translate", json={"text": "Hello world", "target": "es"})
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "openrouter"
    assert body["translation"] == "Hola mundo"
    assert body["sourceText"] == "Hello world"


def test_translate_falls_back_to_keyless(client, monkeypatch):
    monkeypatch.setattr(media_api, "generate", _no_ai)

    async def fake_mymemory(text, source, target):
        assert target == "fr"
        return "Bonjour le monde"

    monkeypatch.setattr(media_service, "mymemory_translate", fake_mymemory)
    response = client.post("/api/v1/tools/translate", json={"text": "Hello world", "target": "fr"})
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "local"
    assert body["translation"] == "Bonjour le monde"
    assert "keyless" in body["note"].lower()


def test_translate_handles_keyless_failure(client, monkeypatch):
    monkeypatch.setattr(media_api, "generate", _no_ai)

    async def boom(text, source, target):
        raise media_service.TranslateUnavailable("offline")

    monkeypatch.setattr(media_service, "mymemory_translate", boom)
    response = client.post("/api/v1/tools/translate", json={"text": "Hello world", "target": "de"})
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "local"
    assert body["translated"] is False
    assert body["translation"] == "Hello world"


def test_translate_same_language_short_circuits(client):
    response = client.post(
        "/api/v1/tools/translate",
        json={"text": "Hello world", "source": "en", "target": "en"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["translation"] == "Hello world"
    assert "same language" in body["note"].lower()


def test_translate_rejects_blank(client):
    assert client.post("/api/v1/tools/translate", json={"text": "   "}).status_code == 400
    assert client.post("/api/v1/tools/translate", json={"text": ""}).status_code == 422


# ─────────────────────────── Podcast endpoint ───────────────────────────


def test_podcast_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        assert "Alex" in prompt and "Sam" in prompt
        return (
            '{"title":"Cells 101","summary":"A chat.","lines":['
            '{"speaker":"Alex","text":"Welcome."},{"speaker":"Sam","text":"Let us begin."},'
            '{"speaker":"Alex","text":"Here is the point."}],"key_points":["cells"]}',
            "openrouter",
        )

    monkeypatch.setattr(media_api, "generate", fake_generate)
    response = client.post("/api/v1/tools/podcast", json={"topic": "Cells", "text": LECTURE})
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "openrouter"
    assert body["title"] == "Cells 101"
    assert len(body["lines"]) == 3
    assert body["minutes"] == 5


def test_podcast_local_fallback(client, monkeypatch):
    monkeypatch.setattr(media_api, "generate", _no_ai)
    response = client.post("/api/v1/tools/podcast", json={"topic": "Cells", "text": LECTURE, "hosts": ["Ada", "Bo"]})
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "local"
    assert body["hosts"] == ["Ada", "Bo"]
    assert "note" in body


def test_podcast_rejects_empty(client):
    assert client.post("/api/v1/tools/podcast", json={"topic": "", "text": ""}).status_code == 400


# ─────────────────────────── Lecture endpoint ───────────────────────────


def test_lecture_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        assert "Photosynthesis" in prompt
        return (
            '{"title":"Photosynthesis","summary":"Two stages.","notes":"## Light\\n- splits water",'
            '"highlights":["Splits water."],"terms":[{"term":"Calvin cycle","definition":"fixes carbon"}],'
            '"questions":["What splits water?"]}',
            "gemini",
        )

    monkeypatch.setattr(media_api, "generate", fake_generate)
    response = client.post("/api/v1/tools/lecture", json={"transcript": LECTURE, "title": "Photosynthesis"})
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "gemini"
    assert body["title"] == "Photosynthesis"
    assert body["terms"][0]["term"] == "Calvin cycle"
    assert body["style"] == "notes"


def test_lecture_local_fallback(client, monkeypatch):
    monkeypatch.setattr(media_api, "generate", _no_ai)
    response = client.post("/api/v1/tools/lecture", json={"transcript": LECTURE})
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "local"
    assert body["highlights"]
    assert body["questions"]


def test_lecture_rejects_short_transcript(client):
    assert client.post("/api/v1/tools/lecture", json={"transcript": "too short"}).status_code == 400


@pytest.mark.parametrize("code,expected", [("auto", "auto"), ("es", "es"), ("zz", "en"), ("", "en")])
def test_resolve_language(code, expected):
    assert media_service.resolve_language(code, "en", allow_auto=(expected == "auto")) == expected
