"""Tests for Feynman Lab, AuTron Horizon worksheets, Study Hub, and Exam Gallery."""

from __future__ import annotations

from pathlib import Path

from app.api import ai as ai_api
from app.services import tools as tool_service

ROOT = Path(__file__).resolve().parent.parent

EXPLANATION = (
    "Photosynthesis is how plants make their own food. Imagine a tiny kitchen inside each leaf. "
    "Sunlight gives it power, and because the plant drinks water and breathes in carbon dioxide, "
    "it cooks sugar for energy and lets out oxygen for us to breathe."
)


def test_local_feynman_scores_and_returns_feedback():
    result = tool_service.local_feynman("Photosynthesis", EXPLANATION, "", "12-year-old")
    assert 0 <= result["overall"] <= 100
    assert result["verdict"]
    assert len(result["scores"]) == 3
    assert result["analogies"]
    assert result["simplified"]
    assert result["next_steps"]


def test_local_feynman_flags_jargon_and_missing_source_terms():
    jargon_text = (
        "Homeostasis relies on thermodynamic equilibrium and phosphorylation "
        "inside the mitochondria to regulate systemic entropy."
    )
    source = "Photosynthesis chlorophyll stomata glucose oxygen carbon dioxide."
    result = tool_service.local_feynman("Cell energy", jargon_text, source, "12-year-old")
    assert result["jargon"]
    assert any("source notes" in g.lower() for g in result["gaps"])


def test_parse_feynman_normalizes_and_rejects_invalid():
    raw = (
        '{"overall": 91, "verdict": "Crystal clear", '
        '"scores": [{"name": "Clarity", "score": 95, "comment": "Very clear"}], '
        '"jargon": [], "gaps": ["Add one edge case"], '
        '"analogies": ["Like a solar kitchen"], "simplified": "Plants use light to make food.", '
        '"next_steps": ["Try explaining the dark phase"]}'
    )
    parsed = tool_service.parse_feynman(raw, "Photosynthesis", EXPLANATION, "", "12-year-old")
    assert parsed is not None
    assert parsed["overall"] == 91
    assert parsed["verdict"] == "Crystal clear"
    assert parsed["scores"][0]["score"] == 95
    assert tool_service.parse_feynman("not json", "Photosynthesis", EXPLANATION) is None


def test_feynman_endpoint_local_fallback(client, monkeypatch):
    async def boom(*args, **kwargs):
        raise ai_api.AIUnavailable("no provider")

    monkeypatch.setattr(ai_api, "generate", boom)
    response = client.post(
        "/api/v1/tools/feynman",
        json={"topic": "Photosynthesis", "explanation": EXPLANATION, "audience": "12-year-old"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["topic"] == "Photosynthesis"
    assert 0 <= data["overall"] <= 100
    assert "note" in data


def test_feynman_endpoint_rejects_short_explanation(client):
    response = client.post(
        "/api/v1/tools/feynman",
        json={"topic": "Gravity", "explanation": "Things fall down."},
    )
    assert response.status_code == 400


def test_local_worksheet_generates_requested_stage_and_count():
    result = tool_service.local_worksheet("Quadratic equations", "Mathematics", "GCSE", stage=3, count=4)
    assert result["stage"] == 3
    assert result["stage_name"] == "Mixed practice"
    assert len(result["items"]) == 4
    assert all(item["prompt"] and item["hint"] and item["answer"] for item in result["items"])


def test_parse_worksheet_normalizes_and_rejects_invalid():
    raw = (
        '{"title": "Stage 2 Practice", "items": ['
        '{"num": 1, "prompt": "Solve x+2=5", "hint": "Subtract 2", "answer": "x=3", "marks": 2}'
        "]}"
    )
    parsed = tool_service.parse_worksheet(raw, "Linear equations", "Mathematics", "Grade 7-8", stage=2, count=3)
    assert parsed is not None
    assert parsed["title"] == "Stage 2 Practice"
    assert len(parsed["items"]) == 1
    assert parsed["items"][0]["marks"] == 2
    assert tool_service.parse_worksheet("invalid", "Topic") is None


def test_worksheet_endpoint_local_fallback(client, monkeypatch):
    async def boom(*args, **kwargs):
        raise ai_api.AIUnavailable("no provider")

    monkeypatch.setattr(ai_api, "generate", boom)
    response = client.post(
        "/api/v1/tools/worksheet",
        json={"topic": "Mitosis", "subject": "Biology", "grade": "GCSE", "stage": 2, "count": 5},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["stage"] == 2
    assert len(data["items"]) == 5
    assert "note" in data


def test_new_tools_registered_and_views_exist():
    tools_js = (ROOT / "website" / "static" / "js" / "core" / "tools.js").read_text(encoding="utf-8")
    index_html = (ROOT / "website" / "templates" / "index.html").read_text(encoding="utf-8")
    for slug in ("study-hub", "horizon", "exam-gallery", "feynman", "youtube-summarizer"):
        assert f'slug: "{slug}"' in tools_js
    for view_id in ("view-study-hub", "view-horizon", "view-exam-gallery", "view-feynman"):
        assert f'id="{view_id}"' in index_html
    assert 'id="tutor-voice-rate"' in index_html
