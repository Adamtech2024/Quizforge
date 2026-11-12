"""Media & language tools: OTranslator, Podcast, Lecture.

Every one of these tools must work with no AI provider configured, so each has
a deterministic local fallback:

* OTranslator falls back to a keyless, chunked machine-translation API.
* Podcast turns source sentences into a two-host script you can play for free.
* Lecture distils a transcript into notes, highlights, key terms, and questions.

When an AI provider is available the same data is produced from a strict JSON
contract, and the parsers are defensive: anything malformed is discarded rather
than shown.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from typing import Any

import httpx

from app.services.sources import USER_AGENT
from app.services.tools import _STOPWORDS, clean_text, split_sentences

log = logging.getLogger("quizforge.media")

MAX_TRANSLATE_CHARS = 30_000
MAX_SCRIPT_LINES = 80
MAX_HIGHLIGHTS = 8
MAX_TERMS = 8
MAX_QUESTIONS = 6


class TranslateUnavailable(RuntimeError):
    """Raised when the keyless fallback translator cannot be reached."""


# ─────────────────────────── languages ───────────────────────────

LANGUAGES: dict[str, str] = {
    "auto": "Auto-detect",
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "pt": "Portuguese",
    "nl": "Dutch",
    "sv": "Swedish",
    "no": "Norwegian",
    "da": "Danish",
    "fi": "Finnish",
    "pl": "Polish",
    "cs": "Czech",
    "ro": "Romanian",
    "hu": "Hungarian",
    "el": "Greek",
    "ru": "Russian",
    "uk": "Ukrainian",
    "tr": "Turkish",
    "ar": "Arabic",
    "he": "Hebrew",
    "fa": "Persian",
    "hi": "Hindi",
    "bn": "Bengali",
    "ur": "Urdu",
    "ta": "Tamil",
    "zh": "Chinese (Simplified)",
    "zh-TW": "Chinese (Traditional)",
    "ja": "Japanese",
    "ko": "Korean",
    "vi": "Vietnamese",
    "th": "Thai",
    "id": "Indonesian",
    "ms": "Malay",
    "sw": "Swahili",
    "yo": "Yoruba",
    "ig": "Igbo",
    "ha": "Hausa",
    "am": "Amharic",
    "af": "Afrikaans",
    "zu": "Zulu",
}

REGISTERS = ("neutral", "formal", "informal", "academic", "simple")


def language_name(code: str) -> str:
    return LANGUAGES.get(str(code or "").strip(), str(code or "").strip() or "the target language")


def resolve_language(code: str, default: str = "en", allow_auto: bool = True) -> str:
    """Clamp a language code to one we support."""
    value = str(code or "").strip()
    if allow_auto and value in {"auto", ""}:
        return "auto"
    if value in LANGUAGES and value != "auto":
        return value
    return default


# ─────────────────────────── OTranslator ───────────────────────────


def translate_prompt(text: str, source: str, target: str, register: str, glossary: str = "") -> str:
    source_label = "the detected language" if source == "auto" else language_name(source)
    glossary_line = f"\nGLOSSARY (use these exact renderings): {glossary.strip()[:1000]}\n" if glossary.strip() else ""
    return f"""Translate the TEXT from {source_label} into {language_name(target)}.

Register: {register}. Keep the same formatting, line breaks, and any markdown.{glossary_line}
TEXT:
{text}

Return ONLY valid JSON:
{{"translation":"the full translation",
  "notes":["short note about a tricky choice or idiom","..."],
  "terms":[{{"source":"word or phrase in the original","target":"its translation","note":"why"}}]}}

