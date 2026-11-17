"""AuTron Mailings tests: drafting, digests, campaigns, sending."""

from __future__ import annotations

from app.api import mailings as mailings_api
from app.services import mailings as mail_service
from tests.helpers import auth_headers, signup


def test_parse_recipients_dedupes_and_validates():
    parsed = mail_service.parse_recipients(
        "A@Example.com, b@example.com\nA@example.com; not-an-email, c@x.io"
    )
    assert parsed == ["a@example.com", "b@example.com", "c@x.io"]


def test_plain_to_html_escapes_markup():
    html = mail_service.plain_to_html("Hello <script>alert(1)</script>\n\nBye & thanks")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "&amp;" in html


def test_local_draft_has_greeting_and_signoff():
    draft = mail_service.local_draft(
        "Remind the class about Friday's revision session.",
        "warm",
        "students",
        "reminder",
        "",
    )
    assert draft["provider"] == "local"
    assert draft["subject"]
    assert "Hi students," in draft["body"]
    assert "The QuizForge Team" in draft["body"]


def test_draft_local_fallback(client):
    res = client.post(
        "/api/v1/tools/mailings/draft",
        json={"brief": "Tell parents about the new homework policy.", "tone": "formal", "audience": "parents"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["subject"]
    assert body["body"]
    assert body["provider"] == "local"


def test_draft_uses_ai_when_available(client, monkeypatch):
    async def fake_generate(*_args, **_kwargs):
        return ('{"subject":"Revision plan","body":"Hi all,\\n\\nPlan attached.\\n\\nBest,\\nMs A"}', "openrouter")

    monkeypatch.setattr(mailings_api, "generate", fake_generate)
    res = client.post("/api/v1/tools/mailings/draft", json={"brief": "Send the revision plan."})
    assert res.status_code == 200
    assert res.json()["provider"] == "openrouter"
    assert res.json()["subject"] == "Revision plan"


def test_draft_rejects_tiny_brief(client):
    assert client.post("/api/v1/tools/mailings/draft", json={"brief": "hi"}).status_code == 400


def test_digest_local_fallback(client):
    res = client.post(
        "/api/v1/tools/mailings/digest",
        json={
            "period": "this week",
            "audience": "learners",
            "items": [
                {"text": "Completed 3 quizzes averaging 82%."},
                {"text": "Reviewed 40 flashcards."},
            ],
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["provider"] == "local"
    assert "Completed 3 quizzes" in body["body"]
    assert body["highlights"]


def test_digest_empty_requires_content(client):
    assert client.post("/api/v1/tools/mailings/digest", json={}).status_code == 400


def test_campaigns_require_auth(client):
    assert client.get("/api/v1/mailings/campaigns").status_code == 401
    assert client.post("/api/v1/mailings/campaigns", json={"subject": "x", "body": "y"}).status_code == 401


def test_campaign_lifecycle_and_send(client):
    session = signup(client, "mailer", "correct-horse-battery")
    headers = auth_headers(session)

    created = client.post(
        "/api/v1/mailings/campaigns",
        json={
            "subject": "Weekly check-in",
            "body": "Hi team,\n\nGreat week.\n\nBest,\nQuizForge",
            "recipients": ["a@example.com", "b@example.com"],
        },
        headers=headers,
    )
    assert created.status_code == 200
    campaign = created.json()
    assert campaign["status"] == "draft"
    assert campaign["recipients"] == ["a@example.com", "b@example.com"]

    listed = client.get("/api/v1/mailings/campaigns", headers=headers).json()["campaigns"]
    assert len(listed) == 1

    sent = client.post(f"/api/v1/mailings/campaigns/{campaign['id']}/send", headers=headers)
    assert sent.status_code == 200
    assert sent.json()["status"] == "sent"
    assert sent.json()["sentCount"] == 2
    assert sent.json()["failedCount"] == 0

    again = client.post(f"/api/v1/mailings/campaigns/{campaign['id']}/send", headers=headers)
    assert again.status_code == 400

    deleted = client.delete(f"/api/v1/mailings/campaigns/{campaign['id']}", headers=headers)
    assert deleted.status_code == 200
    assert client.get("/api/v1/mailings/campaigns", headers=headers).json()["campaigns"] == []


def test_campaign_rejects_bad_recipients(client):
    headers = auth_headers(signup(client, "mailer2", "correct-horse-battery"))
    res = client.post(
        "/api/v1/mailings/campaigns",
        json={"subject": "x", "body": "y", "recipients": ["nope", "also-bad"]},
        headers=headers,
    )
    assert res.status_code == 400


def test_campaign_ownership_is_isolated(client):
    alice = auth_headers(signup(client, "alicemail", "correct-horse-battery"))
    bob = auth_headers(signup(client, "bobmail", "correct-horse-battery"))
    created = client.post(
        "/api/v1/mailings/campaigns",
        json={"subject": "s", "body": "b", "recipients": ["a@example.com"]},
        headers=alice,
    ).json()
    assert client.delete(f"/api/v1/mailings/campaigns/{created['id']}", headers=bob).status_code == 404


def test_scheduled_campaign_processes_due(client):
    headers = auth_headers(signup(client, "mailer3", "correct-horse-battery"))
    created = client.post(
        "/api/v1/mailings/campaigns",
        json={
            "subject": "Later",
            "body": "Body",
            "recipients": ["a@example.com"],
            "scheduledAt": "2000-01-01T00:00:00+00:00",
        },
        headers=headers,
    ).json()
    assert created["status"] == "scheduled"

    processed = client.post("/api/v1/mailings/process", headers=headers)
    assert processed.status_code == 200
    assert processed.json()["processed"] == 1
    assert processed.json()["campaigns"][0]["status"] == "sent"
