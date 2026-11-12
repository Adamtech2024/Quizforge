"""AuTron Mailings: draft emails, schedule them, and build weekly digests.

Like every other QuizForge tool this works with no AI provider configured. The
local path composes a clean, sendable message from a short brief, and the
digest path turns a list of items (quizzes, attempts, notes) into a readable
round-up. When an AI provider is available the same shape is produced from a
strict JSON contract.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.services.tools import clean_text

log = logging.getLogger("quizforge.mailings")

MAX_RECIPIENTS = 200
MAX_BODY_CHARS = 20_000
MAX_SUBJECT = 160

TONES = ("warm", "friendly", "formal", "encouraging", "concise", "apologetic", "urgent")
KINDS = ("email", "announcement", "invite", "reminder", "digest")

_EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


def parse_recipients(value: Any) -> list[str]:
    """Split a string or list on commas/semicolons/newlines and keep valid emails."""
    if isinstance(value, list):
        raw = [str(item or "") for item in value]
    else:
        raw = re.split(r"[,;\n]+", str(value or ""))
    seen: set[str] = set()
    out: list[str] = []
    for piece in raw:
        for email in re.split(r"[,;\s]+", piece):
            email = email.strip().strip("<>").lower()
            if not email or email in seen:
                continue
            if not _EMAIL_RE.match(email):
                continue
            seen.add(email)
            out.append(email[:255])
            if len(out) >= MAX_RECIPIENTS:
                return out
    return out


def first_sentence(text: str, limit: int = 90) -> str:
    body = re.sub(r"\s+", " ", text or "").strip()
    if not body:
        return ""
    match = re.split(r"(?<=[.!?])\s+", body)
    value = match[0] if match else body
    return value[:limit].strip()


def _signoff(tone: str) -> str:
    return {
        "warm": "Warm regards,",
        "friendly": "Talk soon,",
        "formal": "Kind regards,",
        "encouraging": "You've got this,",
        "concise": "Thanks,",
        "apologetic": "With thanks for your patience,",
        "urgent": "Thank you,",
    }.get(tone, "Best,")


def _greeting(tone: str, audience: str) -> str:
    who = (audience or "everyone").strip()
    if tone == "formal":
        return f"Dear {who},"
    return f"Hi {who},"


# ─────────────────────────── drafting ───────────────────────────


def draft_prompt(brief: str, tone: str, audience: str, kind: str, subject: str) -> str:
    subject_line = f'\nPreferred subject (use it unless it is clearly wrong): "{subject}"' if subject.strip() else ""
    return f"""Write a {kind} email.

Tone: {tone}
Audience: {audience}{subject_line}

BRIEF (what the message must say):
{brief}

Return ONLY valid JSON:
{{"subject":"a short, specific subject line",
  "body":"the full message body, using \\n for line breaks",
  "tips":["an optional short note about what to double-check before sending"]}}

Rules:
- Write for the stated audience and tone. Be clear, human, and concise.
- Use a greeting and a sign-off. Do not invent facts, dates, links, or names that are not in the brief.
- Plain text only — no markdown headings, no HTML.
- No markdown fences outside the JSON.
"""


def parse_draft(raw: str) -> dict[str, Any] | None:
    data = _load_object(raw)
    if not data:
        return None
    subject = re.sub(r"\s+", " ", str(data.get("subject") or "")).strip()[:MAX_SUBJECT]
    body = clean_text(str(data.get("body") or "")).strip()[:MAX_BODY_CHARS]
    if not body:
        return None
    return {
        "subject": subject or "A message from your study group",
        "body": body,
        "tips": _clean_list(data.get("tips"), 4, 200),
        "provider": None,
    }


def local_draft(brief: str, tone: str, audience: str, kind: str, subject: str) -> dict[str, Any]:
    """Deterministic fallback: a tidy message assembled from the brief."""
    brief_text = clean_text(brief).strip()
    lines = [line.strip() for line in brief_text.split("\n") if line.strip()]
    heading = subject.strip() or first_sentence(brief_text, 80) or f"{kind.title()} from QuizForge"

    paragraphs: list[str] = []
    if lines:
        paragraphs.append(lines[0])
        rest = lines[1:]
        for line in rest:
            if re.match(r"^[-*•\d]", line):
                paragraphs.append("• " + line.lstrip("-*•0123456789. ").strip())
            else:
                paragraphs.append(line)

    opener = {
        "invite": "You're invited to join us.",
        "announcement": "A quick update for you.",
        "reminder": "Just a friendly reminder.",
        "digest": "Here is your round-up.",
    }.get(kind, "")
    if opener and opener not in brief_text:
        paragraphs.insert(0, opener)

    body = "\n\n".join(p for p in paragraphs if p)
    body = f"{_greeting(tone, audience)}\n\n{body}\n\n{_signoff(tone)}\nThe QuizForge Team"
    return {
        "subject": heading[:MAX_SUBJECT],
        "body": body[:MAX_BODY_CHARS],
        "tips": [
            "This draft was assembled locally from your brief. Review names, dates, and links before sending."
        ],
        "provider": "local",
    }


# ─────────────────────────── digest ───────────────────────────


def digest_prompt(period: str, audience: str, items: list[dict], note: str) -> str:
    bullets = _items_to_lines(items, 40)
    note_line = f"\nExtra context: {note.strip()[:600]}\n" if note.strip() else ""
    return f"""Write a short study digest for {audience} covering {period}.{note_line}

