"""Survey & Questions: build a form, collect responses, analyse them.

The builder and the analyser are fully local and deterministic; an AI provider
is only used to *suggest* questions from a brief or to summarise free-text
answers. Nothing here needs an API key to work.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from typing import Any

from app.services.tools import _STOPWORDS, clean_text, split_sentences

log = logging.getLogger("quizforge.surveys")

QUESTION_TYPES = ("short", "long", "single", "multi", "rating", "yesno", "number")
TYPE_LABELS = {
    "short": "Short answer",
    "long": "Long answer",
    "single": "Single choice",
    "multi": "Multiple choice",
    "rating": "Rating scale",
    "yesno": "Yes / No",
    "number": "Number",
}

MAX_QUESTIONS = 100
MAX_OPTIONS = 40
MAX_ANSWER_CHARS = 8_000
YESNO_OPTIONS = ("Yes", "No")


# ─────────────────────────── normalising ───────────────────────────


def _clean_options(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = re.sub(r"\s+", " ", str(item or "")).strip()[:120]
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append(text)
        if len(out) >= MAX_OPTIONS:
            break
    return out


def normalize_question(raw: dict, index: int) -> dict | None:
    if not isinstance(raw, dict):
        return None
    prompt = re.sub(r"\s+", " ", str(raw.get("prompt") or "")).strip()[:500]
    if not prompt:
        return None
    qtype = str(raw.get("type") or "short").strip().lower()
    if qtype not in QUESTION_TYPES:
        qtype = "short"

    options = _clean_options(raw.get("options"))
    if qtype == "yesno":
        options = list(YESNO_OPTIONS)
    elif qtype in {"single", "multi"} and len(options) < 2:
        qtype = "short"
        options = []
    elif qtype not in {"single", "multi"}:
        options = []

    scale_min = _clamp_int(raw.get("scaleMin"), 1, 0, 100)
    scale_max = _clamp_int(raw.get("scaleMax"), 5, 1, 100)
    if scale_min >= scale_max:
        scale_min, scale_max = 1, 5

    qid = re.sub(r"[^A-Za-z0-9_-]", "", str(raw.get("id") or "")).strip()[:40]
    if not qid:
        qid = f"q{index + 1}"

    return {
        "id": qid,
        "type": qtype,
        "prompt": prompt,
        "options": options,
        "required": bool(raw.get("required")),
        "scaleMin": scale_min,
        "scaleMax": scale_max,
    }


def normalize_questions(raw: Any) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        question = normalize_question(item if isinstance(item, dict) else {}, index)
        if not question:
            continue
        if question["id"] in seen:
            question["id"] = f"q{index + 1}-{len(out)}"
        seen.add(question["id"])
        out.append(question)
        if len(out) >= MAX_QUESTIONS:
            break
    return out


def _clamp_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


# ─────────────────────────── answering ───────────────────────────


def clean_answers(questions: list[dict], answers: Any) -> tuple[dict[str, Any], list[str]]:
    """Validate a submission against the question list. Returns (clean, errors)."""
    if not isinstance(answers, dict):
        return {}, ["Answers must be an object."]
    clean: dict[str, Any] = {}
    errors: list[str] = []
    for question in questions:
        qid = question["id"]
        qtype = question["type"]
        value = answers.get(qid)
        empty = value is None or (isinstance(value, str) and not value.strip()) or (
            isinstance(value, list) and not value
        )
        if empty:
            if question.get("required"):
                errors.append(f"Question {qid} is required.")
            continue

        if qtype in {"short", "long"}:
            text = clean_text(str(value)).strip()[:MAX_ANSWER_CHARS]
            if not text:
                if question.get("required"):
                    errors.append(f"Question {qid} is required.")
                continue
            clean[qid] = text
        elif qtype in {"single", "yesno"}:
            text = str(value).strip()
            if text not in question["options"]:
                errors.append(f"Question {qid} has an invalid choice.")
                continue
            clean[qid] = text
        elif qtype == "multi":
            if not isinstance(value, list):
                errors.append(f"Question {qid} expects a list of choices.")
                continue
            picked = [str(item).strip() for item in value]
            picked = [item for item in picked if item in question["options"]]
            if not picked:
                errors.append(f"Question {qid} has no valid choices.")
                continue
            clean[qid] = picked[:MAX_OPTIONS]
        elif qtype == "rating":
            try:
                number = int(value)
            except (TypeError, ValueError):
                errors.append(f"Question {qid} expects a number.")
                continue
            if not (question["scaleMin"] <= number <= question["scaleMax"]):
                errors.append(f"Question {qid} is outside the scale.")
                continue
            clean[qid] = number
        elif qtype == "number":
            try:
                number = float(value)
            except (TypeError, ValueError):
                errors.append(f"Question {qid} expects a number.")
                continue
            clean[qid] = number
    return clean, errors


# ─────────────────────────── analysis ───────────────────────────


def aggregate(questions: list[dict], rows: list[dict]) -> dict[str, Any]:
    """Per-question statistics across all responses."""
    summary: list[dict[str, Any]] = []
    total = len(rows)
    for question in questions:
        qid = question["id"]
        qtype = question["type"]
        values = [row.get(qid) for row in rows]
        values = [v for v in values if v is not None and v != "" and v != []]
        entry: dict[str, Any] = {
            "id": qid,
            "type": qtype,
            "prompt": question["prompt"],
            "answered": len(values),
        }
        if qtype in {"single", "yesno", "multi"}:
            counter: Counter[str] = Counter()
            for value in values:
                if isinstance(value, list):
                    counter.update(value)
                else:
                    counter[str(value)] += 1
            options = question["options"] or [key for key, _ in counter.most_common()]
            entry["counts"] = [
                {"option": option, "count": counter.get(option, 0)} for option in options
            ]
            entry["top"] = counter.most_common(1)[0][0] if counter else None
        elif qtype in {"rating", "number"}:
            numbers = [float(v) for v in values]
            entry["average"] = round(sum(numbers) / len(numbers), 2) if numbers else None
            entry["min"] = min(numbers) if numbers else None
            entry["max"] = max(numbers) if numbers else None
            if qtype == "rating":
                dist = Counter(int(v) for v in numbers)
                entry["distribution"] = [
                    {"value": n, "count": dist.get(n, 0)}
                    for n in range(question["scaleMin"], question["scaleMax"] + 1)
                ]
        else:
            texts = [str(v) for v in values]
            entry["responses"] = texts[:100]
            entry["keywords"] = [word for word, _ in _keywords("\n".join(texts), 6)]
        summary.append(entry)
    return {"count": total, "questions": summary}


def _keywords(text: str, limit: int) -> list[tuple[str, int]]:
    words = re.findall(r"[A-Za-z][A-Za-z'-]{3,}", text.lower())
    counts = Counter(word for word in words if word not in _STOPWORDS)
    return counts.most_common(limit)


# ─────────────────────────── AI suggestion ───────────────────────────


def generate_prompt(brief: str, count: int, kinds: list[str]) -> str:
    wanted = ", ".join(kinds) if kinds else "a balanced mix of short answer, single choice, rating, and Yes/No"
    return f"""Design a survey.

