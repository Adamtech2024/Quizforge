"""Shared note snapshot tests."""

from __future__ import annotations

from tests.helpers import auth_headers, signup

NOTE = "# Photosynthesis\n\nChlorophyll absorbs red and blue light.\n\n- Light reactions\n- Calvin cycle"


def test_share_and_read_note(client):
    created = client.post(
        "/api/v1/notes/share",
        json={"title": "Biology notes", "content": NOTE},
    )
    assert created.status_code == 200
    body = created.json()
    assert body["slug"]
    assert body["title"] == "Biology notes"
    assert body["url"].endswith("/n/" + body["slug"])

    fetched = client.get(f"/api/v1/notes/shared/{body['slug']}")
    assert fetched.status_code == 200
    note = fetched.json()
    assert note["title"] == "Biology notes"
    assert note["content"] == NOTE
    assert note["views"] == 1

    again = client.get(f"/api/v1/notes/shared/{body['slug']}")
    assert again.status_code == 200
    assert again.json()["views"] == 2


def test_share_derives_title_and_links_owner(client):
    response = signup(client, "noteowner", "correct-horse-battery")
    created = client.post(
        "/api/v1/notes/share",
        json={"content": "## Untitled heading\n\nBody text."},
        headers=auth_headers(response),
    )
    assert created.status_code == 200
    body = created.json()
    assert body["title"] == "Untitled heading"

    from app import models
    from app.db import SessionLocal

    with SessionLocal() as db:
        note = db.query(models.SharedNote).filter_by(slug=body["slug"]).one()
        assert note.owner_id is not None


def test_share_rejects_empty_and_oversized_content(client):
    assert client.post("/api/v1/notes/share", json={"content": "   "}).status_code == 400
    oversized = "x" * 200_001
    assert client.post("/api/v1/notes/share", json={"content": oversized}).status_code == 422


def test_shared_note_missing_and_bad_slug(client):
    assert client.get("/api/v1/notes/shared/doesnotexist").status_code == 404
    assert client.get("/api/v1/notes/shared/bad!slug").status_code == 404