ITEMS (most recent first):
{bullets or "- (no items were recorded)"}

Return ONLY valid JSON:
{{"subject":"a short digest subject line",
  "body":"the digest body using \\n for line breaks",
  "highlights":["the 2-4 most useful take-aways"]}}

Rules:
- Summarise only what the items contain. Never invent activity that is not listed.
- Encouraging but not gushing. Plain text only, no HTML, no markdown fences.
"""


def parse_digest(raw: str) -> dict[str, Any] | None:
    data = _load_object(raw)
    if not data:
        return None
    subject = re.sub(r"\s+", " ", str(data.get("subject") or "")).strip()[:MAX_SUBJECT]
    body = clean_text(str(data.get("body") or "")).strip()[:MAX_BODY_CHARS]
    if not body:
        return None
    return {
        "subject": subject or "Your study digest",
        "body": body,
        "highlights": _clean_list(data.get("highlights"), 4, 200),
        "provider": None,
    }


def local_digest(
    period: str, audience: str, items: list[dict], note: str, owner_name: str = ""
) -> dict[str, Any]:
    lines = _items_to_lines(items, 30)
    who = owner_name.strip() or audience or "there"
    subject = f"Your study digest — {period}".strip()
    if not lines:
        body = (
            f"Hi {who},\n\n"
            f"Nothing was logged for {period} yet. A short session today — a quiz, a few flashcards — "
            "is enough to get the streak moving again.\n\n"
            "Best,\nThe QuizForge Team"
        )
        return {
            "subject": subject,
            "body": body,
            "highlights": ["No activity recorded for this period."],
            "provider": "local",
        }

    body_lines = [f"Hi {who},", "", f"Here is what {period} looked like:", ""]
    for line in lines:
        body_lines.append(f"• {line}")
    if note.strip():
        body_lines += ["", note.strip()]
    body_lines += ["", "Keep it going,", "The QuizForge Team"]
    highlights = [line.lstrip("• ").strip() for line in lines[:3]]
    return {
        "subject": subject[:MAX_SUBJECT],
        "body": "\n".join(body_lines)[:MAX_BODY_CHARS],
        "highlights": highlights,
        "provider": "local",
    }


def _items_to_lines(items: list[dict], limit: int) -> list[str]:
    lines: list[str] = []
    if not isinstance(items, list):
        return lines
    for item in items:
        if not isinstance(item, dict):
            continue
        value = str(item.get("text") or item.get("label") or "").strip()
        if not value:
            title = str(item.get("title") or "").strip()
            meta = str(item.get("meta") or "").strip()
            value = f"{title} — {meta}".strip(" —")
        value = re.sub(r"\s+", " ", value)
        if value:
            lines.append(value[:200])
        if len(lines) >= limit:
            break
    return lines


# ─────────────────────────── shared helpers ───────────────────────────


def plain_to_html(text: str) -> str:
    """A minimal, safe plain-text → HTML body (no raw HTML passes through)."""
    safe = (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", safe) if p.strip()]
    if not paragraphs:
        return ""
    return "\n".join(f'<p style="margin:0 0 14px">{p.replace(chr(10), "<br>")}</p>' for p in paragraphs)


def _clean_list(value: Any, limit: int, max_len: int) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        text = re.sub(r"\s+", " ", str(item or "")).strip()
        if text:
            out.append(text[:max_len])
        if len(out) >= limit:
            break
    return out


def _load_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return None
    try:
        data = json.loads(match.group())
    except Exception:
        return None
    return data if isinstance(data, dict) else None
