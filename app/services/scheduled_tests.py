"""Read-only Google Classroom sources → suggested quiz for scheduled tests.

No Drive/roster write scopes are used here. Sources are reduced to titles,
descriptions and attachment metadata so students can see and delete exactly
what was imported.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.tools import clean_text, split_sentences

MIN_WORDS = 35
MAX_SOURCE_CHARS = 60_000
STOPWORDS = {
    "about", "after", "again", "against", "because", "before", "being", "between",
    "could", "during", "every", "first", "from", "have", "into", "more", "other",
    "should", "some", "such", "than", "that", "their", "there", "these", "they",
    "this", "those", "through", "under", "using", "very", "what", "when", "where",
    "which", "while", "with", "would", "your", "there", "which",
}


def _parse_time(value: Any) -> datetime | None:
    text = str(value or "").strip().replace("Z", "+00:00")
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _due_time(item: dict) -> datetime | None:
    date_part = item.get("dueDate") if isinstance(item.get("dueDate"), dict) else None
    if not date_part:
        return None
    try:
        year = int(date_part.get("year"))
        month = int(date_part.get("month"))
        day = int(date_part.get("day"))
    except (TypeError, ValueError):
        return None
    time_part = item.get("dueTime") if isinstance(item.get("dueTime"), dict) else {}
    try:
        hour = int(time_part.get("hours") or 0)
        minute = int(time_part.get("minutes") or 0)
    except (TypeError, ValueError):
        hour = minute = 0
    try:
        return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)
    except ValueError:
        return None


def _source_text(title: str, description: str, attachments: list[dict]) -> str:
    bits = [title, description]
    for att in attachments:
        if att.get("title"):
            bits.append(str(att["title"]))
    return clean_text("\n".join(part for part in bits if part))


def collect_sources(
    coursework: list[dict],
    materials: list[dict],
    weeks: int,
    *,
    now: datetime | None = None,
) -> list[dict]:
    """Build bounded source records for the last ``weeks`` weeks."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    weeks = max(1, min(12, int(weeks or 4)))
    since = current - timedelta(weeks=weeks)
    until = current + timedelta(weeks=1)

    out: list[dict] = []
    for kind, rows in (("coursework", coursework), ("material", materials)):
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            stamp = (
                _due_time(row)
                or _parse_time(row.get("updateTime"))
                or _parse_time(row.get("creationTime"))
            )
            # Keep undated items; filter dated items to the lookback window
            # (with a small forward allowance for work due this week).
            if stamp is not None and not (since <= stamp <= until):
                continue
            attachments = row.get("attachments") if isinstance(row.get("attachments"), list) else []
            title = str(row.get("title") or "").strip()[:300] or "Untitled Classroom item"
            description = str(row.get("description") or "").strip()[:8_000]
            text = _source_text(title, description, attachments)[:MAX_SOURCE_CHARS]
            words = re.findall(r"[A-Za-z0-9'’-]+", text)
            out.append(
                {
                    "type": kind,
                    "id": str(row.get("id") or "")[:160],
                    "title": title,
                    "description": description,
                    "link": str(row.get("alternateLink") or "")[:2_000],
                    "dueAt": stamp.isoformat() if stamp else None,
                    "attachments": [
                        {
                            "kind": str(a.get("kind") or ""),
                            "title": str(a.get("title") or "")[:300],
                            "url": str(a.get("url") or "")[:2_000],
                        }
                        for a in attachments
                        if isinstance(a, dict)
                    ],
                    "excerpt": text[:600],
                    "text": text,
                    "words": len(words),
                }
            )
    out.sort(key=lambda item: item.get("dueAt") or "", reverse=True)
    return out[:60]


def source_summary(sources: list[dict]) -> list[dict]:
    return [
        {
            "type": item.get("type") or "coursework",
            "id": item.get("id") or "",
            "title": item.get("title") or "Untitled",
            "link": item.get("link") or "",
            "dueAt": item.get("dueAt"),
            "words": int(item.get("words") or 0),
            "attachments": item.get("attachments") or [],
        }
        for item in sources
    ]


