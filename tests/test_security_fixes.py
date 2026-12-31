"""Security regression tests added with the audit fixes."""

from __future__ import annotations

import pytest

from app.config import validate_security_settings
from tests.helpers import auth_headers, signup


def test_forgot_password_never_returns_reset_link(client, monkeypatch):
    signup(client, "resetuser", "correct-horse-battery", email="resetuser@example.com")
    captured = {}

    async def fake_send(to, link):
        captured["to"] = to
        captured["link"] = link
        return True

    monkeypatch.setattr("app.accounts.api_auth.send_password_reset", fake_send)
    response = client.post("/api/v1/auth/forgot-password", json={"email": "resetuser@example.com"})
    assert response.status_code == 200
    body = response.json()
    assert "reset_link" not in body
    assert "dev_reset_url" not in body
    assert "reset_token" not in response.text
    assert captured.get("link", "").startswith("http")


def test_forgot_password_unknown_account_is_indistinguishable(client):
    response = client.post("/api/v1/auth/forgot-password", json={"email": "nobody@example.com"})
    assert response.status_code == 200
    assert set(response.json()) == {"status", "message"}


def test_csrf_cookie_only_is_rejected_and_header_must_match(client):
    signup(client, "csrfuser", "correct-horse-battery")
    # Cookie-only mutation must fail (the cookie is ambient authority).
    cookie_only = client.post("/api/v1/auth/update-profile", json={"displayName": "No Header"})
    assert cookie_only.status_code == 403

    csrf = client.cookies.get("qf_csrf")
    assert csrf
    wrong = client.post(
        "/api/v1/auth/update-profile",
        json={"displayName": "Wrong Header"},
        headers={"X-CSRF-Token": "not-the-token"},
    )
    assert wrong.status_code == 403

    # Header matching session + cookie succeeds for a cookie session.
    good = client.post(
        "/api/v1/auth/update-profile",
        json={"displayName": "Good Header"},
        headers={"X-CSRF-Token": csrf},
    )
    assert good.status_code == 200
    assert good.json()["user"]["displayName"] == "Good Header"

    # Removing the cookie while keeping the session cookie must also fail.
    client.cookies.delete("qf_csrf")
    no_cookie = client.post(
        "/api/v1/auth/update-profile",
        json={"displayName": "No Cookie"},
        headers={"X-CSRF-Token": csrf},
    )
    assert no_cookie.status_code == 403


def test_bearer_requests_remain_csrf_exempt(client):
    response = signup(client, "beareruser", "correct-horse-battery")
    client.cookies.clear()
    updated = client.post(
        "/api/v1/auth/update-profile",
        json={"displayName": "Bearer User"},
        headers=auth_headers(response),
    )
    assert updated.status_code == 200


def test_security_settings_guard():
    # Development warns but does not block.
    validate_security_settings("development", False, "short")
    # Production-like environments must have a strong secret and secure cookies.
    with pytest.raises(RuntimeError):
        validate_security_settings("production", True, "")
    with pytest.raises(RuntimeError):
        validate_security_settings("production", True, "change-me")
    with pytest.raises(RuntimeError):
        validate_security_settings("production", True, "x" * 31)
    with pytest.raises(RuntimeError):
        validate_security_settings("production", False, "x" * 64)
    validate_security_settings("production", True, "x" * 64)


def test_auth_signin_rate_limited_per_identifier(client):
    signup(client, "ratelimituser", "correct-horse-battery")
    payload = {"username": "ratelimituser", "password": "wrong-password"}
    for _ in range(10):
        assert client.post("/api/v1/auth/signin", json=payload).status_code == 401
    assert client.post("/api/v1/auth/signin", json=payload).status_code == 429


def test_auth_signup_rate_limited(client):
    for i in range(5):
        payload = {"username": "signuplimited", "password": "correct-horse-battery", "email": f"x{i}@example.com"}
        res = client.post("/api/v1/auth/signup", json=payload)
        assert res.status_code in (200, 409)
    res = client.post(
        "/api/v1/auth/signup",
        json={"username": "signuplimited", "password": "correct-horse-battery"},
    )
    assert res.status_code == 429


# ---------- High: SSRF, extraction bombs, private quiz defaults ----------

import asyncio
import io
import zipfile

import httpx

from app import security
from app.services import bulk_io, extract
from tests.helpers import auth_headers, signup


