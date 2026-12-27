"""OAuth start/callback, linked-account, and account-linking tests."""

from __future__ import annotations

from contextlib import contextmanager
from urllib.parse import parse_qs, urlparse

from sqlalchemy import select

from app import models
from app.config import settings
from app.db import SessionLocal
from app.accounts.oauth import OAuthError, resolve_user
from tests.helpers import auth_headers, signup


@contextmanager
def oauth_enabled(provider: str = "google"):
    """Temporarily enable a provider despite the frozen settings dataclass."""
    fields = {
        f"oauth_{provider}_enabled": True,
        f"{provider}_client_id": f"test-{provider}-client",
        f"{provider}_client_secret": f"test-{provider}-secret",
    }
    previous = {key: getattr(settings, key) for key in fields}
    for key, value in fields.items():
        object.__setattr__(settings, key, value)
    try:
        yield
    finally:
        for key, value in previous.items():
            object.__setattr__(settings, key, value)


def test_oauth_providers_disabled_by_default(client):
    response = client.get("/api/v1/auth/oauth/providers")
    assert response.status_code == 200
    assert response.json()["providers"] == []


def test_disabled_provider_start_redirects_with_message(client):
    response = client.get("/api/v1/auth/google/start", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?oauth_error=")
    assert "not%20configured" in response.headers["location"]


def test_google_start_builds_pkce_authorize_url(client):
    with oauth_enabled("google"):
        response = client.get("/api/v1/auth/google/start", follow_redirects=False)

    assert response.status_code == 303
    location = response.headers["location"]
    parsed = urlparse(location)
    assert parsed.netloc == "accounts.google.com"
    query = parse_qs(parsed.query)
    assert query["client_id"] == ["test-google-client"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["code_challenge"][0]
    assert query["state"][0]
    assert query["redirect_uri"] == [f"{settings.app_base_url}/api/v1/auth/google/callback"]
    assert "qf_oauth" in response.cookies


def test_github_start_uses_github_authorize_endpoint(client):
    with oauth_enabled("github"):
        response = client.get("/api/v1/auth/github/start", follow_redirects=False)

    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("https://github.com/login/oauth/authorize?")
    query = parse_qs(urlparse(location).query)
    assert query["scope"] == ["read:user user:email"]
    assert query["redirect_uri"] == [f"{settings.app_base_url}/api/v1/auth/github/callback"]


def test_callback_rejects_missing_or_wrong_state(client):
    with oauth_enabled("google"):
        missing = client.get("/api/v1/auth/google/callback?code=abc", follow_redirects=False)
        assert missing.status_code == 303
        assert "expired" in missing.headers["location"]

        wrong = client.get(
            "/api/v1/auth/google/callback?code=abc&state=not-the-state", follow_redirects=False
        )
        assert wrong.status_code == 303
        assert "expired" in wrong.headers["location"]


def test_callback_provider_error_redirects_cleanly(client):
    response = client.get("/api/v1/auth/google/callback?error=access_denied", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?oauth_error=")


def test_google_callback_creates_user_and_session(client, monkeypatch):
    async def fake_exchange(config, code, verifier):
        assert code == "good-code"
        assert verifier
        return "fake-access-token"

    async def fake_profile(config, token):
        assert token == "fake-access-token"
        return {
            "id": "google-user-1",
            "email": "oauthuser@example.com",
            "email_verified": True,
            "name": "OAuth User",
            "avatar": "",
        }

    with oauth_enabled("google"):
        start = client.get("/api/v1/auth/google/start", follow_redirects=False)
        state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]

        monkeypatch.setattr("app.accounts.api_oauth.exchange_code", fake_exchange)
        monkeypatch.setattr("app.accounts.api_oauth.fetch_profile", fake_profile)

        callback = client.get(
            f"/api/v1/auth/google/callback?code=good-code&state={state}",
            follow_redirects=False,
        )

        assert callback.status_code == 303
        assert callback.headers["location"] == "/dashboard"

        me = client.get("/api/v1/me")
        assert me.status_code == 200
        assert me.json()["user"]["username"] == "oauthuser"
        assert me.json()["user"]["email"] == "oauthuser@example.com"

        replay = client.get(
            f"/api/v1/auth/google/callback?code=good-code&state={state}",
            follow_redirects=False,
        )
        assert replay.status_code == 303
        assert "expired" in replay.headers["location"]


def test_linked_accounts_endpoint_requires_auth(client):
    assert client.get("/api/v1/me/oauth").status_code == 401


def test_linked_accounts_list_and_unlink(client):
    response = signup(client, "linked", "correct-horse-battery")
    headers = auth_headers(response)

    listing = client.get("/api/v1/me/oauth", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["hasPassword"] is True
    assert listing.json()["accounts"] == []

    db = SessionLocal()
    try:
        user = db.scalar(select(models.User).where(models.User.username == "linked"))
        db.add(
            models.OAuthAccount(
                user_id=user.id,
                provider="github",
                provider_user_id="gh-123",
                email="linked@example.com",
            )
        )
        db.commit()
    finally:
        db.close()

    listing = client.get("/api/v1/me/oauth", headers=headers)
    assert [row["provider"] for row in listing.json()["accounts"]] == ["github"]

    removed = client.delete("/api/v1/me/oauth/github", headers=headers)
    assert removed.status_code == 200
    assert client.get("/api/v1/me/oauth", headers=headers).json()["accounts"] == []


def test_passwordless_user_cannot_unlink_only_sign_in(client):
    response = signup(client, "oauthonly", "correct-horse-battery")
    headers = auth_headers(response)

    db = SessionLocal()
    try:
        user = db.scalar(select(models.User).where(models.User.username == "oauthonly"))
        user.password_hash = None
        db.add(
            models.OAuthAccount(
                user_id=user.id,
                provider="google",
                provider_user_id="g-123",
                email="oauthonly@example.com",
            )
        )
        db.commit()
    finally:
        db.close()

    blocked = client.delete("/api/v1/me/oauth/google", headers=headers)
    assert blocked.status_code == 400
    assert "password" in blocked.json()["detail"].lower()


def test_resolve_user_links_verified_email(client):
    signup(client, "emailuser", "correct-horse-battery", email="person@example.com")

    db = SessionLocal()
    try:
        user = db.scalar(select(models.User).where(models.User.username == "emailuser"))
        user.email_verified = True
        db.commit()

        resolved = resolve_user(
            db,
            "google",
            {
                "id": "g-999",
                "email": "person@example.com",
                "email_verified": True,
                "name": "Person",
                "avatar": "",
            },
        )
        assert resolved.id == user.id
    finally:
        db.close()


def test_resolve_user_refuses_unverified_email_collision(client):
    signup(client, "unverified", "correct-horse-battery", email="unverified@example.com")

    db = SessionLocal()
    try:
        try:
            resolve_user(
                db,
                "github",
                {
                    "id": "gh-999",
                    "email": "unverified@example.com",
                    "email_verified": True,
                    "name": "Person",
                    "avatar": "",
                },
            )
        except OAuthError as exc:
            assert exc.code == "email_unverified"
        else:
            raise AssertionError("unverified email collision should be refused")
    finally:
        db.close()


def test_resolve_user_creates_unique_username(client):
    db = SessionLocal()
    try:
        first = resolve_user(
            db,
            "google",
            {
                "id": "g-1",
                "email": "same@example.com",
                "email_verified": True,
                "name": "Same Name",
                "avatar": "",
            },
        )
        second = resolve_user(
            db,
            "github",
            {
                "id": "gh-1",
                "email": "",
                "email_verified": False,
                "name": "same",
                "avatar": "",
            },
        )
        assert first.username != second.username
    finally:
        db.close()


def test_cannot_link_provider_owned_by_another_user(client):
    first = signup(client, "firstlink", "correct-horse-battery")
    second = signup(client, "secondlink", "correct-horse-battery")

    db = SessionLocal()
    try:
        one = db.scalar(select(models.User).where(models.User.username == "firstlink"))
        two = db.scalar(select(models.User).where(models.User.username == "secondlink"))
        resolve_user(
            db,
            "github",
            {
                "id": "shared-gh",
                "email": "first@example.com",
                "email_verified": True,
                "name": "First",
                "avatar": "",
            },
            link_user_id=one.id,
        )

        try:
            resolve_user(
                db,
                "github",
                {
                    "id": "shared-gh",
                    "email": "second@example.com",
                    "email_verified": True,
                    "name": "Second",
                    "avatar": "",
                },
                link_user_id=two.id,
            )
        except OAuthError as exc:
            assert exc.code == "already_linked"
        else:
            raise AssertionError("provider account should not be linkable twice")
    finally:
        db.close()

    assert first.status_code == 200
    assert second.status_code == 200
