"""AuTron Academy Architect: generate a course outline, then expand lessons.

Two AI steps with full local fallbacks, so the tool works with no API key:

* **Outline** — turn a short brief into modules and lessons.
* **Lesson** — expand one lesson into content, key terms, and a short quiz.

Everything is normalised to a strict shape before it leaves the service, so the
API and the front end can rely on it.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from typing import Any

from app.services.tools import _STOPWORDS, clean_text, split_sentences

log = logging.getLogger("quizforge.academy")

MAX_MODULES = 40
MAX_LESSONS = 40
MAX_OBJECTIVES = 12
MAX_TITLE = 200
MAX_SUMMARY = 600
MAX_CONTENT = 20_000

LEVELS = ("beginner", "intermediate", "advanced")
LEVEL_LABELS = {"beginner": "Beginner", "intermediate": "Intermediate", "advanced": "Advanced"}


# ─────────────────────────── normalising ───────────────────────────


def _clean_list(value: Any, limit: int, max_len: int) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = re.sub(r"\s+", " ", str(item or "")).strip()
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append(text[:max_len])
        if len(out) >= limit:
            break
    return out


def _clean_terms(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    terms: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        term = re.sub(r"\s+", " ", str(item.get("term") or "")).strip()[:80]
        if not term or term.lower() in seen:
            continue
        seen.add(term.lower())
        definition = re.sub(r"\s+", " ", str(item.get("definition") or "")).strip()[:400]
        terms.append({"term": term, "definition": definition})
        if len(terms) >= 30:
            break
    return terms


def _clean_quiz(value: Any) -> list[dict[str, Any]]:
    """Keep only well-formed questions that match the app's quiz shape."""
    if not isinstance(value, list):
        return []
    out: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        prompt = re.sub(r"\s+", " ", str(item.get("q") or item.get("question") or "")).strip()[:500]
        if not prompt:
            continue
        qtype = str(item.get("type") or "mcq").strip().lower()
        options = [re.sub(r"\s+", " ", str(opt or "")).strip()[:200] for opt in (item.get("options") or [])]
        options = [opt for opt in options if opt]
        explanation = re.sub(r"\s+", " ", str(item.get("explanation") or "")).strip()[:400]

        if qtype not in {"mcq", "tf", "fill", "multiselect"}:
            qtype = "mcq"
        if qtype == "tf":
            options = ["True", "False"]
        if qtype in {"mcq", "tf"}:
            if len(options) < 2:
                continue
            try:
                correct = int(item.get("correct", 0))
            except (TypeError, ValueError):
                correct = 0
            correct = max(0, min(len(options) - 1, correct))
        elif qtype == "multiselect":
            if len(options) < 2:
                continue
            raw = item.get("correct")
            if isinstance(raw, list):
                picked = [str(int(x)) for x in raw if str(x).isdigit()]
            else:
                picked = [p.strip() for p in str(raw or "").split(",") if p.strip().isdigit()]
            picked = sorted({p for p in picked if 0 <= int(p) < len(options)})
            if not picked:
                continue
            correct = ",".join(picked)
        else:  # fill
            answer = str(item.get("correct") or "").strip()[:200]
            if not answer:
                continue
            correct = answer
        out.append({
            "q": prompt,
            "options": options if qtype != "fill" else [],
            "correct": correct,
            "type": qtype,
            "explanation": explanation,
        })
        if len(out) >= 20:
            break
    return out


def normalize_lesson(raw: Any, module_index: int, lesson_index: int) -> dict | None:
    if not isinstance(raw, dict):
        return None
    title = re.sub(r"\s+", " ", str(raw.get("title") or "")).strip()[:MAX_TITLE]
    if not title:
        return None
    lid = re.sub(r"[^A-Za-z0-9_-]", "", str(raw.get("id") or ""))[:40]
    if not lid:
        lid = f"m{module_index + 1}l{lesson_index + 1}"
    try:
        minutes = int(raw.get("minutes") or 20)
    except (TypeError, ValueError):
        minutes = 20
    return {
        "id": lid,
        "title": title,
        "summary": re.sub(r"\s+", " ", str(raw.get("summary") or "")).strip()[:MAX_SUMMARY],
        "objectives": _clean_list(raw.get("objectives") or raw.get("goals"), MAX_OBJECTIVES, 300),
        "content": clean_text(str(raw.get("content") or ""))[:MAX_CONTENT],
        "keyTerms": _clean_terms(raw.get("keyTerms") or raw.get("terms")),
        "quiz": _clean_quiz(raw.get("quiz") or raw.get("questions")),
        "minutes": max(1, min(600, minutes)),
    }