def test_fetch_guarded_revalidates_redirects_before_fetching():
    seen: list[str] = []

    async def check(url: str) -> bool:
        return "private" not in url and "169.254" not in url

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if str(request.url).endswith("/start"):
            return httpx.Response(302, headers={"location": "http://169.254.169.254/"})
        return httpx.Response(200, content=b"should-not-be-fetched")

    async def run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
            await security.fetch_guarded(
                client, "https://public.example/start", max_bytes=1000, validator=check
            )

    with pytest.raises(ValueError):
        asyncio.run(run())
    assert seen == ["https://public.example/start"]


def test_fetch_guarded_aborts_oversized_stream():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 5000)

    async def run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
            await security.fetch_guarded(
                client, "https://public.example/x", max_bytes=1000, validator=lambda u: _true()
            )

    async def _true():
        return True

    with pytest.raises(ValueError):
        asyncio.run(run())


def test_docx_decompression_bomb_is_rejected(tmp_path, monkeypatch):
    path = tmp_path / "bomb.docx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", "<doc>" + "A" * 5000 + "</doc>")
    monkeypatch.setattr(extract, "MAX_XML_BYTES", 100)
    with pytest.raises(ValueError):
        extract.extract(path, path.name)


def test_apkg_oversized_collection_is_rejected(monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("collection.anki2", b"x" * 5000)
    monkeypatch.setattr(bulk_io, "MAX_APKG_DB_BYTES", 100)
    with pytest.raises(ValueError):
        bulk_io.parse_anki_apkg(buf.getvalue())


def test_upload_requires_auth(client):
    client.cookies.clear()
    res = client.post(
        "/api/v1/ai/upload",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
    )
    assert res.status_code == 401


def test_sync_new_quiz_private_by_default_and_preserves_existing_visibility(client):
    headers = auth_headers(signup(client, "privdefault", "correct-horse-battery"))
    client.cookies.clear()
    hidden = {
        "id": "qf3_hidden_default",
        "title": "Hidden by default",
        "questions": [{"q": "1+1?", "options": ["1", "2"], "correct": 1, "type": "mcq"}],
    }
    assert client.post("/api/v1/sync", headers=headers, json={"quizzes": [hidden]}).status_code == 200
    assert client.get("/api/v1/public/quizzes").json()["quizzes"] == []
    assert client.get("/api/v1/quizzes/qf3_hidden_default").status_code == 404

    public = {**hidden, "id": "qf3_still_public", "title": "Public", "public": True}
    assert client.post("/api/v1/sync", headers=headers, json={"quizzes": [public]}).status_code == 200
    assert client.get("/api/v1/quizzes/qf3_still_public").status_code == 200
    # Later sync without "public" must not flip it private or public.
    no_flag = {k: v for k, v in public.items() if k != "public"}
    assert client.post("/api/v1/sync", headers=headers, json={"quizzes": [no_flag]}).status_code == 200
    assert client.get("/api/v1/quizzes/qf3_still_public").status_code == 200
    # Nor should a hidden quiz become public when the field is omitted.
    assert client.get("/api/v1/quizzes/qf3_hidden_default").status_code == 404


def test_sync_sanitizes_cover_and_question_image_urls(client):
    headers = auth_headers(signup(client, "urlclean", "correct-horse-battery"))
    quiz = {
        "id": "qf3_url_quiz",
        "title": "URLs",
        "public": True,
        "cover": "javascript:alert(1)",
        "questions": [
            {"q": "Q1", "options": ["a", "b"], "correct": 0, "type": "mcq", "image": "data:image/png;base64,AAA"},
            {"q": "Q2", "options": ["a", "b"], "correct": 0, "type": "mcq", "image": "https://example.com/x.png"},
        ],
    }
    assert client.post("/api/v1/sync", headers=headers, json={"quizzes": [quiz]}).status_code == 200
    stored = client.get("/api/v1/quizzes/qf3_url_quiz", headers=headers).json()["quiz"]
    assert stored["cover"] == ""
    assert stored["questions"][0]["image"] == ""
    assert stored["questions"][1]["image"] == "https://example.com/x.png"


# ---------- Medium: body limits, health, sync validation, frontend fixes ----------

import json
from pathlib import Path

from app import main as main_module


def test_body_size_middleware_bad_content_length_is_400(client):
    res = client.post(
        "/api/v1/surveys/public/nope/respond",
        content=b"x" * 10,
        headers={"content-length": "not-a-number"},
    )
    assert res.status_code == 400


def test_body_size_middleware_chunked_body_capped(client, monkeypatch):
    monkeypatch.setattr(main_module, "MAX_BODY_SIZE", 10)

    def chunks():
        yield b"x" * 20

    res = client.post("/api/v1/surveys/public/nope/respond", content=chunks())
    assert res.status_code == 413


def test_health_returns_503_when_database_is_down(client, monkeypatch):
    class BrokenEngine:
        def connect(self):
            raise RuntimeError("db down")

    monkeypatch.setattr("app.db.engine", BrokenEngine())
    res = client.get("/health")
    assert res.status_code == 503
    assert res.json()["status"] == "degraded"


def test_public_quizzes_pagination_caps_limit(client):
    assert client.get("/api/v1/public/quizzes?limit=51").status_code == 422
    res = client.get("/api/v1/public/quizzes?limit=10&offset=5")
    assert res.status_code == 200
    assert res.json()["quizzes"] == []


def test_public_quizzes_default_limit_is_50(client):
    from app import models
    from app.db import SessionLocal

    headers = auth_headers(signup(client, "manyowner", "correct-horse-battery"))
    with SessionLocal() as db:
        from app import models as m

        user = db.query(m.User).filter(m.User.username == "manyowner").one()
        for i in range(55):
            db.add(
                m.Quiz(
                    id=f"q_bulk_{i}",
                    owner_id=user.id,
                    title=f"Quiz {i}",
                    is_public=True,
                    share_slug=f"q-bulk-{i}",
                )
            )
        db.commit()
    res = client.get("/api/v1/public/quizzes")
    assert len(res.json()["quizzes"]) == 50
    res2 = client.get("/api/v1/public/quizzes?offset=50&limit=50")
    assert len(res2.json()["quizzes"]) == 5


def test_play_endpoint_is_rate_limited(client):
    headers = auth_headers(signup(client, "playrl", "correct-horse-battery"))
    quiz = {
        "id": "qf3_play_rl",
        "title": "RL",
        "public": True,
        "questions": [{"q": "1+1?", "options": ["1", "2"], "correct": 1, "type": "mcq"}],
    }
    assert client.post("/api/v1/sync", headers=headers, json={"quizzes": [quiz]}).status_code == 200
    client.cookies.clear()
    for _ in range(60):
        assert client.post("/api/v1/quizzes/qf3_play_rl/play").status_code == 200
    assert client.post("/api/v1/quizzes/qf3_play_rl/play").status_code == 429


def test_sync_skips_bad_attempt_numbers_and_caps_kv_total(client, monkeypatch):
    headers = auth_headers(signup(client, "syncedge", "correct-horse-battery"))
    attempts = [
        {"id": "att_bad", "quizId": "q", "score": "not-a-number", "total": 5},
        {"id": "att_good", "quizId": "q", "score": 5, "total": 5},
    ]
    res = client.post("/api/v1/sync", headers=headers, json={"attempts": attempts})
    assert res.status_code == 200
    assert res.json()["skippedAttempts"] == 1
    stats = client.get("/api/v1/stats/user/syncedge", headers=headers).json()
    assert stats["summary"]["total"] == 1

    res2 = client.post(
        "/api/v1/sync/attempts",
        headers=headers,
        json={"attempts": [{"id": "att_bad2", "score": None, "total": "x"}]},
    )
    assert res2.status_code == 200
    assert res2.json()["skipped"] == 1

    from app.api import sync as sync_module

    monkeypatch.setattr(sync_module, "SYNC_KV_MAX_TOTAL_BYTES", 50)
    too_big = client.post(
        "/api/v1/sync",
        headers=headers,
        json={"kv": {"qf3_a": {"v": "x" * 40, "ts": 1}, "qf3_b": {"v": "y" * 40, "ts": 1}}},
    )
    assert too_big.status_code == 413


def test_frontend_router_and_escaper_fixes():
    root = Path(__file__).resolve().parent.parent
    js = (root / "website" / "static" / "js" / "app.js").read_text()
    # Only the real Filing Sorter fsLoad remains; formula sheet has its own name.
    assert js.count("function fsLoad(") == 1
    assert "else if(view==='formula-sheet')formulaLoad();" in js
    assert "function escJs(" in js
    assert ".replace(/'/g,'&#39;')" in js
    assert "onclick=\"notesSelect('${esc(note.id)}')\"" not in js
    # Leaving study rooms / live quiz stops their pollers inside nav().
    nav_body = js[js.index("function nav(view,skipHash){"):js.index("/* ═══════════════════════════════════════════════════════\n   AUTH")]
    assert "studyStopPolling()" in nav_body
    assert "liveStopPolling()" in nav_body
    sw = (root / "website" / "static" / "sw.js").read_text()
    assert "/static/js/app.js" in sw and "/static/css/app.css" in sw
