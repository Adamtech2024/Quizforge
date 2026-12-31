"""Play counter and attempt de-duplication regression tests."""

from __future__ import annotations

from pathlib import Path

from tests.helpers import auth_headers, signup

ROOT = Path(__file__).resolve().parent.parent


def _quiz(quiz_id="qf3_play_quiz", plays=0):
    return {
        "id": quiz_id,
        "title": "Play counter quiz",
        "category": "Maths",
        "public": True,
        "plays": plays,
        "questions": [{"q": "1+1?", "options": ["1", "2"], "correct": 1, "type": "mcq"}],
    }


def _attempt(quiz_id, attempt_id=None):
    attempt = {
        "quizId": quiz_id,
        "quizTitle": "Play counter quiz",
        "score": 1,
        "total": 1,
        "percentage": 100,
        "mode": "test",
        "date": 1_700_000_200_000,
        "answers": [{"questionIndex": 0, "selected": 1, "correct": True}],
    }
    if attempt_id:
        attempt["id"] = attempt_id
    return attempt


def test_attempt_sync_does_not_increment_plays_and_is_idempotent(client):
    res = signup(client, "player1")
    headers = auth_headers(res)
    assert client.post("/api/v1/sync", headers=headers, json={"quizzes": [_quiz()]}).status_code == 200

    # Old local attempts without an id sync repeatedly: deterministic server id
    # keeps one row and never adds play counts.
    for _ in range(3):
        r = client.post("/api/v1/sync/attempts", headers=headers, json={"attempts": [_attempt("qf3_play_quiz")]})
        assert r.status_code == 200
    stats = client.get("/api/v1/stats/user/player1", headers=headers).json()
    assert stats["summary"]["total"] == 1
    assert client.get("/api/v1/public/quizzes").json()["quizzes"][0]["plays"] == 0

    # Full /sync with the same attempt also stays idempotent.
    for _ in range(2):
        r = client.post(
            "/api/v1/sync",
            headers=headers,
            json={"user": {"username": "player1"}, "quizzes": [_quiz()], "attempts": [_attempt("qf3_play_quiz")]},
        )
        assert r.status_code == 200
    stats = client.get("/api/v1/stats/user/player1", headers=headers).json()
    assert stats["summary"]["total"] == 1
    assert client.get("/api/v1/public/quizzes").json()["quizzes"][0]["plays"] == 0


def test_play_endpoint_counts_exactly_once_per_call(client):
    res = signup(client, "player2")
    headers = auth_headers(res)
    assert client.post("/api/v1/sync", headers=headers, json={"quizzes": [_quiz("qf3_play_2", 4)]}).status_code == 200
    # Syncing an attempt with an explicit id must not touch plays either.
    client.post("/api/v1/sync/attempts", headers=headers, json={"attempts": [_attempt("qf3_play_2", "att_explicit_1")]})
    assert client.get("/api/v1/public/quizzes").json()["quizzes"][0]["plays"] == 4

    client.cookies.clear()
    first = client.post("/api/v1/quizzes/qf3_play_2/play")
    assert first.status_code == 200 and first.json()["plays"] == 5
    second = client.post("/api/v1/quizzes/qf3_play_2/play")
    assert second.status_code == 200 and second.json()["plays"] == 6
    assert client.get("/api/v1/public/quizzes").json()["quizzes"][0]["plays"] == 6


def test_frontend_play_and_ui_fixes():
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    css = (ROOT / "website" / "static" / "css" / "app.css").read_text()
    sw = (ROOT / "website" / "static" / "sw.js").read_text()

    # startPlay counts via the server endpoint once and gives attempts stable ids.
    assert "/play',{method:'POST'}" in js
    assert "att_'+Date.now()+" in js
    assert "currentQuiz.plays=(currentQuiz.plays||0)+1" not in js
    # Backend attempt recorder no longer increments plays.
    services = (ROOT / "app" / "services" / "quizzes.py").read_text()
    assert "quiz.plays = int(quiz.plays or 0) + 1" not in services
    assert "att_sync_" in services

    # Dashboard text buttons no longer get the icon-only back-button sizing.
    assert ".btn-back{" in css and ".btn-back::before" in css
    assert ".btn-icon{display:inline-flex" not in css
    assert 'class="btn btn-ghost btn-back" onclick="exitFlashcards()"' in html
    assert 'class="btn btn-ghost btn-icon btn-sm" onclick="editQuiz' in js  # text buttons keep btn-icon

    # Cache-busted tools.js + PWA cache version so HOT Learn Anything appears.
    assert '/static/js/core/tools.js?v=33' in html
    assert '/static/css/app.css?v=29' in html and '/static/js/app.js?v=35' in html
    assert "quizforge-pwa-v3.2.0" in sw
    assert 'slug: "learn-anything"' in (ROOT / "website" / "static" / "js" / "core" / "tools.js").read_text()