def normalize_modules(raw: Any) -> list[dict]:
    if not isinstance(raw, list):
        return []
    modules: list[dict] = []
    used_ids: set[str] = set()
    for mi, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        title = re.sub(r"\s+", " ", str(item.get("title") or "")).strip()[:MAX_TITLE]
        if not title:
            continue
        mid = re.sub(r"[^A-Za-z0-9_-]", "", str(item.get("id") or ""))[:40] or f"m{mi + 1}"
        lessons: list[dict] = []
        for li, lesson in enumerate(item.get("lessons") or []):
            parsed = normalize_lesson(lesson, mi, li)
            if parsed:
                base = parsed["id"]
                lid = base
                suffix = 2
                while lid in used_ids:
                    lid = f"{base}-{suffix}"
                    suffix += 1
                parsed["id"] = lid
                used_ids.add(lid)
                lessons.append(parsed)
            if len(lessons) >= MAX_LESSONS:
                break
        modules.append({
            "id": mid,
            "title": title,
            "summary": re.sub(r"\s+", " ", str(item.get("summary") or "")).strip()[:MAX_SUMMARY],
            "lessons": lessons,
        })
        if len(modules) >= MAX_MODULES:
            break
    return modules


def normalize_course(raw: Any, fallback_level: str = "beginner") -> dict | None:
    if not isinstance(raw, dict):
        return None
    title = re.sub(r"\s+", " ", str(raw.get("title") or "")).strip()[:MAX_TITLE]
    modules = normalize_modules(raw.get("modules"))
    if not title or not modules:
        return None
    level = str(raw.get("level") or fallback_level).strip().lower()
    if level not in LEVELS:
        level = fallback_level if fallback_level in LEVELS else "beginner"
    return {
        "title": title,
        "description": re.sub(r"\s+", " ", str(raw.get("description") or "")).strip()[:MAX_SUMMARY * 4],
        "level": level,
        "category": re.sub(r"\s+", " ", str(raw.get("category") or "")).strip()[:60],
        "tags": _clean_list(raw.get("tags"), 24, 40),
        "modules": modules,
        "provider": None,
    }


