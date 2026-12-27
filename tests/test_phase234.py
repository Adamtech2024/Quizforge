"""Tests for Phase 2 scheduled tests and Phase 4 learning tools."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import models
from app.api import gclass as gclass_api
from app.api import scheduled_tests as scheduled_api
from app.db import SessionLocal
from app.accounts.oauth import CLASSROOM_SCOPES
from app.services import gclass
from app.services import learning_tools as lt
from app.services.ai import AIUnavailable
from app.services.rate_limit import _RATE_LIMIT_MEMORY
from tests.helpers import auth_headers, signup

PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    _RATE_LIMIT_MEMORY.clear()
    yield
    _RATE_LIMIT_MEMORY.clear()


def _user(client, username="alice"):
    res = signup(client, username, PASSWORD)
    assert res.status_code == 200, res.text
    with SessionLocal() as db:
        user_id = db.scalar(select(models.User.id).where(models.User.username == username))
    return auth_headers(res), user_id


def _connect(user_id, **overrides):
    values = {
        "user_id": user_id,
        "google_user_id": "g-student-1",
        "email": "student@example.com",
        "name": "Student",
        "access_token": "at",
        "refresh_token": "rt",
        "token_expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        "scope": CLASSROOM_SCOPES,
        "status": "connected",
    }
    values.update(overrides)
    with SessionLocal() as db:
        row = models.GClassConnection(**values)
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def _fake_course():
    return gclass.normalize_course(
        {"id": "gc1", "name": "Biology 101", "section": "Period 2", "alternateLink": "https://classroom.google.com/c/gc1"}
    )


def _patch_classroom(monkeypatch, coursework=None, materials=None):
    async def fake_token(db, conn):
        return "at"

    async def fake_course(token, course_id):
        return _fake_course()

    async def fake_coursework(token, course_id):
        return coursework if coursework is not None else []

    async def fake_materials(token, course_id):
        return materials if materials is not None else []

    monkeypatch.setattr(gclass_api, "classroom_provider", lambda: object())
    monkeypatch.setattr(scheduled_api, "_access_token", fake_token)
    monkeypatch.setattr(gclass, "get_course", fake_course)
    monkeypatch.setattr(gclass, "list_coursework_full", fake_coursework)
    monkeypatch.setattr(gclass, "list_coursework_materials", fake_materials)


def _cw(cid="cw1", title="Cell biology notes", description=""):
    return {
        "id": cid,
        "title": title,
        "description": description,
        "state": "PUBLISHED",
        "alternateLink": "https://classroom.google.com/c/gc1/a/" + cid,
        "creationTime": datetime.now(timezone.utc).isoformat(),
        "updateTime": datetime.now(timezone.utc).isoformat(),
        "dueDate": None,
        "dueTime": None,
        "attachments": [],
        "topicId": "",
    }


def test_scheduled_crud_insufficient_and_ownership(client, monkeypatch):
    headers, user_id = _user(client, "student1")
    _connect(user_id)
    _patch_classroom(monkeypatch, coursework=[_cw(description="Short note")])

    created = client.post(
        "/api/v1/scheduled-tests",
        json={"courseId": "gc1", "weeks": 4, "frequencyWeeks": 2},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    schedule = created.json()["schedule"]
    assert schedule["courseName"] == "Biology 101"
    assert schedule["weeks"] == 4 and schedule["frequencyWeeks"] == 2
    sid = schedule["id"]

    listed = client.get("/api/v1/scheduled-tests", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()["schedules"]) == 1

    built = client.post(f"/api/v1/scheduled-tests/{sid}/build", headers=headers)
    assert built.status_code == 200, built.text
    data = built.json()
    assert data["insufficient"] is True
    assert "Not enough content" in data["message"]
    assert len(data["sources"]) == 1
    assert data["quiz"] is None

    changed = client.patch(
        f"/api/v1/scheduled-tests/{sid}",
        json={"weeks": 6, "frequencyWeeks": 3, "enabled": False},
        headers=headers,
    )
    assert changed.status_code == 200
    s2 = changed.json()["schedule"]
    assert s2["weeks"] == 6 and s2["frequencyWeeks"] == 3 and s2["enabled"] is False

    skipped = client.post(f"/api/v1/scheduled-tests/{sid}/skip", headers=headers)
    assert skipped.status_code == 200

    other_headers, _ = _user(client, "student2")
    assert client.get("/api/v1/scheduled-tests", headers=other_headers).json()["schedules"] == []
    assert client.patch(f"/api/v1/scheduled-tests/{sid}", json={"weeks": 2}, headers=other_headers).status_code == 404
    assert client.delete(f"/api/v1/scheduled-tests/{sid}", headers=other_headers).status_code == 404

    deleted = client.delete(f"/api/v1/scheduled-tests/{sid}", headers=headers)
    assert deleted.status_code == 200
    assert client.get("/api/v1/scheduled-tests", headers=headers).json()["schedules"] == []


def test_scheduled_build_creates_quiz_and_delete_imports(client, monkeypatch):
    headers, user_id = _user(client, "student3")
    _connect(user_id)
    content = (
        "Photosynthesis converts light energy into chemical energy inside chloroplasts. "
        "Plants use chlorophyll to absorb light and split water molecules, releasing oxygen. "
        "The Calvin cycle uses carbon dioxide and ATP to produce glucose for the plant. "
        "Respiration releases stored energy from glucose inside mitochondria for cell work."
    )
    _patch_classroom(monkeypatch, coursework=[_cw(title="Photosynthesis", description=content)])

    async def no_ai(*args, **kwargs):
        raise AIUnavailable("offline")

    monkeypatch.setattr(scheduled_api, "generate", no_ai)

    created = client.post(
        "/api/v1/scheduled-tests",
        json={"courseId": "gc1", "weeks": 4, "frequencyWeeks": 2},
        headers=headers,
    )
    sid = created.json()["schedule"]["id"]
    built = client.post(f"/api/v1/scheduled-tests/{sid}/build", headers=headers)
    assert built.status_code == 200, built.text
    data = built.json()
    assert data["insufficient"] is False
    assert data["provider"] == "local"
    assert data["quiz"] and data["quiz"]["questions"]
    assert data["quiz"]["tags"][0] == "scheduled-test"
    quiz_id = data["quiz"]["id"]

    fetched = client.get(f"/api/v1/quizzes/{quiz_id}", headers=headers)
    assert fetched.status_code == 200

    cleared = client.delete("/api/v1/scheduled-tests/imports", headers=headers)
    assert cleared.status_code == 200, cleared.text
    payload = cleared.json()
    assert payload["schedules"] == 1
    assert payload["quizzes"] == 1
    assert client.get(f"/api/v1/quizzes/{quiz_id}", headers=headers).status_code == 404


def test_gclass_disconnect_removes_scheduled_data(client, monkeypatch):
    headers, user_id = _user(client, "student4")
    _connect(user_id)
    _patch_classroom(monkeypatch, coursework=[])
    created = client.post(
        "/api/v1/scheduled-tests",
        json={"courseId": "gc1", "weeks": 2, "frequencyWeeks": 2},
        headers=headers,
    )
    assert created.status_code == 200
    disconnect = client.post("/api/v1/gclass/disconnect", headers=headers)
    assert disconnect.status_code == 200
    assert client.get("/api/v1/scheduled-tests", headers=headers).json()["schedules"] == []


def test_scheduled_service_collects_and_filters_sources():
    now = datetime.now(timezone.utc)
    old = (now - timedelta(weeks=8)).isoformat()
    recent = now.isoformat()
    sources = lt_source = __import__("app.services.scheduled_tests", fromlist=["collect_sources"])
    rows = sources.collect_sources(
        [
            _cw(cid="old", description="Old content") | {"updateTime": old},
            _cw(cid="new", description="Recent content about cells and energy") | {"updateTime": recent},
        ],
        [],
        weeks=4,
        now=now,
    )
    assert [r["id"] for r in rows] == ["new"]
    assert sources.insufficient_reason([])
    assert sources.insufficient_reason(rows)  # too few words
    assert sources.local_questions(rows, 2)


# ───────────────────────── Phase 4 learning tools ─────────────────────────


def test_past_paper_local_and_endpoint(client):
    paper = (
        "1. Explain why photosynthesis is important in plants. (4 marks)\n"
        "2. Calculate the rate of reaction from the graph. (3 marks)\n"
        "3. Compare aerobic and anaerobic respiration. (6 marks)\n"
        "4. Evaluate the effect of light intensity on photosynthesis. (6 marks)\n"
        "5. Describe the role of chlorophyll in photosynthesis. (2 marks)"
    )
    res = client.post("/api/v1/tools/past-paper", json={"text": paper, "subject": "Biology", "board": "AQA", "year": "2025"})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["provider"] == "local"
    assert data["topics"] and data["questionTypes"] and data["priorities"]
    assert data["aiNotice"]


def test_snap_solve_arithmetic_and_endpoint(client):
    res = client.post("/api/v1/tools/snap-solve", json={"text": "2 + 3 * 4"})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["answer"] == "14"
    assert len(data["steps"]) >= 2
    assert client.post("/api/v1/tools/snap-solve", json={"text": ""}).status_code == 400


def test_mock_oral_generate_and_grade(client):
    res = client.post("/api/v1/tools/mock-oral", json={"topic": "Photosynthesis", "level": "gcse", "count": 3})
    assert res.status_code == 200, res.text
    data = res.json()
    assert len(data["questions"]) == 3
    q = data["questions"][0]
    graded = client.post(
        "/api/v1/tools/mock-oral/grade",
        json={
            "topic": "Photosynthesis",
            "question": q["prompt"],
            "answer": "Photosynthesis converts light energy into chemical energy because chlorophyll absorbs light and makes glucose.",
            "keyPoints": q["keyPoints"],
        },
    )
    assert graded.status_code == 200, graded.text
    g = graded.json()
    assert 0 <= g["score"] <= 100
    assert g["feedback"] and g["provider"] == "local"


def test_formula_sheet_local_and_endpoint(client):
    res = client.post(
        "/api/v1/tools/formula-sheet",
        json={"topic": "Mechanics", "subject": "Physics", "level": "gcse", "text": "F = ma\n"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    formulas = [f for s in data["sections"] for f in s["formulas"]]
    assert formulas
    assert any("F = ma" in f["formula"] for f in formulas)


def test_mistake_bank_requires_auth_and_builds_practice(client):
    assert client.get("/api/v1/tools/mistake-bank").status_code == 401
    headers, user_id = _user(client, "mistake1")
    with SessionLocal() as db:
        db.add(
            models.Quiz(
                id="q_mistake",
                owner_id=user_id,
                title="Cells Quiz",
                category="Science",
                is_public=False,
                share_slug="cells-mistake",
            )
        )
        db.flush()
        db.add(
            models.Question(
                quiz_id="q_mistake",
                position=0,
                qtype="mcq",
                prompt="What organelle makes ATP?",
                options=["Mitochondrion", "Nucleus", "Ribosome", "Golgi"],
                correct=0,
                explanation="Mitochondria carry out respiration to make ATP.",
            )
        )
        db.add(
            models.Attempt(
                id="att_mistake",
                user_id=user_id,
                quiz_id="q_mistake",
                quiz_title="Cells Quiz",
                mode="study",
                score=0,
                total=1,
                percentage=0,
                answers=[{"questionIndex": 0, "selected": 1, "correct": False}],
            )
        )
        db.commit()
    res = client.get("/api/v1/tools/mistake-bank", headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["summary"]["total"] == 1
    m = data["mistakes"][0]
    assert m["correct"] == "Mitochondrion"
    assert m["selected"] == "Nucleus"
    practice = client.post("/api/v1/tools/mistake-bank/practice", json={"limit": 5}, headers=headers)
    assert practice.status_code == 200, practice.text
    assert practice.json()["quiz"]["questions"][0]["q"] == "What organelle makes ATP?"


def test_phase3_voice_assets_present():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    html = (root / "website" / "templates" / "index.html").read_text(encoding="utf-8")
    assert root.joinpath("VOICE.md").exists()
    assert 'id="settings-voice-select"' in html
    voice_doc = root.joinpath("VOICE.md").read_text(encoding="utf-8")
    assert "Pocket TTS" in voice_doc
    assert "no browser" in voice_doc.lower() or "no browser" in voice_doc.lower().replace("**", "")
