"""Tone rewriter and essay feedback endpoints and local helpers."""

from __future__ import annotations

from app.api import ai as ai_api
from app.services import tools as tool_service

PARAGRAPH = (
    "I don't think kids really get a lot of stuff from this big idea. "
    "It's very good but I think it shows that we should find out more. "
    "However, the study is quite quick and it doesn't really end well."
)

ESSAY = (
    "Social media has changed how young people talk to each other. "
    "However, its effect on concentration is debated. "
    "According to a 2019 survey, students check their phones over 100 times a day. "
    "For example, one study found that notifications break attention for several minutes. "
    "Therefore, schools should teach focus skills rather than ban phones outright.\n\n"
    "In contrast, some argue that phones are a vital learning tool. "
    "They allow quick research and shared revision resources. "
    "As a result, the best policy may be structured use during lessons.\n\n"
    "In conclusion, the evidence suggests a balanced approach works best."
)


def test_local_rewrite_academic_expands_contractions():
    result = tool_service.local_rewrite("I don't think this is very good.", "academic", 4)
    assert result["provider"] == "local"
    assert "do not" in result["rewritten"]
    assert result["changes"]
    assert result["tone"] == "academic"


def test_local_rewrite_always_returns_changes():
    result = tool_service.local_rewrite("Plain text that matches no rule.", "neutral", 3)
    assert result["rewritten"]
    assert result["changes"]


def test_parse_rewrite_grounds_changes_in_source():
    raw = '{"rewritten": "Kids obtain a great deal.", "changes": [{"from": "kids get a lot", "to": "kids obtain a great deal", "reason": "formal"}]}'
    parsed = tool_service.parse_rewrite(raw, "kids get a lot", "academic", 3)
    assert parsed is not None
    assert parsed["changes"][0]["from"] == "kids get a lot"
    fabricated = '{"rewritten": "x", "changes": [{"from": "not in the source", "to": "x", "reason": "x"}]}'
    assert tool_service.parse_rewrite(fabricated, "kids get a lot", "academic", 3)["changes"] == []
    assert tool_service.parse_rewrite("nope", "text here", "academic", 3) is None


def test_local_essay_feedback_scores_and_advises():
    result = tool_service.local_essay_feedback(ESSAY, "Discuss social media.", "standard")
    assert result["provider"] == "local"
    assert 0 <= result["overall"] <= 100
    assert len(result["criteria"]) == 4
    assert result["strengths"]
    assert result["improvements"]
    assert len(result["plan"]) == 3
    assert result["word_count"] > 40


def test_local_essay_flags_short_answer():
    result = tool_service.local_essay_feedback("Too short to mark properly.", "", "standard")
    assert any("short" in item.lower() for item in result["improvements"])


def test_parse_essay_normalizes_and_falls_back():
    raw = '{"band": "Band 5", "overall": 88, "criteria": [{"name": "Task", "score": 9, "comment": "Strong"}], "strengths": ["Clear"], "improvements": ["Add data"], "plan": ["Do this"]}'
    parsed = tool_service.parse_essay(raw, ESSAY, "Q", "standard")
    assert parsed is not None
    assert parsed["band"] == "Band 5"
    assert parsed["overall"] == 88
    assert parsed["criteria"][0]["score"] == 9
    assert tool_service.parse_essay("junk", ESSAY, "Q", "standard") is None


def test_rewrite_endpoint_local_fallback(client):
    response = client.post("/api/v1/tools/rewrite", json={"text": PARAGRAPH, "tone": "academic", "strength": 4})
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert data["rewritten"]
    assert "note" in data


def test_rewrite_endpoint_rejects_short_input(client):
    assert client.post("/api/v1/tools/rewrite", json={"text": "hi"}).status_code == 400


def test_rewrite_endpoint_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        assert "academic" in prompt.lower()
        return ('{"rewritten": "A formal version.", "changes": []}', "openrouter")

    monkeypatch.setattr(ai_api, "generate", fake_generate)
    response = client.post("/api/v1/tools/rewrite", json={"text": PARAGRAPH, "tone": "academic"})
    assert response.status_code == 200
    assert response.json()["provider"] == "openrouter"
    assert response.json()["rewritten"] == "A formal version."


def test_essay_endpoint_local_fallback(client):
    response = client.post("/api/v1/tools/essay", json={"text": ESSAY, "question": "Discuss."})
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert data["criteria"]
    assert "note" in data


def test_essay_endpoint_rejects_short_input(client):
    assert client.post("/api/v1/tools/essay", json={"text": "Too short."}).status_code == 400


def test_essay_endpoint_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        return ('{"band": "Band 5", "overall": 90, "criteria": [{"name": "Task", "score": 9, "comment": "Great"}], "strengths": ["x"], "improvements": ["y"], "plan": ["z"]}', "openrouter")

    monkeypatch.setattr(ai_api, "generate", fake_generate)
    response = client.post("/api/v1/tools/essay", json={"text": ESSAY})
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "openrouter"
    assert body["band"] == "Band 5"
    assert body["overall"] == 90