Rules:
- Translate meaning and tone, not word for word. Keep proper nouns, code, and numbers intact.
- Do not add commentary inside the translation; put it in notes instead.
- If a phrase has no clean equivalent, keep it and explain in notes.
- No markdown fences outside the JSON.
"""


def parse_translation(raw: str, text: str, source: str, target: str) -> dict[str, Any] | None:
    data = _load_object(raw)
    if not data:
        plain = clean_text(raw)
        if len(plain) < 2:
            return None
        data = {"translation": plain, "notes": [], "terms": []}
    translation = str(data.get("translation") or "").strip()
    if not translation:
        return None
    notes = _clean_list(data.get("notes"), 6, 240)
    terms = _clean_glossary(data.get("terms"))
    return {
        "translation": translation[:MAX_TRANSLATE_CHARS],
        "notes": notes,
        "terms": terms,
        "source": source,
        "target": target,
        "sourceText": text[:MAX_TRANSLATE_CHARS],
        "provider": None,
    }


MYMEMORY_URL = "https://api.mymemory.translated.net/get"
MAX_CHUNK = 450
MAX_CHUNKS = 24


def _chunk_text(text: str, limit: int = MAX_CHUNK) -> list[str]:
    """Split on paragraph, then sentence, then hard-wrap boundaries."""
    chunks: list[str] = []
    for paragraph in re.split(r"\n{2,}", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= limit:
            chunks.append(paragraph)
            continue
        buffer = ""
        for sentence in re.split(r"(?<=[.!?。！？])\s+", paragraph):
            piece = sentence.strip()
            while len(piece) > limit:
                if buffer:
                    chunks.append(buffer)
                    buffer = ""
                chunks.append(piece[:limit])
                piece = piece[limit:].lstrip()
            if not piece:
                continue
            if buffer and len(buffer) + len(piece) + 1 > limit:
                chunks.append(buffer)
                buffer = piece
            else:
                buffer = f"{buffer} {piece}".strip()
        if buffer:
            chunks.append(buffer)
    return chunks


async def mymemory_translate(text: str, source: str, target: str) -> str:
    """Keyless machine translation, chunked to respect the free API limits."""
    source_code = "Autodetect" if source in {"auto", ""} else source
    chunks = _chunk_text(clean_text(text))[:MAX_CHUNKS]
    if not chunks:
        raise TranslateUnavailable("There was nothing to translate.")
    translated: list[str] = []
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT}) as client:
        for chunk in chunks:
            try:
                response = await client.get(
                    MYMEMORY_URL,
                    params={"q": chunk, "langpair": f"{source_code}|{target}"},
                )
                response.raise_for_status()
                data = response.json()
            except Exception as exc:  # noqa: BLE001 - any transport error is a fallback miss
                raise TranslateUnavailable(str(exc)) from exc
            value = str(((data.get("responseData") or {}).get("translatedText")) or "").strip()
            if not value or "MYMEMORY WARNING" in value.upper() or value.upper().startswith("INVALID"):
                raise TranslateUnavailable("The keyless translator returned no usable translation.")
            translated.append(value)
    return "\n\n".join(translated)


def local_translation(
    text: str,
    source: str,
    target: str,
    translated: str = "",
    provider: str = "local",
) -> dict[str, Any]:
    """Result shape used when AI is unavailable."""
    return {
        "translation": translated or text,
        "notes": [],
        "terms": [],
        "source": source,
        "target": target,
        "sourceText": text,
        "provider": provider,
        "translated": bool(translated),
    }


# ─────────────────────────── Podcast ───────────────────────────

PODCAST_STYLES = ("conversation", "interview", "debate", "story")
PODCAST_LEVELS = ("simple", "standard", "advanced")

_HOST_OPENERS = (
    "Here's the key idea:",
    "Put simply:",
    "What stands out is that",
    "The important part is that",
    "Think of it this way:",
    "To build on that:",
)
_HOST_REPLIES = (
    "Right — and there's more to it:",
    "So here's where it goes next:",
    "Which means this follows:",
    "In other words:",
    "Building on that:",
    "That's why this matters:",
)


def normalize_hosts(hosts: list[str] | None) -> list[str]:
    names: list[str] = []
    for raw in hosts or []:
        name = re.sub(r"\s+", " ", str(raw or "")).strip()[:24]
        if name and name.lower() not in {existing.lower() for existing in names}:
            names.append(name)
    if len(names) < 2:
        names = [*names, *[name for name in ("Alex", "Sam") if name.lower() not in {n.lower() for n in names}]]
    return names[:2] or ["Alex", "Sam"]


def podcast_prompt(
    topic: str,
    text: str,
    hosts: list[str],
    minutes: int,
    style: str,
    level: str,
) -> str:
    material = text[:12000] if text else f"(No material supplied — speak from general knowledge about {topic}.)"
    first, second = hosts
    return f"""Write a {minutes}-minute two-host podcast episode.

