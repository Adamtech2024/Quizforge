"""Survey & Questions tests: building, publishing, responding, analysis."""

from __future__ import annotations

from app.api import surveys as surveys_api
from app.services import surveys as survey_service
from tests.helpers import auth_headers, signup


def survey_payload(**overrides):
    payload = {
        "title": "Course feedback",
        "description": "Two quick questions",
        "questions": [
            {"id": "q1", "type": "single", "prompt": "How did you find the course?", "options": ["Great", "Okay", "Poor"], "required": True},
            {"id": "q2", "type": "rating", "prompt": "Rate the pace", "scaleMin": 1, "scaleMax": 5, "required": True},
            {"id": "q3", "type": "long", "prompt": "Any other comments?", "required": False},
        ],
    }
    payload.update(overrides)
    return payload


# ─────────────────────────── unit ───────────────────────────


def test_normalize_questions_fixes_ids_and_types():
    rows = survey_service.normalize_questions(
        [
            {"prompt": "Pick one", "type": "single", "options": ["A", "A", "B"]},
            {"prompt": "Weird", "type": "nonsense"},
            {"prompt": "Yes?", "type": "yesno"},
            {"prompt": ""},
        ]
    )
    assert [q["id"] for q in rows] == ["q1", "q2", "q3"]
    assert rows[0]["options"] == ["A", "B"]
    assert rows[1]["type"] == "short"
    assert rows[2]["options"] == ["Yes", "No"]


def test_single_without_enough_options_downgrades():
    rows = survey_service.normalize_questions([{"prompt": "Choose", "type": "single", "options": ["only"]}])
    assert rows[0]["type"] == "short"


def test_clean_answers_flags_required_and_invalid():
    questions = survey_service.normalize_questions(survey_payload()["questions"])
    clean, errors = survey_service.clean_answers(questions, {"q2": 9, "q1": "Nope"})
    assert any("q1" in e for e in errors)
    assert any("q2" in e for e in errors)
    assert clean == {}


def test_aggregate_counts_and_averages():
    questions = survey_service.normalize_questions(survey_payload()["questions"])
    rows = [
        {"q1": "Great", "q2": 5, "q3": "Loved the pace."},
        {"q1": "Great", "q2": 3, "q3": "More practice please."},
        {"q1": "Okay", "q2": 4},
    ]
    stats = survey_service.aggregate(questions, rows)
    assert stats["count"] == 3
    single = next(q for q in stats["questions"] if q["id"] == "q1")
    assert single["counts"] == [
        {"option": "Great", "count": 2},
        {"option": "Okay", "count": 1},
        {"option": "Poor", "count": 0},
    ]
    rating = next(q for q in stats["questions"] if q["id"] == "q2")
    assert rating["average"] == 4.0
    long = next(q for q in stats["questions"] if q["id"] == "q3")
    assert long["answered"] == 2


# ─────────────────────────── endpoints ───────────────────────────


def test_generate_local_fallback(client):
    res = client.post("/api/v1/tools/surveys/generate", json={"brief": "student satisfaction with the library", "count": 4})
    assert res.status_code == 200
    body = res.json()
    assert body["provider"] == "local"
    assert len(body["questions"]) == 4
    assert body["title"]


def test_generate_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(*_args, **_kwargs):
        return (
            '{"title":"Library poll","description":"Quick check",'
            '"questions":[{"type":"single","prompt":"How often?","options":["Daily","Weekly"]}]}',
            "openrouter",
        )

    monkeypatch.setattr(surveys_api, "generate", fake_generate)
    res = client.post("/api/v1/tools/surveys/generate", json={"brief": "library usage"})
    assert res.status_code == 200
    assert res.json()["provider"] == "openrouter"
    assert res.json()["title"] == "Library poll"


