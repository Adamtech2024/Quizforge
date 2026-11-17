"""AuTron Academy Architect tests: outline + lesson generation, local fallbacks."""

from __future__ import annotations

from app.api import courses as courses_api
from app.services import academy as academy_service


# ─────────────────────────── unit: normalising ───────────────────────────


def test_normalize_course_sanitises_and_drops_junk():
    parsed = academy_service.normalize_course(
        {
            "title": "  Intro to   Chess  ",
            "level": "wizard",
            "modules": [
                {
                    "title": "Openings",
                    "lessons": [
                        {"title": "The Italian Game", "objectives": ["Explain it", "Explain it", ""], "minutes": "9999"},
                        {"title": ""},
                    ],
                },
                {"no_title": True},
            ],
        }
    )
    assert parsed is not None
    assert parsed["title"] == "Intro to Chess"
    assert parsed["level"] == "beginner"
    assert len(parsed["modules"]) == 1
    lesson = parsed["modules"][0]["lessons"][0]
    assert lesson["id"] == "m1l1"
    assert lesson["objectives"] == ["Explain it"]
    assert lesson["minutes"] == 600


def test_normalize_course_rejects_empty():
    assert academy_service.normalize_course({"title": "X"}) is None
    assert academy_service.normalize_course({"modules": [{"title": "M", "lessons": []}]}) is None


def test_clean_quiz_keeps_valid_shapes():
    rows = academy_service._clean_quiz(
        [
            {"q": "2+2?", "options": ["3", "4"], "correct": 1, "type": "mcq"},
            {"q": "Sky is blue?", "type": "tf", "correct": 0},
            {"q": "Name a colour", "type": "fill", "correct": "blue"},
            {"q": "Pick", "options": ["A", "B", "C"], "type": "multiselect", "correct": [0, 2]},
            {"q": "Broken mcq", "options": ["only"], "correct": 0},
            {"q": ""},
        ]
    )
    assert [q["type"] for q in rows] == ["mcq", "tf", "fill", "multiselect"]
    assert rows[1]["options"] == ["True", "False"]
    assert rows[3]["correct"] == "0,2"


def test_normalize_lesson_result_needs_content():
    assert academy_service.normalize_lesson_result({"content": "  "}) is None
    ok = academy_service.normalize_lesson_result(
        {"content": "Body", "keyTerms": [{"term": "X", "definition": "why"}], "practice": ["do this"]}
    )
    assert ok is not None
    assert ok["keyTerms"] == [{"term": "X", "definition": "why"}]
    assert ok["practice"] == ["do this"]


def test_local_course_shape_and_stats():
    course = academy_service.local_course("Learning to play jazz guitar", "intermediate", 3, 2)
    assert course["provider"] == "local"
    assert len(course["modules"]) == 3
    assert all(len(m["lessons"]) == 2 for m in course["modules"])
    stats = academy_service.course_stats(course["modules"])
    assert stats["modules"] == 3
    assert stats["lessons"] == 6
    assert stats["minutes"] > 0
    assert academy_service.progress_percent(course["modules"], ["m1l1"]) == 17


def test_local_lesson_builds_content_terms_and_quiz():
    lesson = academy_service.local_lesson("Chord shapes", "Jazz guitar", "beginner", ["Play a major chord"])
    assert lesson["provider"] == "local"
    assert "##" in lesson["content"]
    assert lesson["keyTerms"]
    assert lesson["quiz"]
    assert lesson["practice"]


def test_load_object_extracts_json_from_fences():
    assert academy_service._load_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert academy_service._load_object("no json here") is None


# ─────────────────────────── endpoints ───────────────────────────


def test_academy_generate_local_fallback(client):
    res = client.post(
        "/api/v1/tools/academy/generate",
        json={"brief": "teach beginners to bake sourdough bread", "modules": 3, "lessonsPerModule": 2},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["provider"] == "local"
    assert len(body["modules"]) == 3
    assert body["title"]
    assert body["stats"]["lessons"] == 6


def test_academy_generate_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(*_args, **_kwargs):
        return (
            '{"title":"Sourdough Basics","description":"Bake your first loaf",'
            '"modules":[{"title":"Starters","lessons":[{"title":"Feed a starter","minutes":15}]}]}',
            "openrouter",
        )

    monkeypatch.setattr(courses_api, "generate", fake_generate)
    res = client.post("/api/v1/tools/academy/generate", json={"brief": "sourdough"})
    assert res.status_code == 200
    assert res.json()["provider"] == "openrouter"
    assert res.json()["title"] == "Sourdough Basics"


def test_academy_generate_rejects_short_brief(client):
    assert client.post("/api/v1/tools/academy/generate", json={"brief": "xy"}).status_code == 400


def test_academy_lesson_local_fallback(client):
    res = client.post(
        "/api/v1/tools/academy/lesson",
        json={"title": "Reading a chart", "courseTitle": "Music", "objectives": ["Identify notes"]},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["provider"] == "local"
    assert body["title"] == "Reading a chart"
    assert body["quiz"]


def test_academy_lesson_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(*_args, **_kwargs):
        return ('{"content":"## Intro\\nBody","keyTerms":[],"quiz":[],"practice":[]}', "gemini")

    monkeypatch.setattr(courses_api, "generate", fake_generate)
    res = client.post("/api/v1/tools/academy/lesson", json={"title": "Vectors"})
    assert res.status_code == 200
    assert res.json()["provider"] == "gemini"


def test_academy_lesson_rejects_empty_title(client):
    assert client.post("/api/v1/tools/academy/lesson", json={"title": " "}).status_code == 400
    assert client.post("/api/v1/tools/academy/lesson", json={"title": ""}).status_code == 422