TOPIC: {topic or '(infer from the material)'}
HOSTS: {first} and {second}
STYLE: {style}
LEVEL: {level} (pitch the vocabulary and pace accordingly)

MATERIAL:
{material}

Return ONLY valid JSON:
{{"title":"episode title",
  "summary":"one-sentence blurb",
  "lines":[{{"speaker":"{first}","text":"what they say"}},
           {{"speaker":"{second}","text":"what they say"}}],
  "key_points":["takeaway one","..."]}}

Rules:
- Only ever use the two host names above as speakers.
- Aim for roughly {minutes} minutes of speech (about {minutes * 150} words total).
- Open with a hook, weave the material into natural back-and-forth, and close with a recap.
- Never invent facts that are not in the material when material is supplied.
- Keep each line speakable in one breath (under 60 words).
- No markdown fences, no stage directions.
"""


def parse_podcast(
    raw: str,
    topic: str,
    hosts: list[str],
    style: str = "conversation",
) -> dict[str, Any] | None:
    data = _load_object(raw)
    if not data or not isinstance(data.get("lines"), list):
        return None
    names = {name.lower(): name for name in hosts}
    lines: list[dict[str, str]] = []
    for entry in data["lines"]:
        if not isinstance(entry, dict):
            continue
        speaker = str(entry.get("speaker") or "").strip()
        content = re.sub(r"\s+", " ", str(entry.get("text") or "")).strip()
        if not content:
            continue
        lines.append({"speaker": names.get(speaker.lower(), hosts[0]), "text": content[:600]})
        if len(lines) >= MAX_SCRIPT_LINES:
            break
    if len(lines) < 3:
        return None
    return {
        "title": str(data.get("title") or topic or "Untitled episode").strip()[:160],
        "summary": str(data.get("summary") or "").strip()[:400],
        "hosts": hosts,
        "lines": lines,
        "key_points": _clean_list(data.get("key_points"), 6, 240),
        "style": style,
        "seconds": estimate_seconds(lines),
        "provider": None,
    }


def local_podcast(
    topic: str,
    text: str,
    hosts: list[str],
    minutes: int = 5,
    style: str = "conversation",
) -> dict[str, Any]:
    """A playable two-host script built from the source, no AI needed."""
    text = clean_text(text)
    topic = topic.strip() or "today's topic"
    first, second = normalize_hosts(hosts)
    sentences = split_sentences(text)
    if not sentences and text:
        sentences = [re.sub(r"\s+", " ", text)[:280]]
    content = sentences[: max(6, min(18, minutes * 3))]

    lines: list[dict[str, str]] = [
        {"speaker": first, "text": f"Welcome back to the show. Today we are unpacking {topic}."},
        {"speaker": second, "text": "That's right — we'll take it one step at a time so it actually sticks."},
    ]
    for index, sentence in enumerate(content):
        speaker = first if index % 2 == 0 else second
        prefix = _HOST_OPENERS[index % len(_HOST_OPENERS)] if speaker == first else _HOST_REPLIES[index % len(_HOST_REPLIES)]
        lines.append({"speaker": speaker, "text": f"{prefix} {sentence}"[:600]})
    if not content:
        lines.append(
            {
                "speaker": second,
                "text": "We don't have material yet, so add some notes and we'll turn them into the episode.",
            }
        )
    lines.extend(
        [
            {"speaker": second, "text": "That's the big picture. Lock in the key points and you're set."},
            {"speaker": first, "text": "Thanks for listening — see you in the next episode."},
        ]
    )

    key_points = [line["text"] for line in lines[2:-2][:5]]
    return {
        "title": (topic[:120] if topic and topic != "today's topic" else "Study session"),
        "summary": f"A two-host {style} episode on {topic}.",
        "hosts": [first, second],
        "lines": lines[:MAX_SCRIPT_LINES],
        "key_points": key_points,
        "style": style,
        "seconds": estimate_seconds(lines),
        "provider": "local",
    }


def estimate_seconds(lines: list[dict[str, Any]]) -> int:
    words = sum(len(re.findall(r"\S+", str(line.get("text") or ""))) for line in lines)
    return max(20, round(words / 2.6))


def podcast_script(data: dict[str, Any]) -> str:
    """Plain-text script for export."""
    lines = [f"# {data.get('title') or 'Podcast episode'}", ""]
    if data.get("summary"):
        lines.extend([data["summary"], ""])
    for line in data.get("lines") or []:
        lines.append(f"{line.get('speaker')}: {line.get('text')}")
    points = data.get("key_points") or []
    if points:
        lines.extend(["", "## Key points"])
        lines.extend(f"- {point}" for point in points)
    return "\n".join(lines).strip() + "\n"


# ─────────────────────────── Lecture ───────────────────────────

LECTURE_STYLES = ("notes", "outline", "highlights", "study-guide")


def lecture_prompt(title: str, transcript: str, focus: str, style: str) -> str:
    focus_line = f"\nFOCUS: {focus.strip()[:200]}\n" if focus.strip() else ""
    return f"""Turn this lecture transcript into clean, structured study notes.

