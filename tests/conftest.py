"""Test configuration: isolate the app on an in-memory SQLite database."""

from __future__ import annotations

import os

os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["SESSION_SECRET"] = "test-session-secret-not-for-production"
os.environ["EMAIL_PROVIDER"] = "console"
os.environ["MIGRATE_ON_START"] = "false"
os.environ["COOKIE_SECURE"] = "false"
os.environ["AI_PROVIDER_ORDER"] = "openrouter,gemini,ollama"
os.environ["OPENROUTER_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["ADMIN_EMAILS"] = ""

import pytest
from fastapi.testclient import TestClient

from app.db import Base, engine
from app.main import app


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def clean_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return engine


def signup(
    client: TestClient,
    username: str = "alice",
    password: str = "correct-horse-battery",
    email: str | None = None,
    display_name: str | None = None,
):
    payload = {"username": username, "password": password}
    if email:
        payload["email"] = email
    if display_name:
        payload["displayName"] = display_name
    return client.post("/api/auth/signup", json=payload)


def auth_headers(response) -> dict[str, str]:
    token = response.json().get("token", "")
    return {"Authorization": f"Bearer {token}"} if token else {}