Topic / brief: {brief}
Number of questions: {count}
Prefer these question types where sensible: {wanted}

Return ONLY valid JSON:
{{"title":"a short survey title",
  "description":"one sentence on what the survey is for",
  "questions":[
    {{"type":"short|long|single|multi|rating|yesno|number",
      "prompt":"the question",
      "options":["only for single or multi choice"],
      "required":true,
      "scaleMin":1,"scaleMax":5}}
  ]}}

Rules:
- Questions must be clear, unbiased, and non-overlapping.
- "single" and "multi" must include 2-6 options. "rating" needs scaleMin and scaleMax.
- Do not invent a title the brief does not support. No markdown fences outside the JSON.
"""


def parse_generated(raw: str, count: int) -> dict[str, Any] | None:
    data = _load_object(raw)
    if not data:
        return None
    questions = normalize_questions(data.get("questions"))
    if not questions:
        return None
    return {
        "title": re.sub(r"\s+", " ", str(data.get("title") or "")).strip()[:200],
        "description": re.sub(r"\s+", " ", str(data.get("description") or "")).strip()[:2_000],
        "questions": questions[:count],
        "provider": None,
    }


def local_generate(brief: str, count: int, kinds: list[str]) -> dict[str, Any]:
    """Deterministic fallback: a sensible starter survey from the brief."""
    topic = re.sub(r"\s+", " ", clean_text(brief)).strip()
    subject = _subject_phrase(topic)
    allowed = [k for k in kinds if k in QUESTION_TYPES] or list(QUESTION_TYPES)

    questions: list[dict] = [
        {"id": "q1", "type": "short", "prompt": f"What best describes your experience with {subject}?", "options": [], "required": False, "scaleMin": 1, "scaleMax": 5},
        {"id": "q2", "type": "rating", "prompt": f"How would you rate {subject} overall?", "options": [], "required": True, "scaleMin": 1, "scaleMax": 5},
        {"id": "q3", "type": "single", "prompt": f"How often do you use {subject}?", "options": ["Daily", "Weekly", "Monthly", "Rarely", "Never"], "required": True, "scaleMin": 1, "scaleMax": 5},
        {"id": "q4", "type": "multi", "prompt": "Which parts matter most to you?", "options": ["Clarity", "Speed", "Accuracy", "Cost", "Support"], "required": False, "scaleMin": 1, "scaleMax": 5},
        {"id": "q5", "type": "yesno", "prompt": f"Would you recommend {subject} to a friend?", "options": list(YESNO_OPTIONS), "required": True, "scaleMin": 1, "scaleMax": 5},
        {"id": "q6", "type": "long", "prompt": f"What one change would most improve {subject}?", "options": [], "required": False, "scaleMin": 1, "scaleMax": 5},
    ]
    if len(allowed) <= 5 and "rating" not in allowed:
        questions = [q for q in questions if q["type"] in allowed or q["type"] == "short"][:count]
    questions = normalize_questions(questions[:count]) or normalize_questions(questions)[:count]
    return {
        "title": f"{subject.title()} survey",
        "description": f"A short survey about {subject}.",
        "questions": questions,
        "provider": "local",
        "note": "AI was unavailable, so this is a ready-to-edit starter survey. Change any question you like.",
    }


def _subject_phrase(brief: str) -> str:
    text = re.sub(r"\s+", " ", brief).strip().rstrip(".")
    if not text:
        return "this topic"
    sentences = split_sentences(text)
    phrase = (sentences[0] if sentences else text)[:120].strip()
    phrase = re.sub(r"^(?:a|an|the)\s+", "", phrase, flags=re.IGNORECASE)
    return phrase or "this topic"


def summarize_prompt(question: str, texts: list[str]) -> str:
    joined = "\n".join(f"- {text[:600]}" for text in texts[:80])
    return f"""Summarise these free-text survey answers to the question "{question}".