LECTURE TITLE: {title or '(untitled lecture)'}
STYLE: {style}{focus_line}
TRANSCRIPT:
{transcript[:20000]}

Return ONLY valid JSON:
{{"title":"a clear lecture title",
  "summary":"2-3 sentence overview",
  "notes":"markdown notes with headings and bullets",
  "highlights":["a verbatim or near-verbatim key sentence","..."],
  "terms":[{{"term":"key term","definition":"brief definition from the lecture"}}],
  "questions":["a recall question the notes should answer","..."]}}

Rules:
- Draw everything from the transcript; never invent facts, names, or numbers.
- The notes field is markdown: use `##` headings and `-` bullets, and keep them faithful.
- Highlights are the most examinable sentences, ideally close to the speaker's words.
- Give 4-8 terms and 4-6 questions.
- No markdown fences.
"""


def parse_lecture(raw: str, title: str, transcript: str) -> dict[str, Any] | None:
    data = _load_object(raw)
    if not data:
        return None
    notes = str(data.get("notes") or "").strip()
    highlights = _clean_list(data.get("highlights"), MAX_HIGHLIGHTS, 320)
    summary = str(data.get("summary") or "").strip()[:600]
    if len(notes) < 40 and not highlights:
        return None
    return {
        "title": str(data.get("title") or title or "Lecture").strip()[:160],
        "summary": summary,
        "notes": notes[:20000],
        "highlights": highlights,
        "terms": _clean_terms(data.get("terms")),
        "questions": _clean_list(data.get("questions"), MAX_QUESTIONS, 240),
        "word_count": len(re.findall(r"\S+", transcript)),
        "provider": None,
    }


def local_lecture(title: str, transcript: str, focus: str = "", style: str = "notes") -> dict[str, Any]:
    """Extractive notes that always work, so a lecture is never lost."""
    text = clean_text(transcript)
    sentences = split_sentences(text)
    if not sentences and text:
        sentences = [re.sub(r"\s+", " ", text)[:400]]

    frequencies = Counter(
        word
        for word in re.findall(r"[A-Za-z][A-Za-z'-]{3,}", text.lower())
        if word not in _STOPWORDS
    )
    scored: list[tuple[float, int, str]] = []
    for index, sentence in enumerate(sentences):
        words = [
            word
            for word in re.findall(r"[A-Za-z][A-Za-z'-]{3,}", sentence.lower())
            if word not in _STOPWORDS
        ]
        score = sum(frequencies[word] for word in words) / (len(words) ** 0.6 or 1)
        scored.append((score, index, sentence))
    ranked = sorted(scored, key=lambda row: row[0], reverse=True)
    highlights = [row[2] for row in ranked[:MAX_HIGHLIGHTS]]
    ordered = [row[2] for row in sorted(ranked[: max(8, len(sentences) // 2)], key=lambda row: row[1])]

    grouped: list[str] = []
    for start in range(0, len(ordered), 5):
        chunk = ordered[start : start + 5]
        if start == 0:
            heading = focus.strip() or "Main ideas"
        else:
            heading = "Points " + str(start + 1) + "–" + str(start + len(chunk))
        grouped.append(f"## {heading}")
        grouped.extend(f"- {sentence}" for sentence in chunk)
        grouped.append("")

    terms = _define_terms(text, sentences)
    questions = _questions_from(highlights, terms)
    summary_sentences = ordered[:3] or sentences[:3]
    return {
        "title": title.strip()[:160] or (summary_sentences[0][:80] if summary_sentences else "Lecture"),
        "summary": " ".join(summary_sentences).strip()[:600],
        "notes": "\n".join(grouped).strip(),
        "highlights": highlights,
        "terms": terms,
        "questions": questions,
        "word_count": len(re.findall(r"\S+", text)),
        "provider": "local",
        "style": style,
    }


def lecture_markdown(data: dict[str, Any]) -> str:
    lines = [f"# {data.get('title') or 'Lecture notes'}", ""]
    if data.get("summary"):
        lines.extend([data["summary"], ""])
    if data.get("notes"):
        lines.extend([data["notes"], ""])
    highlights = data.get("highlights") or []
    if highlights:
        lines.append("## Highlights")
        lines.extend(f"- {item}" for item in highlights)
        lines.append("")
    terms = data.get("terms") or []
    if terms:
        lines.append("## Key terms")
        lines.extend(f"- **{item.get('term')}** — {item.get('definition')}" for item in terms)
        lines.append("")
    questions = data.get("questions") or []
    if questions:
        lines.append("## Revision questions")
        lines.extend(f"- {item}" for item in questions)
        lines.append("")
    return "\n".join(lines).strip() + "\n"


# ─────────────────────────── shared helpers ───────────────────────────


_GENERIC_TERMS = {
    "every", "also", "such", "make", "makes", "made", "many", "much", "some",
    "another", "first", "second", "next", "often", "usually", "generally",
    "various", "different", "example", "examples", "thing", "things", "people",
    "person", "times", "ways", "way", "going", "goes", "gives", "given",
}


def _define_terms(text: str, sentences: list[str]) -> list[dict[str, str]]:
    counts = Counter(
        word
        for word in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", text.lower())
        if word not in _STOPWORDS and word not in _GENERIC_TERMS
    )
    # Prefer repeated and longer words: those are usually the examinable terms.
    ranked = sorted(
        counts.items(),
        key=lambda row: (row[1], len(row[0])),
        reverse=True,
    )
    terms: list[dict[str, str]] = []
    for word, count in ranked:
        if len(terms) >= MAX_TERMS:
            break
        if len(word) < 5 and count < 2:
            continue
        definition = ""
        for sentence in sentences:
            if re.search(r"\b" + re.escape(word), sentence.lower()):
                definition = sentence[:220]
                break
        if definition:
            terms.append({"term": word, "definition": definition})
    return terms


def _questions_from(highlights: list[str], terms: list[dict[str, str]]) -> list[str]:
    questions: list[str] = []
    for term in terms[:3]:
        questions.append(f'What does the lecture say about "{term["term"]}"?')
    for sentence in highlights[:4]:
        cleaned = re.sub(r"\s+", " ", sentence).strip().rstrip(".")
        if len(cleaned) >= 24:
            questions.append(f"Explain in your own words: {cleaned}.")
    return _clean_list(questions, MAX_QUESTIONS, 240)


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


def _clean_terms(value: Any) -> list[dict[str, str]]:
    """Lecture term rows: {term, definition}."""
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
        definition = re.sub(
            r"\s+", " ", str(item.get("definition") or item.get("note") or "")
        ).strip()[:300]
        terms.append({"term": term, "definition": definition})
        if len(terms) >= MAX_TERMS:
            break
    return terms


def _clean_glossary(value: Any) -> list[dict[str, str]]:
    """Translation term rows: {source, target, note}."""
    if not isinstance(value, list):
        return []
    rows: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        source = re.sub(r"\s+", " ", str(item.get("source") or "")).strip()[:120]
        target = re.sub(r"\s+", " ", str(item.get("target") or "")).strip()[:120]
        note = re.sub(r"\s+", " ", str(item.get("note") or "")).strip()[:240]
        if not source and not target:
            continue
        rows.append({"source": source, "target": target, "note": note})
        if len(rows) >= 12:
            break
    return rows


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
