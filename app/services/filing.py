"""AuTron Filing Sorter.

Sort notes, files, and quizzes into folders and tags. The local classifier is a
weighted keyword match against a subject taxonomy, so filing works instantly
and offline; an AI pass improves the folder names and tags when a provider is
configured. Nothing is ever moved without the user confirming the plan.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

from app.services.tools import _STOPWORDS, clean_text

DEFAULT_FOLDER = "General"
MAX_TAGS = 5
MAX_FOLDERS = 12

# folder -> weighted keywords (title hits count double)
FOLDER_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Biology": (
        "biology", "cell", "cells", "dna", "rna", "gene", "genetics", "protein", "enzyme",
        "photosynthesis", "evolution", "organism", "bacteria", "virus", "mitosis", "meiosis",
        "ecosystem", "respiration", "neurone", "neuron", "tissue", "species",
    ),
    "Chemistry": (
        "chemistry", "atom", "atoms", "molecule", "reaction", "acid", "acids", "base", "bases",
        "alkali", "ion", "ions", "bond", "bonding", "mole", "moles", "periodic", "element",
        "compound", "oxidation", "electrolysis", "organic", "titration", "solution", "isotope",
        "catalyst", "ph",
    ),
    "Physics": (
        "physics", "force", "forces", "motion", "velocity", "acceleration", "energy", "momentum",
        "gravity", "electricity", "circuit", "voltage", "current", "resistance", "magnet",
        "magnetic", "wave", "waves", "optics", "refraction", "quantum", "thermodynamics", "friction",
    ),
    "Mathematics": (
        "maths", "math", "mathematics", "algebra", "calculus", "geometry", "trigonometry", "equation",
        "equations", "graph", "gradient", "probability", "statistics", "integral", "derivative",
        "matrix", "matrices", "vector", "vectors", "theorem", "fraction", "quadratic", "logarithm",
    ),
    "Computer Science": (
        "computer", "computing", "programming", "code", "coding", "algorithm", "software", "python",
        "javascript", "java", "database", "sql", "network", "networking", "binary", "logic", "recursion",
        "function", "variable", "array", "loop", "api", "hardware", "processor", "memory",
    ),
    "Engineering": (
        "engineering", "engineer", "mechanism", "structure", "structural", "material", "material",
        "mechanism", "gear", "torque", "load", "stress", "strain", "design", "manufacture", "turbine",
        "circuit", "robot", "robotics", "hydraulic",
    ),
    "Medicine & Health": (
        "medicine", "medical", "health", "disease", "diagnosis", "treatment", "symptom", "symptoms",
        "anatomy", "physiology", "patient", "clinical", "drug", "immune", "immunity", "vaccine",
        "surgery", "nursing", "pathology", "pharmacology",
    ),
    "Psychology": (
        "psychology", "psychological", "memory", "behaviour", "behavior", "conditioning", "cognitive",
        "freud", "piaget", "attachment", "therapy", "conformity", "obedience", "perception",
        "experiment", "milgram", "zimbardo", "schema",
    ),
    "History": (
        "history", "historical", "war", "treaty", "revolution", "empire", "dynasty", "medieval",
        "victorian", "roman", "greek", "colonial", "civilisation", "civilization", "century",
        "napoleon", "hitler", "cold", "tudor", "ancient",
    ),
    "Geography": (
        "geography", "climate", "weather", "erosion", "river", "rivers", "coast", "coastal", "volcano",
        "earthquake", "tectonic", "population", "urban", "migration", "ecosystem", "glacier", "desert",
        "rainforest", "sustainab",
    ),
    "Economics": (
        "economics", "economic", "inflation", "demand", "supply", "market", "gdp", "recession",
        "unemployment", "tax", "taxation", "fiscal", "monetary", "trade", "monopoly", "elasticity",
        "budget", "interest", "microeconomics", "macroeconomics",
    ),
    "Business": (
        "business", "marketing", "entrepreneur", "management", "stakeholder", "profit", "revenue",
        "brand", "customer", "startup", "strategy", "finance", "accounting", "cashflow", "operations",
        "human resources",
    ),
    "Law": (
        "law", "legal", "court", "statute", "tort", "contract", "criminal", "justice", "parliament",
        "legislation", "rights", "liability", "precedent", "jury", "sentencing", "liberty",
    ),
    "English & Literature": (
        "english", "literature", "poem", "poetry", "novel", "shakespeare", "macbeth", "metaphor",
        "simile", "essay", "narrative", "character", "theme", "drama", "prose", "language technique",
        "quotation", "sonnet",
    ),
    "Languages": (
        "french", "spanish", "german", "italian", "mandarin", "japanese", "vocabulary", "grammar",
        "conjugation", "translation", "verb", "noun", "adjective", "fluency", "pronunciation",
    ),
    "Art & Music": (
        "art", "artist", "painting", "sculpture", "music", "musical", "chord", "scale", "rhythm",
        "melody", "harmony", "composer", "orchestra", "colour", "composition", "portrait", "gallery",
    ),
    "Philosophy": (
        "philosophy", "ethics", "ethical", "morality", "moral", "metaphysics", "epistemology",
        "plato", "aristotle", "kant", "utilitarian", "existential", "logic", "argument", "fallacy",
    ),
    "Environment": (
        "environment", "environmental", "pollution", "recycling", "carbon", "emissions", "renewable",
        "sustainab", "biodiversity", "conservation", "greenhouse", "deforestation", "waste", "solar",
    ),
}

_ORDER = {name: index for index, name in enumerate([*FOLDER_KEYWORDS, DEFAULT_FOLDER])}
_CONFIDENCE = ("high", "medium", "low")
_MATCH_CACHE: dict[str, re.Pattern[str]] = {}


def _pattern(keyword: str) -> re.Pattern[str]:
    """Short keywords match whole words; longer ones match word prefixes."""
    cached = _MATCH_CACHE.get(keyword)
    if cached is not None:
        return cached
    base = keyword.rstrip("*")
    suffix = "" if len(base) >= 5 else r"\b"
    pattern = re.compile(r"\b" + re.escape(base) + suffix)
    _MATCH_CACHE[keyword] = pattern
    return pattern


def _hits(keywords: tuple[str, ...], haystack: str) -> list[str]:
    return [keyword for keyword in keywords if _pattern(keyword).search(haystack)]


def _keywords(text: str, limit: int = MAX_TAGS) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z'-]{3,}", str(text or "").lower())
    counts = Counter(word.strip("-'") for word in words if word not in _STOPWORDS)
    return [word for word, _ in counts.most_common(limit) if len(word) >= 4]


def _merge_tags(existing: Any, extra: list[str], limit: int = 8) -> list[str]:
    seen: set[str] = set()
    merged: list[str] = []
    for tag in [*(existing or []), *extra]:
        value = str(tag or "").strip()[:40]
        key = value.lower()
        if not value or key in seen:
            continue
        seen.add(key)
        merged.append(value)
    return merged[:limit]


def _reason(folder: str, score: int, matched: list[str]) -> str:
    if not matched or not score:
        return "No strong subject signals, so this stays in General."
    preview = ", ".join(matched[:4])
    return f"Matched {preview} — {score} points toward {folder}."


def classify(item: dict[str, Any]) -> dict[str, Any]:
    title = str(item.get("title") or "")
    text = str(item.get("text") or "")
    title_lower = title.lower()
    haystack = f"{title_lower}\n{text.lower()}"
    scores: dict[str, int] = {}
    matched: dict[str, list[str]] = {}
    for folder, keywords in FOLDER_KEYWORDS.items():
        hits = _hits(keywords, haystack)
        if not hits:
            continue
        score = sum(2 if _pattern(keyword).search(title_lower) else 1 for keyword in hits)
        scores[folder] = score
        matched[folder] = hits
    best = max(scores, key=lambda name: (scores[name], -_ORDER.get(name, 99))) if scores else DEFAULT_FOLDER
    best_score = scores.get(best, 0)
    confidence = "high" if best_score >= 4 else ("medium" if best_score >= 1 else "low")
    tags = _merge_tags(item.get("tags"), _keywords(f"{title} {text}"))
    return {
        "id": str(item.get("id")),
        "folder": best,
        "tags": tags,
        "reason": _reason(best, best_score, matched.get(best, [])),
        "confidence": confidence,
        "score": best_score,
    }


def local_filing(items: list[dict[str, Any]], mode: str = "both", folders: list[str] | None = None) -> dict[str, Any]:
    custom = [str(name).strip()[:60] for name in (folders or []) if str(name).strip()][:60]
    custom_set = set(custom)
    assignments: list[dict[str, Any]] = []
    for item in items:
        row = classify(item)
        existing = str(item.get("folder") or "").strip()
        # Respect folders the user created; recompute taxonomy folders.
        if existing and existing in custom_set:
            row["folder"] = existing
            row["reason"] = "Kept your existing folder."
            row["confidence"] = "high"
        assignments.append(row)
    order = {name: index for index, name in enumerate([*custom, *FOLDER_KEYWORDS, DEFAULT_FOLDER])}
    assignments.sort(key=lambda row: (order.get(row["folder"], 99), row["id"]))
    used = sorted({row["folder"] for row in assignments}, key=lambda name: order.get(name, 99))
    return {
        "mode": mode if mode in {"folders", "tags", "both"} else "both",
        "folders": used[:MAX_FOLDERS],
        "assignments": assignments,
        "provider": "local",
    }


# ─────────────────────────── AI path ───────────────────────────


def filing_prompt(items: list[dict[str, Any]], mode: str, folders: list[str] | None = None) -> str:
    lines = []
    for item in items[:120]:
        tags = ", ".join(str(tag) for tag in (item.get("tags") or [])[:8])
        text = clean_text(str(item.get("text") or ""))[:600]
        lines.append(
            f'- id="{item.get("id")}" kind={item.get("kind") or "note"} title="{str(item.get("title") or "")[:120]}"'
            f' folder="{item.get("folder") or ""}" tags=[{tags}]\n  text: {text}'
        )
    listing = "\n".join(lines)
    preferred = ", ".join(str(name) for name in (folders or [])[:60])
    return f"""Sort these study items into clear folders and tags.

