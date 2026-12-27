"""Landing page featured demo + privacy tests."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app import models
from app.db import SessionLocal
from tests.helpers import signup

PASSWORD = "correct-horse-battery"
ROOT = Path(__file__).resolve().parent.parent


def _headers_and_id(client, username, email=None):
    res = signup(client, username, PASSWORD, email=email)
    assert res.status_code == 200, res.text
    token = res.json()["token"]
    with SessionLocal() as db:
        user = db.scalar(select(models.User).where(models.User.username == username))
        return {"Authorization": f"Bearer {token}"}, user.id


def _quiz(db, quiz_id, owner_id, *, public=True, featured=False, questions=6, title=None):
    quiz = models.Quiz(
        id=quiz_id,
        owner_id=owner_id,
        title=title or quiz_id,
        description="Sample description",
        category="Science",
        is_public=public,
        is_featured=featured,
        share_slug=quiz_id + "-slug",
    )
    db.add(quiz)
    db.flush()
    for i in range(questions):
        db.add(
            models.Question(
                quiz_id=quiz_id,
                position=i,
                qtype="mcq",
                prompt=f"Question {i + 1}?",
                options=["A", "B", "C", "D"],
                correct=1,
                explanation="Because B.",
            )
        )
    return quiz


def test_featured_quizzes_endpoint_only_public_and_sanitized(client):
    headers, owner_id = _headers_and_id(client, "owner1", "owner@example.com")
    _headers_and_id(client, "other1")
    with SessionLocal() as db:
        _quiz(db, "q_public_featured", owner_id, public=True, featured=True, questions=7)
        _quiz(db, "q_private_featured", owner_id, public=False, featured=True)
        _quiz(db, "q_public_plain", owner_id, public=True, featured=False)
        db.commit()
    res = client.get("/api/v1/public/featured-quizzes")
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["count"] == 1
    quiz = data["quizzes"][0]
    assert quiz["id"] == "q_public_featured"
    assert len(quiz["questions"]) == 5  # capped for the instant demo
    assert set(quiz.keys()) == {"id", "title", "category", "description", "questions"}
    assert all(set(q.keys()) == {"q", "options", "correct", "explanation", "type"} for q in quiz["questions"])
    dumped = res.text
    assert "owner1" not in dumped and "owner@example.com" not in dumped
    assert "q_private_featured" not in dumped and "q_public_plain" not in dumped


def test_featured_quizzes_empty_state(client):
    res = client.get("/api/v1/public/featured-quizzes")
    assert res.status_code == 200
    assert res.json() == {"quizzes": [], "count": 0}


def test_admin_toggle_featured_permissions_and_audit(client):
    admin_headers, admin_id = _headers_and_id(client, "admin1", "admin@example.com")
    with SessionLocal() as db:
        admin = db.get(models.User, admin_id)
        admin.is_admin = True
        _quiz(db, "q_toggle", admin_id, public=True, featured=False)
        _quiz(db, "q_private_toggle", admin_id, public=False, featured=False)
        db.commit()
    user_headers, _ = _headers_and_id(client, "normal1")
    assert client.post("/api/v1/admin/toggle-featured", json={"quizId": "q_toggle"}, headers=user_headers).status_code == 403
    # Private quizzes cannot be featured until they are public.
    private_res = client.post("/api/v1/admin/toggle-featured", json={"quizId": "q_private_toggle"}, headers=admin_headers)
    assert private_res.status_code == 400
    res = client.post("/api/v1/admin/toggle-featured", json={"quizId": "q_toggle"}, headers=admin_headers)
    assert res.status_code == 200, res.text
    assert res.json()["featured"] is True
    assert client.get("/api/v1/public/featured-quizzes").json()["count"] == 1
    res2 = client.post("/api/v1/admin/toggle-featured", json={"quizId": "q_toggle"}, headers=admin_headers)
    assert res2.json()["featured"] is False
    assert client.get("/api/v1/public/featured-quizzes").json()["count"] == 0
    with SessionLocal() as db:
        logs = db.scalars(select(models.AuditLog).where(models.AuditLog.action == "feature_quiz")).all()
        assert len(logs) == 1


def test_landing_shell_order_and_no_legacy_notes_box(client):
    html = client.get("/").text
    markers = [
        "lp-hero", "Try a quiz", "lp-preview", "lp-demo",
        "lp-core", "lp-how", "lp-exams", "lp-final", "lp-footer",
    ]
    positions = [html.index(m) for m in markers if m in html]
    assert len(positions) == len(markers), [m for m in markers if m not in html]
    assert positions == sorted(positions)
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "/api/v1/public/featured-quizzes" in js
    assert "demoSection.hidden = !hasDemo" in js
    assert "nav('explore')" in js
    assert "Paste your notes, drop a text file" not in html
    assert "id=\"notes-drop\"" not in html
    assert html.count("Make one from your own notes") == 1
    assert html.count("lp-demo-after") == 0
    assert 'id="lp-demo" hidden' in html
    landing = html[html.index('id="view-home"'):html.index('<!-- ══ EXPLORE')]
    # Only exam boards with real content are shown on the landing page
    assert "Leaving Cert" in landing and "Junior Cycle" in landing
    for extra in ("GCSE", "A-Level", "IB Diploma", "AP</b>", "SAT</b>", "ACT</b>", "JEE</b>", "NEET</b>", "Abitur", "Baccalauréat"):
        assert extra not in landing, extra
    assert "With an AI provider configured" not in landing
    assert "local fallbacks" not in landing
    # No fake social-proof claims / numbers on the landing shell
    assert "testimonial" not in html.lower()
    assert "10,000" not in html and "100,000" not in html
