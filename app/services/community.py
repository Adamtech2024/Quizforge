"""Community helpers: tags, poll options, media URLs, and derived badges."""

from __future__ import annotations

import re
import secrets
from typing import Any
from urllib.parse import urlparse

REASONS = ("spam", "abuse", "off-topic", "other")
ACTIONS = ("hide", "remove", "restore", "dismiss")
KINDS = ("text", "poll")


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(12)}"


def clean_text(value: Any, limit: int = 20_000) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    return text[:limit]


def clean_tags(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    out: list[str] = []
    for raw in values:
        tag = re.sub(r"[^a-z0-9_-]+", "-", str(raw or "").strip().lower().lstrip("#"))
        tag = tag.strip("-")[:24]
        if tag and tag not in out:
            out.append(tag)
        if len(out) >= 8:
            break
    return out


def clean_poll(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        option = re.sub(r"\s+", " ", str(raw or "")).strip()[:120]
        key = option.lower()
        if option and key not in seen:
            out.append(option)
            seen.add(key)
        if len(out) >= 6:
            break
    return out


def safe_media_url(value: Any) -> str:
    """Allow browser-loaded http(s) URLs only; never javascript: or data:."""
    text = str(value or "").strip()[:500]
    if not text:
        return ""
    try:
        parsed = urlparse(text)
        if parsed.scheme not in {"http", "https"}:
            return ""
        if not parsed.netloc or parsed.username or parsed.password:
            return ""
        return text
    except Exception:
        return ""


def badges(
    *,
    post_count: int,
    reply_count: int,
    likes_received: int,
    poll_count: int,
    is_admin: bool,
) -> list[dict]:
    out: list[dict] = []
    if post_count >= 1:
        out.append({"key": "first-post", "label": "First Post", "icon": "🎉"})
    if poll_count >= 3:
        out.append({"key": "pollster", "label": "Pollster", "icon": "📊"})
    if reply_count >= 10:
        out.append({"key": "helper", "label": "Helper", "icon": "🤝"})
    if reply_count >= 25:
        out.append({"key": "conversationalist", "label": "Conversationalist", "icon": "💬"})
    if likes_received >= 10:
        out.append({"key": "popular", "label": "Popular", "icon": "⭐"})
    if post_count >= 10:
        out.append({"key": "regular", "label": "Regular", "icon": "📚"})
    if is_admin:
        out.append({"key": "moderator", "label": "Moderator", "icon": "🛡️"})
    return out


def reason_label(reason: str) -> str:
    return {
        "spam": "Spam",
        "abuse": "Abuse or harassment",
        "off-topic": "Off-topic",
        "other": "Other",
    }.get(reason, "Other")