MODE: {mode}
PREFERRED FOLDERS (reuse these names where they fit; you may add a few more): {preferred or '(none)'}

ITEMS:
{listing}

Return ONLY valid JSON:
{{"folders":["Folder A","Folder B"],
  "assignments":[{{"id":"the exact id","folder":"Folder A","tags":["tag one","tag two"],
    "reason":"one short sentence","confidence":"high"}}]}}

Rules:
- Use a small, stable set of folders (subject areas like Biology, History, Maths, Business).
- Every item id in the input must appear exactly once in assignments.
- Give each item 2-5 lowercase tags drawn from its own content.
- Keep existing tags unless they are clearly wrong.
- Confidence is one of: high, medium, low.
- No markdown fences.
"""


def parse_filing(raw: str, items: list[dict[str, Any]], mode: str) -> dict[str, Any] | None:
    data = _load_object(raw)
    if not data or not isinstance(data.get("assignments"), list):
        return None
    known = {str(item.get("id")): item for item in items}
    assignments: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in data["assignments"]:
        if not isinstance(row, dict):
            continue
        item_id = str(row.get("id") or "")
        if item_id not in known or item_id in seen:
            continue
        seen.add(item_id)
        folder = str(row.get("folder") or DEFAULT_FOLDER).strip()[:60] or DEFAULT_FOLDER
        # Keep tags the item already had (the prompt asks the model to preserve them).
        tags = _merge_tags(known[item_id].get("tags"), row.get("tags") or [])
        confidence = str(row.get("confidence") or "medium").lower()
        assignments.append(
            {
                "id": item_id,
                "folder": folder,
                "tags": tags,
                "reason": str(row.get("reason") or "").strip()[:240],
                "confidence": confidence if confidence in _CONFIDENCE else "medium",
                "score": 0,
            }
        )
    # Any item the model forgot keeps its current folder so nothing is lost.
    for item in items:
        item_id = str(item.get("id"))
        if item_id in seen:
            continue
        assignments.append(
            {
                "id": item_id,
                "folder": str(item.get("folder") or DEFAULT_FOLDER).strip()[:60] or DEFAULT_FOLDER,
                "tags": _merge_tags(item.get("tags"), []),
                "reason": "Kept as-is (not sorted by the model).",
                "confidence": "low",
                "score": 0,
            }
        )
    if not assignments:
        return None
    order: dict[str, int] = {}
    assignments.sort(key=lambda row: (order.setdefault(row["folder"], len(order)), row["id"]))
    declared = [str(name).strip()[:60] for name in (data.get("folders") if isinstance(data.get("folders"), list) else []) if str(name).strip()]
    used = sorted({row["folder"] for row in assignments}, key=lambda name: order.get(name, 99))
    folders = list(dict.fromkeys([*declared[:MAX_FOLDERS], *used]))[:MAX_FOLDERS]
    return {
        "mode": mode if mode in {"folders", "tags", "both"} else "both",
        "folders": folders,
        "assignments": assignments,
        "provider": None,
    }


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
