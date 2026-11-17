"""Presentation and roadmap tool endpoints and local planners."""

from __future__ import annotations

from datetime import date

from app.api import ai as ai_api
from app.services import tools as tool_service

NOTES = """# Cell biology

- Nucleus stores DNA and controls the cell
- Mitochondria release energy as ATP
- Ribosomes build proteins
- Chloroplasts carry out photosynthesis

# Transport

- Diffusion moves particles down a gradient
- Osmosis is diffusion of water
- Active transport needs ATP
"""


def test_local_presentation_builds_slides():
    deck = tool_service.local_presentation("Cells", NOTES, 6)
    assert deck["provider"] == "local"
    assert deck["title"] == "Cells"
    assert deck["slides"]
    assert deck["slide_count"] == len(deck["slides"])
    assert any("Nucleus" in " ".join(slide["bullets"]) for slide in deck["slides"])


def test_local_presentation_without_notes_is_usable():
    deck = tool_service.local_presentation("Empty", "", 5)
    assert deck["slides"]
    assert deck["slides"][0]["bullets"]


def test_parse_presentation_normalizes_and_rejects_garbage():
    good = '{"title":"D","subtitle":"s","slides":[{"title":"One","bullets":["a","b"],"notes":"n"}]}'
    parsed = tool_service.parse_presentation(good, "T", NOTES, 8)
    assert parsed is not None
    assert parsed["slides"][0]["title"] == "One"
    assert parsed["slides"][0]["bullets"] == ["a", "b"]
    assert tool_service.parse_presentation("not json", "T", NOTES, 8) is None
    assert tool_service.parse_presentation('{"slides":[]}', "T", NOTES, 8) is None


def test_local_roadmap_covers_days_and_review():
    plan = tool_service.local_roadmap("Cells", NOTES, "", 10, 1.5, "standard")
    assert plan["provider"] == "local"
    assert len(plan["days"]) == 10
    assert plan["day_count"] == 10
    assert plan["days"][0]["date"] == date.today().isoformat()
    assert all(day["minutes"] == 90 for day in plan["days"])
    assert any("mock test" in " ".join(day["focus"]).lower() or "mock test" in " ".join(day["tasks"]).lower() for day in plan["days"])
    assert all(day["tasks"] for day in plan["days"])


def test_local_roadmap_respects_future_deadline():
    plan = tool_service.local_roadmap("Cells", NOTES, date.today().isoformat(), 30, 2, "gentle")
    assert len(plan["days"]) == 1
    assert plan["days"][0]["date"] == date.today().isoformat()


def test_parse_roadmap_normalizes_and_rejects_garbage():
    good = '{"title":"R","days":[{"date":"2026-01-01","label":"Thu","focus":["A"],"tasks":["do"],"minutes":60}]}'
    parsed = tool_service.parse_roadmap(good, "T", NOTES, "", 5, 1, "standard")
    assert parsed is not None
    assert parsed["days"][0]["minutes"] == 60
    assert parsed["days"][0]["focus"] == ["A"]
    assert tool_service.parse_roadmap("nope", "T", NOTES, "", 5, 1, "standard") is None


def test_presentation_endpoint_local_fallback(client):
    response = client.post(
        "/api/v1/tools/presentation",
        json={"topic": "Cells", "text": NOTES, "slides": 5},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert data["slides"]
    assert "note" in data


def test_presentation_endpoint_rejects_empty(client):
    assert client.post("/api/v1/tools/presentation", json={"topic": "", "text": ""}).status_code == 400


def test_presentation_endpoint_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(prompt, images, requested="", system="", temperature=0.5, max_tokens=4096):
        assert "Cells" in prompt
        return (
            '{"title":"AI deck","slides":[{"title":"Intro","bullets":["one"],"notes":"n"}]}',
            "openrouter",
        )

    monkeypatch.setattr(ai_api, "generate", fake_generate)
    response = client.post(
        "/api/v1/tools/presentation",
        json={"topic": "Cells", "text": NOTES},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "openrouter"
    assert body["title"] == "AI deck"
    assert body["slides"][0]["title"] == "Intro"


def test_roadmap_endpoint_local_fallback(client):
    response = client.post(
        "/api/v1/tools/roadmap",
        json={"topic": "Cells", "text": NOTES, "days": 7, "hours_per_day": 2},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert len(data["days"]) == 7
    assert "note" in data


def test_roadmap_endpoint_rejects_empty(client):
    assert client.post("/api/v1/tools/roadmap", json={"topic": "", "text": ""}).status_code == 400