def normalize_lesson_result(raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return None
    content = clean_text(str(raw.get("content") or ""))[:MAX_CONTENT]
    if not content:
        return None
    return {
        "content": content,
        "keyTerms": _clean_terms(raw.get("keyTerms") or raw.get("terms")),
        "quiz": _clean_quiz(raw.get("quiz") or raw.get("questions")),
        "practice": _clean_list(raw.get("practice") or raw.get("exercises"), 8, 300),
        "provider": None,
    }


# ─────────────────────────── prompts ───────────────────────────


def generate_prompt(brief: str, level: str, module_count: int, lessons: int, category: str) -> str:
    cat = f"\nSubject area: {category}" if category.strip() else ""
    return f"""Design a course outline.{cat}

Learner level: {level}
Requested by the author: {brief}
Target shape: about {module_count} modules, about {lessons} lessons per module.

Return ONLY valid JSON:
{{"title":"the course title",
  "description":"2-3 sentences on who it is for and what they will be able to do",
  "level":"beginner|intermediate|advanced",
  "category":"one or two words",
  "tags":["3-6 short tags"],
  "modules":[
    {{"title":"module title",
      "summary":"one sentence",
      "lessons":[
        {{"title":"lesson title",
          "summary":"one sentence",
          "objectives":["what the learner can do after this lesson"],
          "minutes":20}}
      ]}}
  ]}}

Rules:
- Progress logically from foundations to application. Do not repeat a lesson.
- Titles must be specific to the subject, never generic placeholders like "Lesson 1".
- 2-4 objectives per lesson, each starting with a verb.
- Do not include lesson body text here; that is generated later.
- No markdown fences outside the JSON.
"""


def lesson_prompt(title: str, course_title: str, level: str, objectives: list[str]) -> str:
    goals = "\n".join(f"- {g}" for g in objectives) or "- (none given — infer sensible ones)"
    course = f'Part of the course "{course_title}".' if course_title.strip() else ""
    return f"""Write the teaching body for one lesson. {course}

Lesson title: {title}
Learner level: {level}
Learning objectives:
{goals}

Return ONLY valid JSON:
{{"content":"the lesson body in plain text with short '## Section' headings and '- ' bullet lists",
  "keyTerms":[{{"term":"a term","definition":"one clear sentence"}}],
  "quiz":[{{"q":"a question","options":["four choices for mcq"],"correct":0,"type":"mcq","explanation":"why"}}],
  "practice":["one short active exercise the learner does now"]}}

Rules:
- content must directly teach the objectives. Use worked examples. No invented citations or links.
- 3-8 key terms. 3-5 quiz questions (mix of mcq, tf, and fill; correct is an index for mcq/tf, the answer text for fill).
- Keep it accurate and free of filler. No markdown fences outside the JSON.
"""


# ─────────────────────────── local fallbacks ───────────────────────────


def _subject_phrase(brief: str) -> str:
    text = re.sub(r"\s+", " ", brief).strip().rstrip(".")
    if not text:
        return "this subject"
    sentences = split_sentences(text)
    phrase = (sentences[0] if sentences else text)[:120].strip()
    phrase = re.sub(r"^(?:a|an|the)\s+", "", phrase, flags=re.IGNORECASE)
    phrase = re.sub(r"^(?:course|class|lesson|module)s?\s+(?:on|about|for|in)\s+", "", phrase, flags=re.IGNORECASE)
    return phrase or "this subject"


def _title_case(value: str) -> str:
    small = {"a", "an", "the", "of", "and", "or", "for", "to", "in", "on", "with", "at", "by"}
    words = re.split(r"(\s+)", value.strip())
    out: list[str] = []
    index = 0
    for word in words:
        if not word.strip():
            out.append(word)
            continue
        low = word.lower()
        if index > 0 and low in small:
            out.append(low)
        else:
            out.append(word[:1].upper() + word[1:])
        index += 1
    return "".join(out)


_MODULE_TEMPLATES = (
    ("Foundations of {subject}", "The vocabulary and mental model you need before anything else."),
    ("Core concepts", "The ideas that everything later builds on."),
    ("Applying {subject}", "Turn the concepts into working practice."),
    ("Common problems and fixes", "Where learners usually get stuck, and how to get unstuck."),
    ("Going deeper", "The parts that separate a pass from a strong result."),
    ("Practice and assessment", "Bring it together and check what stuck."),
)

_LESSON_TEMPLATES = (
    "What {subject} is really about",
    "Key terms in plain language",
    "A worked example",
    "Your turn: guided practice",
    "Common mistakes to avoid",
    "Check your understanding",
)


def local_course(brief: str, level: str, module_count: int, lessons: int, category: str = "") -> dict:
    """Deterministic starter outline built from the brief."""
    subject = _subject_phrase(brief)
    subject_title = _title_case(subject)
    level = level if level in LEVELS else "beginner"
    module_count = max(1, min(12, module_count))
    lessons = max(1, min(10, lessons))

    goals = split_sentences(clean_text(brief))
    modules: list[dict] = []
    for mi in range(module_count):
        template, summary = _MODULE_TEMPLATES[mi % len(_MODULE_TEMPLATES)]
        title = template.replace("{subject}", subject_title)
        lesson_rows: list[dict] = []
        for li in range(lessons):
            lesson_title = _LESSON_TEMPLATES[li % len(_LESSON_TEMPLATES)].replace("{subject}", subject_title)
            objective = goals[(mi * lessons + li) % len(goals)].strip() if goals else f"Explain {subject} in your own words"
            if not objective.endswith("."):
                objective = objective + "."
            lesson_rows.append({
                "id": f"m{mi + 1}l{li + 1}",
                "title": f"{lesson_title}" if li == 0 else f"{lesson_title} ({mi + 1}.{li + 1})",
                "summary": f"{LEVEL_LABELS[level]} · about {15 + li * 5} minutes",
                "objectives": [objective, f"Practise using {subject} without help."],
                "content": "",
                "keyTerms": [],
                "quiz": [],
                "minutes": 15 + li * 5,
            })
        modules.append({
            "id": f"m{mi + 1}",
            "title": title,
            "summary": summary,
            "lessons": lesson_rows,
        })

    return {
        "title": f"{subject_title}: a {LEVEL_LABELS[level].lower()} course",
        "description": (
            f"A {LEVEL_LABELS[level].lower()}-level course on {subject}. "
            "Built locally from your brief — edit any module or lesson before publishing."
        ),
        "level": level,
        "category": category.strip()[:60] or _title_case(subject.split()[0]) if subject else category,
        "tags": [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]{3,}", subject)][:5],
        "modules": modules,
        "provider": "local",
    }


def _keywords(text: str, limit: int) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z'-]{4,}", text)
    proper = re.findall(r"\b[A-Z][a-z]{3,}(?:\s+[A-Z][a-z]{3,})?\b", text)
    counts: Counter[str] = Counter(w.lower() for w in words if w.lower() not in _STOPWORDS)
    ordered = [w for w, _ in counts.most_common(limit)]
    for phrase in proper:
        low = phrase.lower()
        if low not in ordered and low not in _STOPWORDS and len(ordered) < limit:
            ordered.append(low)
    return ordered[:limit]


def local_lesson(title: str, course_title: str, level: str, objectives: list[str]) -> dict:
    """Deterministic lesson body built from the title and objectives."""
    goals = [g.strip().rstrip(".") for g in objectives if str(g).strip()]
    if not goals:
        goals = [f"Explain the main idea of {title}", f"Apply what {title} covers"]

    lines = [f"## Why this lesson matters", "", f"{title} is a working part of {course_title or 'this course'}. "
             f"By the end you should be able to:{''}"]
    lines += [f"- {goal}." for goal in goals]
    lines += ["", "## The ideas in plain language", ""]
    for goal in goals:
        lines.append(f"- **{goal}.** Say it once in your own words, then find one example where it is true.")
    lines += ["", "## A worked example", "",
              f"Take the first objective — “{goals[0]}”. Write it as a question, answer it in one sentence, "
              "then add the smallest example you can think of. If you cannot give an example, the idea is not "
              "yet yours; reread the objective.", "", "## Your turn", ""]
    lines += [f"{index + 1}. {goal} — write two sentences and one example." for index, goal in enumerate(goals)]
    lines += ["", "## Watch out", "",
              "- Memorising the wording is not the same as being able to use the idea.",
              "- Check every answer against the objective it is supposed to serve."]

    terms = _keywords(" ".join([title] + goals), 6)
    key_terms = [
        {"term": term, "definition": f"A term used in “{title}”. Define it in one sentence for your own notes."}
        for term in terms
    ]

    quiz: list[dict[str, Any]] = []
    for goal in goals[:3]:
        quiz.append({
            "q": f"True or false: after this lesson you should be able to {goal.lower()}.",
            "options": ["True", "False"],
            "correct": 0,
            "type": "tf",
            "explanation": "That is one of this lesson's stated objectives.",
        })
    quiz.append({
        "q": f"Which of these is the main aim of “{title}”?",
        "options": [goals[0][:120], "Memorise unrelated facts", "Skip the practice tasks", "Read only the summary"],
        "correct": 0,
        "type": "mcq",
        "explanation": "The lesson is built around its objectives.",
    })

    return {
        "content": "\n".join(lines)[:MAX_CONTENT],
        "keyTerms": key_terms,
        "quiz": quiz,
        "practice": [f"Write a one-paragraph summary of “{title}” without looking back."],
        "provider": "local",
    }


# ─────────────────────────── stats helpers ───────────────────────────


def lesson_ids(course_modules: Any) -> list[str]:
    ids: list[str] = []
    if not isinstance(course_modules, list):
        return ids
    for module in course_modules:
        if not isinstance(module, dict):
            continue
        for lesson in module.get("lessons") or []:
            if isinstance(lesson, dict) and lesson.get("id"):
                ids.append(str(lesson["id"]))
    return ids


def course_stats(modules: Any) -> dict:
    lesson_total = 0
    minutes = 0
    quiz_total = 0
    for module in modules or []:
        if not isinstance(module, dict):
            continue
        for lesson in module.get("lessons") or []:
            if not isinstance(lesson, dict):
                continue
            lesson_total += 1
            try:
                minutes += int(lesson.get("minutes") or 0)
            except (TypeError, ValueError):
                pass
            quiz_total += len(lesson.get("quiz") or [])
    return {
        "modules": len(modules or []),
        "lessons": lesson_total,
        "minutes": minutes,
        "questions": quiz_total,
        "hours": round(minutes / 60, 1) if minutes else 0,
    }


def progress_percent(modules: Any, completed: Any) -> int:
    total = lesson_ids(modules)
    if not total:
        return 0
    done = {str(x) for x in (completed or [])}
    hit = sum(1 for lid in total if lid in done)
    return int(round(hit / len(total) * 100))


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
