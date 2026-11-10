"""Pydantic request models."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SignupIn(BaseModel):
    username: str = Field(min_length=2, max_length=30)
    password: str = Field(min_length=8, max_length=200)
    displayName: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=255)


class SigninIn(BaseModel):
    username: str
    password: str


class ForgotIn(BaseModel):
    email: str | None = None
    username: str | None = None


class ResetIn(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=200)


class UpdateProfileIn(BaseModel):
    displayName: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=255)
    avatarUrl: str | None = Field(default=None, max_length=500)
    bio: str | None = Field(default=None, max_length=1000)


class ChangePasswordIn(BaseModel):
    currentPassword: str
    newPassword: str = Field(min_length=8, max_length=200)


class DeleteAccountIn(BaseModel):
    password: str


class AIGenerateIn(BaseModel):
    sources: list[dict[str, Any]] = Field(default_factory=list)
    provider: str = "openrouter"
    autron_mode: str = "fast"
    count: int = Field(default=10, ge=1, le=50)
    difficulty: str = "Medium"
    type: str = "Mixed"
    focus: str = "Balanced"
    tone: str = "Neutral"
    personality: str = "Standard"


class ImportIn(BaseModel):
    url: str | None = None
    text: str | None = None