def test_survey_crud_and_responses(client):
    assert client.get("/api/v1/surveys").status_code == 401
    assert client.post("/api/v1/surveys", json=survey_payload()).status_code == 401

    headers = auth_headers(signup(client, "surveyor", "correct-horse-battery"))
    created = client.post("/api/v1/surveys", json=survey_payload(), headers=headers)
    assert created.status_code == 200
    survey = created.json()
    assert survey["status"] == "draft"
    assert survey["slug"]

    draft_hidden = client.get(f"/api/v1/surveys/public/{survey['slug']}")
    assert draft_hidden.status_code == 404

    published = client.post(f"/api/v1/surveys/{survey['id']}/publish", headers=headers)
    assert published.status_code == 200
    assert published.json()["status"] == "open"

    public = client.get(f"/api/v1/surveys/public/{survey['slug']}")
    assert public.status_code == 200
    assert public.json()["questionCount"] == 3

    client.cookies.clear()
    bad = client.post(
        f"/api/v1/surveys/public/{survey['slug']}/respond",
        json={"answers": {"q1": "Great"}},
    )
    assert bad.status_code == 400  # q2 is required

    ok = client.post(
        f"/api/v1/surveys/public/{survey['slug']}/respond",
        json={"answers": {"q1": "Great", "q2": 5, "q3": "Nice work."}},
    )
    assert ok.status_code == 200
    assert ok.json()["answered"] == 3

    results = client.get(f"/api/v1/surveys/{survey['id']}/results", headers=headers)
    assert results.status_code == 200
    assert results.json()["count"] == 1

    closed = client.post(f"/api/v1/surveys/{survey['id']}/close", headers=headers)
    assert closed.json()["status"] == "closed"
    rejected = client.post(
        f"/api/v1/surveys/public/{survey['slug']}/respond",
        json={"answers": {"q1": "Great", "q2": 3}},
    )
    assert rejected.status_code == 400


def test_survey_update_and_ownership(client):
    alice = auth_headers(signup(client, "alicesv", "correct-horse-battery"))
    bob = auth_headers(signup(client, "bobsv", "correct-horse-battery"))
    survey = client.post("/api/v1/surveys", json=survey_payload(), headers=alice).json()

    updated = client.patch(
        f"/api/v1/surveys/{survey['id']}",
        json=survey_payload(title="Renamed", questions=[{"id": "q1", "type": "short", "prompt": "Hello?", "required": True}]),
        headers=alice,
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Renamed"
    assert updated.json()["questionCount"] == 1

    assert client.get(f"/api/v1/surveys/{survey['id']}", headers=bob).status_code == 404
    assert client.delete(f"/api/v1/surveys/{survey['id']}", headers=bob).status_code == 404
    assert client.delete(f"/api/v1/surveys/{survey['id']}", headers=alice).status_code == 200


def test_publish_requires_questions(client):
    headers = auth_headers(signup(client, "surveyor2", "correct-horse-battery"))
    survey = client.post(
        "/api/v1/surveys", json=survey_payload(title="Empty", questions=[]), headers=headers
    ).json()
    assert client.post(f"/api/v1/surveys/{survey['id']}/publish", headers=headers).status_code == 400


def test_summarize_open_answers_local(client):
    headers = auth_headers(signup(client, "surveyor3", "correct-horse-battery"))
    survey = client.post("/api/v1/surveys", json=survey_payload(), headers=headers).json()
    client.post(f"/api/v1/surveys/{survey['id']}/publish", headers=headers)
    client.cookies.clear()
    for comment in ["The pace was great", "Pace was great but fast", "More practice"]:
        client.post(
            f"/api/v1/surveys/public/{survey['slug']}/respond",
            json={"answers": {"q1": "Great", "q2": 5, "q3": comment}},
        )
    res = client.post(f"/api/v1/surveys/{survey['id']}/questions/q3/summarize", headers=headers)
    assert res.status_code == 200
    assert res.json()["provider"] == "local"
    assert res.json()["summary"]

    # A choice question cannot be summarised.
    assert (
        client.post(f"/api/v1/surveys/{survey['id']}/questions/q1/summarize", headers=headers).status_code
        == 400
    )