ANSWERS:
{joined}

Return ONLY valid JSON:
{{"summary":"2-4 sentences capturing the themes",
  "themes":[{{"label":"short theme","count":3,"note":"one line"}}]}}

Rules:
- Base everything on the answers given. Never invent sentiment or numbers.
- No markdown fences outside the JSON.
"""


def parse_summary(raw: str) -> dict[str, Any] | None:
    data = _load_object(raw)
    if not data:
        return None
    summary = re.sub(r"\s+", " ", str(data.get("summary") or "")).strip()
    if not summary:
        return None
    themes: list[dict] = []
    for item in data.get("themes") or []:
        if not isinstance(item, dict):
            continue
        label = re.sub(r"\s+", " ", str(item.get("label") or "")).strip()[:80]
        if not label:
            continue
        themes.append({
            "label": label,
            "count": _clamp_int(item.get("count"), 0, 0, 10_000),
            "note": re.sub(r"\s+", " ", str(item.get("note") or "")).strip()[:200],
        })
        if len(themes) >= 6:
            break
    return {"summary": summary[:1_500], "themes": themes}


def local_summarize(question: str, texts: list[str]) -> dict[str, Any]:
    words = _keywords("\n".join(texts), 6)
    total = len(texts)
    if not total:
        summary = "There are no written answers to summarise yet."
    else:
        top = ", ".join(word for word, _ in words[:5]) or "no recurring terms"
        summary = (
            f"{total} written answer(s). The most frequent terms are: {top}. "
            "Read the responses below for the full picture."
        )
    return {
        "summary": summary,
        "themes": [{"label": word, "count": count, "note": "Recurring term"} for word, count in words[:6]],
        "provider": "local",
    }


# ─────────────────────────── shared helpers ───────────────────────────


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