def total_words(sources: list[dict]) -> int:
    return sum(int(item.get("words") or 0) for item in sources)


def insufficient_reason(sources: list[dict]) -> str:
    if not sources:
        return "No coursework or materials were found in that window. Try a longer week range or add detail to your Google Classroom items."
    words = total_words(sources)
    if words < MIN_WORDS:
        return (
            f"Not enough content yet: only {words} words were found across {len(sources)} item(s). "
            "Add descriptions or notes to your Classroom coursework/materials, then build again."
        )
    return ""


def combined_text(sources: list[dict], limit: int = 12_000) -> str:
    parts: list[str] = []
    for item in sources:
        text = str(item.get("text") or "").strip()
        if text:
            parts.append(f"[{item.get('type')}: {item.get('title')}]\n{text}")
    return "\n\n".join(parts)[:limit]


def _keywords(text: str, limit: int = 12) -> list[str]:
    counts: dict[str, int] = {}
    for word in re.findall(r"[A-Za-z][A-Za-z'’-]{4,}", text):
        key = word.lower().strip("'-")
        if key in STOPWORDS:
            continue
        counts[word] = counts.get(word, 0) + 1
    return [w for w, _ in sorted(counts.items(), key=lambda pair: (-pair[1], -len(pair[0])))[:limit]]


def local_questions(sources: list[dict], count: int = 6) -> list[dict]:
    """Deterministic fill/choice questions from Classroom titles and text."""
    text = combined_text(sources)
    sentences = [s.strip() for s in split_sentences(text) if len(s.split()) >= 5]
    if not sentences:
        sentences = [str(item.get("title") or "") for item in sources if item.get("title")]
    sentences = [s for s in sentences if len(s.split()) >= 4]
    terms = _keywords(text, limit=30)
    if not terms:
        terms = [str(item.get("title") or "Classroom") for item in sources]
    questions: list[dict] = []
    n = max(1, min(10, int(count or 6)))
    for idx in range(min(n, max(1, len(sentences)))):
        sentence = sentences[idx % len(sentences)][:400]
        words = re.findall(r"[A-Za-z][A-Za-z'’-]{3,}", sentence)
        answer = ""
        for word in sorted(words, key=len, reverse=True):
            if word.lower() not in STOPWORDS and len(word) >= 5:
                answer = word
                break
        if not answer and words:
            answer = words[-1]
        if not answer:
            continue
        prompt = re.sub(rf"\b{re.escape(answer)}\b", "_____", sentence, count=1)
        distractors = [t for t in terms if t.lower() != answer.lower()][:6]
        options = [answer]
        for d in distractors:
            if d not in options:
                options.append(d)
            if len(options) >= 4:
                break
        while len(options) < 4:
            options.append(["None of these", "Not enough information", "All of these"][len(options) - 1])
        questions.append(
            {
                "q": f"Fill in the blank: {prompt}",
                "options": options,
                "correct": 0,
                "explanation": sentence,
                "type": "mcq",
                "image": "",
            }
        )
    return questions


def quiz_prompt(sources: list[dict], count: int = 6) -> str:
    text = combined_text(sources)
    return f"""Create {count} study questions for a student from ONLY the Google Classroom material below.

Return ONLY a JSON array. Each item:
{{"q":"question","options":["A","B","C","D"],"correct":0,"explanation":"why","type":"mcq"}}

Rules:
- Use only facts present in the material.
- Mix recall and understanding; avoid trick questions.
- Exactly 4 options for mcq; vary the correct index.
- Explanations must quote or paraphrase the source.
- If the material is too thin for {count} solid questions, return fewer (never invent facts).

MATERIAL:
{text}
"""


def parse_quiz(raw: str, sources: list[dict], count: int = 6) -> list[dict]:
    """Parse AI JSON questions; fall back to local questions if malformed."""
    from app.services.ai import parse_questions

    parsed = parse_questions(raw)
    if parsed:
        return parsed[:count]
    return local_questions(sources, count)
