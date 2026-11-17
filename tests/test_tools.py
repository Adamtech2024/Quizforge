"""Study tool endpoints: summaries, mind maps, and generic AI text."""

from __future__ import annotations

from app.api import ai as ai_api
from app.services import tools as tool_service

SAMPLE = (
    "Photosynthesis converts light energy into chemical energy. "
    "Chlorophyll in the chloroplast absorbs red and blue light. "
    "The light reactions split water and release oxygen. "
    "The Calvin cycle fixes carbon dioxide into glucose. "
    "Photosynthesis is the base of most food chains on Earth."
)


def test_ai_text_reports_unavailable(client):
    response = client.post("/api/v1/ai/text", json={"prompt": "Explain osmosis."})
    assert response.status_code == 503
    assert "AI provider" in response.json()["detail"]


def test_ai_text_returns_provider_output(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        assert "osmosis" in prompt
        assert system == "Be precise."
        return "Water moves across a membrane.", "openrouter"

    monkeypatch.setattr(ai_api, "generate", fake_generate)
    response = client.post(
        "/api/v1/ai/text",
        json={"prompt": "Explain osmosis.", "system": "Be precise."},
    )
    assert response.status_code == 200
    assert response.json() == {"text": "Water moves across a membrane.", "provider": "openrouter"}


def test_summarize_local_fallback_keeps_real_quotes(client):
    response = client.post(
        "/api/v1/tools/summarize",
        json={"text": SAMPLE, "length": "brief"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert data["summary"]
    assert data["key_points"]
    assert data["quotes"]
    for quote in data["quotes"]:
        assert quote["text"] in SAMPLE
    assert "extractive" in data["note"]


def test_summarize_rejects_short_input(client):
    response = client.post("/api/v1/tools/summarize", json={"text": "Too short."})
    assert response.status_code == 400


def test_summarize_rejects_private_url(client):
    response = client.post("/api/v1/tools/summarize", json={"url": "http://127.0.0.1/secret"})
    assert response.status_code == 400


def test_summarize_uses_ai_and_drops_fabricated_quotes(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        return (
            '{"title":"Photosynthesis","summary":"Plants turn light into sugar.",'
            '"key_points":["Chlorophyll absorbs light"],'
            '"terms":[{"term":"chlorophyll","definition":"The green pigment"}],'
            '"quotes":[{"text":"Chlorophyll in the chloroplast absorbs red and blue light."},'
            '{"text":"This sentence was never in the source."}]}',
            "gemini",
        )

    monkeypatch.setattr(ai_api, "generate", fake_generate)
    response = client.post("/api/v1/tools/summarize", json={"text": SAMPLE})
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "gemini"
    assert len(data["quotes"]) == 1
    assert data["quotes"][0]["text"] in SAMPLE


def test_mindmap_local_outline(client):
    notes = "# Cell biology\n- Nucleus\n  - DNA storage\n- Mitochondria\n  - ATP production\n"
    response = client.post("/api/v1/tools/mindmap", json={"topic": "The cell", "text": notes})
    assert response.status_code == 200
    data = response.json()
    assert data["title"] == "The cell"
    assert data["provider"] == "local"
    titles = [child["title"] for child in data["children"]]
    assert "Cell biology" in titles
    branch = next(child for child in data["children"] if child["title"] == "Cell biology")
    assert [child["title"] for child in branch["children"]] == ["Nucleus", "Mitochondria"]
    assert branch["children"][0]["children"][0]["title"] == "DNA storage"


def test_mindmap_requires_input(client):
    assert client.post("/api/v1/tools/mindmap", json={}).status_code == 400


def test_mindmap_uses_ai_tree(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        return '{"title":"Osmosis","children":[{"title":"Definition","children":[]}]}', "openrouter"

    monkeypatch.setattr(ai_api, "generate", fake_generate)
    response = client.post("/api/v1/tools/mindmap", json={"topic": "Osmosis"})
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "openrouter"
    assert data["children"][0]["title"] == "Definition"


def test_parse_summary_rejects_unsupported_quote():
    parsed = tool_service.parse_summary(
        '{"summary":"A summary.","quotes":[{"text":"Not in the source at all."}]}',
        SAMPLE,
        "Test",
    )
    assert parsed is not None
    assert all(quote["text"] in SAMPLE for quote in parsed["quotes"])


def test_local_mindmap_sentences_when_unstructured():
    tree = tool_service.local_mindmap("Photosynthesis", SAMPLE)
    assert tree["title"] == "Photosynthesis"
    assert tree["children"][0]["title"] == "Key ideas"
    assert len(tree["children"][0]["children"]) >= 3
