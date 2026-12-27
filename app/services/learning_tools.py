"""Local fallbacks and AI parsers for Phase 4 learning tools.

Every function has a deterministic local path so the tools work without an AI
provider; AI responses are parsed defensively and fall back on malformed JSON.
"""

from __future__ import annotations

import ast
import json
import operator
import re
from collections import Counter
from typing import Any

from app.services.tools import clean_text, split_sentences


def _json_block(raw: str) -> Any | None:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip(), flags=re.IGNORECASE)
    for pattern in (r"\{[\s\S]*\}", r"\[[\s\S]*\]"):
        match = re.search(pattern, cleaned)
        if not match:
            continue
        try:
            return json.loads(match.group())
        except Exception:
            continue
    return None


def _keywords(text: str, limit: int = 12) -> list[tuple[str, int]]:
    stop = {
        "about", "after", "again", "against", "because", "before", "being", "between",
        "could", "during", "every", "first", "from", "have", "into", "more", "other",
        "should", "some", "such", "than", "that", "their", "there", "these", "they",
        "this", "those", "through", "under", "using", "very", "what", "when", "where",
        "which", "while", "with", "would", "your", "question", "answer", "paper",
        "marks", "mark", "total", "section", "time", "minutes", "page", "exam",
    }
    counts: Counter[str] = Counter()
    for word in re.findall(r"[A-Za-z][A-Za-z'’-]{3,}", text or ""):
        key = word.lower().strip("'-")
        if key not in stop:
            counts[key] += 1
    return counts.most_common(limit)


# ───────────────────────── Past Paper Analyser ─────────────────────────

_QTYPE_CUES = [
    ("multiple choice", r"\b(a|b|c|d)\)|\bmultiple choice\b|\btick\b"),
    ("calculation", r"\bcalculate\b|\bwork out\b|\bsolve\b|\bcompute\b|\bdetermine\b"),
    ("explain", r"\bexplain\b|\bwhy\b|\bhow\b|\breason\b"),
    ("describe", r"\bdescribe\b|\bstate\b|\blist\b|\bgive\b|\bname\b"),
    ("compare", r"\bcompare\b|\bcontrast\b|\bdifference\b|\bsimilar\b"),
    ("evaluate", r"\bevaluate\b|\bassess\b|\bdiscuss\b|\bjustify\b|\bto what extent\b"),
    ("diagram", r"\bdraw\b|\bsketch\b|\blabel\b|\bgraph\b"),
]


def local_past_paper(text: str, subject: str = "", board: str = "", year: str = "") -> dict[str, Any]:
    raw = clean_text(text)
    words = len(re.findall(r"[A-Za-z0-9'’-]+", raw))
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    mark_values: list[int] = []
    for match in re.finditer(r"(?:\(|\[)?\s*(\d{1,3})\s*(?:marks?|pts?|points?)\b", raw, re.IGNORECASE):
        try:
            mark_values.append(int(match.group(1)))
        except ValueError:
            pass
    total_marks = sum(mark_values) if mark_values else 0
    question_lines = [
        line for line in lines
        if re.match(r"^(?:q?\d+[\).:\-]|[a-d][\).]|section\b)", line, re.IGNORECASE)
    ]
    qtypes: Counter[str] = Counter()
    lower = raw.lower()
    for name, pattern in _QTYPE_CUES:
        hits = len(re.findall(pattern, lower))
        if hits:
            qtypes[name] += hits
    if not qtypes and raw:
        qtypes["short answer"] = max(1, len(question_lines) or 1)
    topics = _keywords(raw, limit=12)
    max_count = max([count for _, count in topics], default=1)
    topic_rows = [
        {
            "topic": word.title(),
            "count": count,
            "weight": int(round((count / max_count) * 100)),
        }
        for word, count in topics[:10]
    ]
    priorities = [
        f"Revise {row['topic']} first — it appears most often in this paper."
        for row in topic_rows[:3]
    ]
    predicted = [row["topic"] for row in topic_rows[:5]]
    summary = (
        f"{len(question_lines) or 'Several'} question line(s), {words} words"
        + (f", about {total_marks} marks" if total_marks else "")
        + (f" · {subject}" if subject else "")
        + (f" · {board}" if board else "")
        + (f" · {year}" if year else "")
        + "."
    )
    return {
        "title": (f"Past paper analysis — {subject or 'General'}" + (f" ({year})" if year else "")),
        "subject": subject,
        "board": board,
        "year": year,
        "summary": summary,
        "wordCount": words,
        "questionCount": len(question_lines),
        "totalMarks": total_marks,
        "topics": topic_rows,
        "questionTypes": [
            {"type": name, "count": count, "share": int(round(count / max(1, sum(qtypes.values())) * 100))}
            for name, count in qtypes.most_common()
        ],
        "predictedTopics": predicted,
        "priorities": priorities,
        "note": "Local analysis from the pasted paper. Add an AI provider for deeper topic and command-word analysis.",
    }


def past_paper_prompt(text: str, subject: str = "", board: str = "", year: str = "") -> str:
    return f"""Analyse this past exam paper for a student. Return ONLY JSON:
{{"title":"","summary":"","topics":[{{"topic":"","count":1,"weight":50}}],"questionTypes":[{{"type":"","count":1,"share":25}}],"predictedTopics":[""],"priorities":[""]}}

Rules:
- Base counts and topics only on the paper text.
- weight/share are 0-100 relative importance estimates.
- priorities are 3-5 concrete revision actions.
- Keep the summary under 80 words.

Paper context: subject={subject or 'General'}, board={board or 'unspecified'}, year={year or 'unspecified'}.

PAPER:
{clean_text(text)[:20_000]}
"""


def parse_past_paper(raw: str, text: str, subject: str = "", board: str = "", year: str = "") -> dict[str, Any] | None:
    data = _json_block(raw)
    if not isinstance(data, dict):
        return None
    fallback = local_past_paper(text, subject, board, year)
    topics = []
    for row in data.get("topics") if isinstance(data.get("topics"), list) else []:
        if not isinstance(row, dict) or not str(row.get("topic") or "").strip():
            continue
        try:
            weight = max(0, min(100, int(round(float(row.get("weight") or 0)))))
        except (TypeError, ValueError):
            weight = 0
        try:
            count = max(1, int(row.get("count") or 1))
        except (TypeError, ValueError):
            count = 1
        topics.append({"topic": str(row["topic"]).strip()[:80], "count": count, "weight": weight})
    qtypes = []
    for row in data.get("questionTypes") if isinstance(data.get("questionTypes"), list) else []:
        if not isinstance(row, dict) or not str(row.get("type") or "").strip():
            continue
        try:
            share = max(0, min(100, int(round(float(row.get("share") or 0)))))
        except (TypeError, ValueError):
            share = 0
        try:
            count = max(1, int(row.get("count") or 1))
        except (TypeError, ValueError):
            count = 1
        qtypes.append({"type": str(row["type"]).strip()[:60], "count": count, "share": share})
    if not topics and not qtypes:
        return None
    return {
        **fallback,
        "title": str(data.get("title") or fallback["title"]).strip()[:160],
        "summary": str(data.get("summary") or fallback["summary"]).strip()[:600],
        "topics": topics[:12] or fallback["topics"],
        "questionTypes": qtypes[:10] or fallback["questionTypes"],
        "predictedTopics": [str(x).strip()[:80] for x in (data.get("predictedTopics") or []) if str(x).strip()][:8] or fallback["predictedTopics"],
        "priorities": [str(x).strip()[:300] for x in (data.get("priorities") or []) if str(x).strip()][:8] or fallback["priorities"],
    }


# ───────────────────────────── Snap & Solve ─────────────────────────────

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _safe_eval(expr: str) -> float | None:
    try:
        node = ast.parse(expr.replace("^", "**"), mode="eval").body

        def walk(n: ast.AST) -> float:
            if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
                return float(n.value)
            if isinstance(n, ast.BinOp) and type(n.op) in _SAFE_OPS:
                return _SAFE_OPS[type(n.op)](walk(n.left), walk(n.right))
            if isinstance(n, ast.UnaryOp) and type(n.op) in _SAFE_OPS:
                return _SAFE_OPS[type(n.op)](walk(n.operand))
            raise ValueError("unsupported expression")

        value = walk(node)
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return value
    except Exception:
        return None


def local_snap_solve(text: str, subject: str = "") -> dict[str, Any]:
    raw = clean_text(text)
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    question = lines[0][:300] if lines else "Add a photo or type a question to solve."
    expression = re.sub(r"[^0-9+\-*/().^ %]", "", question.replace("=", "")).strip()
    value = _safe_eval(expression) if expression and re.search(r"\d", expression) else None
    if value is not None:
        rounded = round(value, 6)
        answer = str(int(rounded)) if rounded == int(rounded) else str(rounded)
        return {
            "title": "Snap & Solve",
            "question": question,
            "subject": subject,
            "answer": answer,
            "steps": [
                {"title": "Read the expression", "detail": expression},
                {"title": "Apply the operations", "detail": "Evaluate using the order of operations."},
                {"title": "Check the result", "detail": f"The calculated value is {answer}."},
            ],
            "keyIdeas": ["Order of operations", "Check units and signs"],
            "note": "Solved locally with a safe arithmetic evaluator.",
        }
    return {
        "title": "Snap & Solve",
        "question": question,
        "subject": subject,
        "answer": "",
        "steps": [
            {"title": "Identify what is given", "detail": question or "No question text detected yet."},
            {"title": "Choose the method", "detail": f"Pick the rule or formula for {subject or 'this topic'} that connects the given information to the unknown."},
            {"title": "Work step by step", "detail": "Write each step clearly, keep units/signs, then check the answer against the question."},
        ],
        "keyIdeas": ["Write down knowns and unknowns", "Show working", "Sanity-check the result"],
        "note": "Local study guide. Configure an AI provider (and use a clear photo) for a full worked solution.",
    }


def snap_solve_prompt(text: str, subject: str = "", has_image: bool = False) -> str:
    return f"""Solve the student's question step by step. Return ONLY JSON:
{{"title":"Snap & Solve","question":"","answer":"","steps":[{{"title":"","detail":""}}],"keyIdeas":[""]}}

Rules:
- If an image is attached, read the question from the image.
- If information is missing, say what is missing instead of guessing.
- Keep steps clear and concise; include units where relevant.
- Subject hint: {subject or 'General'}.

TEXT:
{clean_text(text)[:8000]}
{'(A photo of the question is attached.)' if has_image else ''}
"""


def parse_snap_solve(raw: str, text: str, subject: str = "") -> dict[str, Any] | None:
    data = _json_block(raw)
    if not isinstance(data, dict):
        return None
    fallback = local_snap_solve(text, subject)
    steps = []
    for row in data.get("steps") if isinstance(data.get("steps"), list) else []:
        if isinstance(row, dict):
            title = str(row.get("title") or "").strip()
            detail = str(row.get("detail") or "").strip()
            if title or detail:
                steps.append({"title": title[:120], "detail": detail[:1200]})
        elif str(row).strip():
            steps.append({"title": "Step", "detail": str(row).strip()[:1200]})
    return {
        "title": str(data.get("title") or "Snap & Solve").strip()[:120],
        "question": str(data.get("question") or fallback["question"]).strip()[:600],
        "subject": subject,
        "answer": str(data.get("answer") or "").strip()[:600],
        "steps": steps[:12] or fallback["steps"],
        "keyIdeas": [str(x).strip()[:200] for x in (data.get("keyIdeas") or []) if str(x).strip()][:8] or fallback["keyIdeas"],
        "note": "",
    }


# ───────────────────────────── Mock Oral ─────────────────────────────

_ORAL_TEMPLATES = [
    ("Define {t} in one sentence, then give one example.", "Clear definition + relevant example", "Start with a precise definition, then add a short example."),
    ("Explain why {t} matters in {subject}.", "Purpose + cause/effect link", "Connect the concept to a consequence or real use."),
    ("Compare {t} with a related idea. What is similar and what is different?", "Similarity + difference", "Name the shared feature, then one clear difference."),
    ("Walk me through a step-by-step problem involving {t}.", "Ordered steps + correct result", "State assumptions, show each step, then check the result."),
    ("A student is confused about {t}. How would you teach it simply?", "Plain language + analogy", "Use a short everyday analogy and avoid unexplained jargon."),
    ("Evaluate one strength and one limitation of {t}.", "Strength + limitation + judgement", "Support both with a reason and finish with a short judgement."),
    ("Give a real-world application of {t} and justify it.", "Application + justification", "Describe the situation and link it back to the concept."),
    ("What common mistake do students make with {t}, and how do you avoid it?", "Mistake + correction", "Name the trap and state the check that prevents it."),
]


def local_mock_oral(topic: str, level: str = "standard", count: int = 5, subject: str = "") -> dict[str, Any]:
    topic_clean = clean_text(topic) or "this topic"
    subject_clean = clean_text(subject) or "your subject"
    n = max(1, min(10, int(count or 5)))
    questions = []
    for i in range(n):
        prompt, key_point, model = _ORAL_TEMPLATES[i % len(_ORAL_TEMPLATES)]
        questions.append(
            {
                "id": i + 1,
                "prompt": prompt.format(t=topic_clean, subject=subject_clean),
                "marks": 4 if i < 2 else 6,
                "keyPoints": [part.strip() for part in key_point.split("+")],
                "modelAnswer": model,
                "timeSeconds": 90 if i < 2 else 150,
            }
        )
    return {
        "topic": topic_clean,
        "subject": subject_clean,
        "level": level or "standard",
        "questions": questions,
        "note": "Local oral-exam set. Practise aloud, then grade a written transcript.",
    }


def mock_oral_prompt(topic: str, level: str = "standard", count: int = 5, subject: str = "") -> str:
    return f"""Create {count} viva/oral exam questions on the topic. Return ONLY JSON:
{{"topic":"","questions":[{{"id":1,"prompt":"","marks":4,"keyPoints":[""],"modelAnswer":"","timeSeconds":90}}]}}

Rules:
- Questions should progress from recall to application/evaluation.
- level={level or 'standard'}; subject={subject or 'General'}.
- keyPoints are what a strong spoken answer must include.
- modelAnswer is a concise model response.

TOPIC: {clean_text(topic)}
"""


def parse_mock_oral(raw: str, topic: str, level: str = "standard", count: int = 5, subject: str = "") -> dict[str, Any] | None:
    data = _json_block(raw)
    if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
        return None
    fallback = local_mock_oral(topic, level, count, subject)
    rows = []
    for idx, item in enumerate(data["questions"][:count], start=1):
        if not isinstance(item, dict):
            continue
        prompt = str(item.get("prompt") or "").strip()
        if not prompt:
            continue
        try:
            marks = max(1, min(20, int(item.get("marks") or 4)))
        except (TypeError, ValueError):
            marks = 4
        try:
            seconds = max(30, min(600, int(item.get("timeSeconds") or 90)))
        except (TypeError, ValueError):
            seconds = 90
        rows.append(
            {
                "id": idx,
                "prompt": prompt[:500],
                "marks": marks,
                "keyPoints": [str(x).strip()[:180] for x in (item.get("keyPoints") or []) if str(x).strip()][:8],
                "modelAnswer": str(item.get("modelAnswer") or "").strip()[:1200],
                "timeSeconds": seconds,
            }
        )
    if not rows:
        return None
    return {
        "topic": clean_text(topic) or fallback["topic"],
        "subject": clean_text(subject) or fallback["subject"],
        "level": level or "standard",
        "questions": rows,
        "note": "",
    }


def local_grade_oral(topic: str, question: str, answer: str, key_points: list[str] | None = None) -> dict[str, Any]:
    text = clean_text(answer)
    words = re.findall(r"[A-Za-z0-9'’-]+", text)
    wc = len(words)
    points = [str(p).strip() for p in (key_points or []) if str(p).strip()]
    lower = text.lower()
    hits = []
    for point in points:
        tokens = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'’-]{3,}", point)]
        if any(tok in lower for tok in tokens):
            hits.append(point)
    coverage = (len(hits) / len(points) * 100) if points else (70 if wc >= 25 else 40 if wc >= 10 else 20)
    length_score = min(100, 30 + wc * 2.2)
    clarity = 60 + (10 if re.search(r"\b(because|therefore|however|for example|first|then)\b", lower) else 0)
    score = int(round(max(0, min(100, (coverage * 0.55) + (length_score * 0.25) + (clarity * 0.20)))))
    strengths = []
    improvements = []
    if wc >= 20:
        strengths.append("You gave a developed spoken answer rather than a one-line response.")
    if hits:
        strengths.append("Covered key point(s): " + ", ".join(hits[:3]) + ".")
    if re.search(r"\b(because|therefore|however|for example)\b", lower):
        strengths.append("Used linking words to show reasoning.")
    if wc < 20:
        improvements.append("Expand your answer to 2-3 full sentences with a reason or example.")
    if points and len(hits) < len(points):
        missing = [p for p in points if p not in hits]
        improvements.append("Mention these key points next time: " + ", ".join(missing[:3]) + ".")
    if not re.search(r"\b(because|therefore|however|for example)\b", lower):
        improvements.append("Link your points with 'because', 'therefore', or a concrete example.")
    if not improvements:
        improvements.append("Add a short evaluation or limitation to show deeper understanding.")
    return {
        "topic": clean_text(topic),
        "question": clean_text(question)[:500],
        "score": score,
        "verdict": "Strong oral answer" if score >= 80 else "Good start — add detail" if score >= 55 else "Needs more structure",
        "feedback": "Local rubric check based on length, structure and key-point coverage.",
        "strengths": strengths[:4],
        "improvements": improvements[:4],
        "keyPointsCovered": hits,
        "keyPointsMissed": [p for p in points if p not in hits],
        "note": "Local rubric estimate. Add an AI provider for a fuller examiner-style grade.",
    }


def oral_grade_prompt(topic: str, question: str, answer: str, key_points: list[str] | None = None) -> str:
    return f"""Grade this spoken/written oral exam answer. Return ONLY JSON:
{{"score":0,"verdict":"","feedback":"","strengths":[""],"improvements":[""]}}

Score 0-100. Be fair and specific. keyPoints are the expected ideas.

TOPIC: {clean_text(topic)}
QUESTION: {clean_text(question)}
EXPECTED KEY POINTS: {json.dumps(key_points or [])}
STUDENT ANSWER: {clean_text(answer)[:8000]}
"""


def parse_oral_grade(raw: str, topic: str, question: str, answer: str, key_points: list[str] | None = None) -> dict[str, Any] | None:
    data = _json_block(raw)
    if not isinstance(data, dict):
        return None
    fallback = local_grade_oral(topic, question, answer, key_points)
    try:
        score = max(0, min(100, int(round(float(data.get("score") or 0)))))
    except (TypeError, ValueError):
        score = fallback["score"]
    return {
        **fallback,
        "score": score,
        "verdict": str(data.get("verdict") or fallback["verdict"]).strip()[:120],
        "feedback": str(data.get("feedback") or fallback["feedback"]).strip()[:1200],
        "strengths": [str(x).strip()[:300] for x in (data.get("strengths") or []) if str(x).strip()][:6] or fallback["strengths"],
        "improvements": [str(x).strip()[:300] for x in (data.get("improvements") or []) if str(x).strip()][:6] or fallback["improvements"],
        "note": "",
    }


# ────────────────────────── Formula Sheet Maker ──────────────────────────

_FORMULA_BANK: dict[str, list[dict[str, Any]]] = {
    "mathematics": [
        {"name": "Quadratic formula", "formula": "x = (-b ± √(b² − 4ac)) / 2a", "notes": "For ax² + bx + c = 0"},
        {"name": "Circle area", "formula": "A = πr²", "notes": "r = radius"},
        {"name": "Circumference", "formula": "C = 2πr", "notes": "Distance around a circle"},
        {"name": "Pythagoras", "formula": "a² + b² = c²", "notes": "Right-angled triangles"},
        {"name": "Sine rule", "formula": "a / sin A = b / sin B = c / sin C", "notes": "Any triangle"},
        {"name": "Cosine rule", "formula": "c² = a² + b² − 2ab cos C", "notes": "Any triangle"},
        {"name": "Derivative of a power", "formula": "d/dx (xⁿ) = n xⁿ⁻¹", "notes": "Power rule"},
        {"name": "Trapezium rule", "formula": "∫ ≈ ½h [y₀ + 2(y₁ + … + yₙ₋₁) + yₙ]", "notes": "Numerical integration"},
        {"name": "Mean", "formula": "x̄ = Σx / n", "notes": "Arithmetic mean"},
        {"name": "Standard deviation", "formula": "σ = √(Σ(x − x̄)² / n)", "notes": "Population form"},
    ],
    "physics": [
        {"name": "Speed", "formula": "v = s / t", "notes": "Constant speed"},
        {"name": "Acceleration", "formula": "a = (v − u) / t", "notes": "Uniform acceleration"},
        {"name": "SUVAT (no t)", "formula": "v² = u² + 2as", "notes": "Constant acceleration"},
        {"name": "Newton's second law", "formula": "F = ma", "notes": "Resultant force"},
        {"name": "Kinetic energy", "formula": "KE = ½mv²", "notes": "Joules"},
        {"name": "Gravitational PE", "formula": "ΔPE = mgh", "notes": "Near Earth's surface"},
        {"name": "Power", "formula": "P = W / t = E / t", "notes": "Watts"},
        {"name": "Ohm's law", "formula": "V = IR", "notes": "At constant temperature"},
        {"name": "Electrical power", "formula": "P = VI = I²R = V² / R", "notes": "Choose based on knowns"},
        {"name": "Wave equation", "formula": "v = fλ", "notes": "Speed = frequency × wavelength"},
    ],
    "chemistry": [
        {"name": "Moles from mass", "formula": "n = m / M", "notes": "M = molar mass"},
        {"name": "Concentration", "formula": "c = n / V", "notes": "V in dm³"},
        {"name": "Moles from concentration", "formula": "n = cV", "notes": "V in dm³"},
        {"name": "Ideal gas law", "formula": "PV = nRT", "notes": "T in kelvin"},
        {"name": "Percentage yield", "formula": "yield = (actual / theoretical) × 100", "notes": "Percent"},
        {"name": "Atom economy", "formula": "(mass of desired product / total reactant mass) × 100", "notes": "Percent"},
        {"name": "pH", "formula": "pH = −log₁₀[H⁺]", "notes": "Aqueous solutions"},
        {"name": "Avogadro's constant", "formula": "N = n × 6.02 × 10²³", "notes": "Particles"},
    ],
    "economics": [
        {"name": "Price elasticity of demand", "formula": "PED = %ΔQd / %ΔP", "notes": "Usually negative"},
        {"name": "GDP (expenditure)", "formula": "GDP = C + I + G + (X − M)", "notes": "Macro identity"},
        {"name": "Multiplier", "formula": "k = 1 / (1 − MPC)", "notes": "Simple Keynesian"},
        {"name": "Real interest rate", "formula": "r ≈ i − π", "notes": "Fisher approximation"},
    ],
    "general": [
        {"name": "Percentage change", "formula": "((new − old) / old) × 100", "notes": "Percent change"},
        {"name": "Density", "formula": "ρ = m / V", "notes": "Mass per volume"},
        {"name": "Average", "formula": "average = sum / count", "notes": "Arithmetic mean"},
    ],
}


def _formula_bank_for(subject: str, topic: str, text: str) -> list[dict[str, Any]]:
    hay = f"{subject} {topic}".lower()
    if any(k in hay for k in ("math", "maths", "algebra", "geometry", "calculus", "statistic", "trig")):
        key = "mathematics"
    elif any(k in hay for k in ("physic", "mechanic", "electric", "wave", "force", "energy")):
        key = "physics"
    elif any(k in hay for k in ("chem", "mole", "acid", "gas", "reaction")):
        key = "chemistry"
    elif any(k in hay for k in ("econ", "business", "finance", "market")):
        key = "economics"
    else:
        key = "general"
    rows = list(_FORMULA_BANK[key])
    # Extract user-supplied formula-like lines from optional notes.
    for line in clean_text(text).splitlines():
        line = line.strip()
        if "=" in line and 3 <= len(line) <= 160 and not line.lower().startswith(("http", "www")):
            name = line.split("=", 1)[0].strip()[:80] or "Formula"
            if not any(r["formula"].lower() == line.lower() for r in rows):
                rows.insert(0, {"name": name.title(), "formula": line, "notes": "From your notes"})
    return rows


def local_formula_sheet(topic: str, subject: str = "", level: str = "standard", text: str = "") -> dict[str, Any]:
    topic_clean = clean_text(topic) or "Formula sheet"
    subject_clean = clean_text(subject) or "General"
    rows = _formula_bank_for(subject_clean, topic_clean, text)
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(subject_clean, []).append(row)
    return {
        "title": f"{topic_clean} — formula sheet",
        "topic": topic_clean,
        "subject": subject_clean,
        "level": level or "standard",
        "sections": [{"name": name, "formulas": items[:18]} for name, items in groups.items()],
        "note": "Core formula sheet. Add source notes to include your own formulas, or configure AI for a tailored sheet.",
    }


def formula_sheet_prompt(topic: str, subject: str = "", level: str = "standard", text: str = "") -> str:
    return f"""Create a concise formula sheet. Return ONLY JSON:
{{"title":"","sections":[{{"name":"","formulas":[{{"name":"","formula":"","notes":""}}]}}]}}

Rules:
- Only include formulas relevant to the topic/subject/level.
- Use plain Unicode math symbols; keep each formula short and correct.
- Include a short note on when to use each formula.
- Topic: {clean_text(topic)}; Subject: {clean_text(subject) or 'General'}; Level: {level or 'standard'}.
- Optional notes: {clean_text(text)[:6000]}
"""


def parse_formula_sheet(raw: str, topic: str, subject: str = "", level: str = "standard", text: str = "") -> dict[str, Any] | None:
    data = _json_block(raw)
    if not isinstance(data, dict) or not isinstance(data.get("sections"), list):
        return None
    fallback = local_formula_sheet(topic, subject, level, text)
    sections = []
    for sec in data["sections"][:8]:
        if not isinstance(sec, dict):
            continue
        name = str(sec.get("name") or "Formulas").strip()[:100]
        formulas = []
        for row in sec.get("formulas") if isinstance(sec.get("formulas"), list) else []:
            if not isinstance(row, dict):
                continue
            formula = str(row.get("formula") or "").strip()
            if not formula:
                continue
            formulas.append(
                {
                    "name": str(row.get("name") or "Formula").strip()[:120],
                    "formula": formula[:240],
                    "notes": str(row.get("notes") or "").strip()[:240],
                }
            )
        if formulas:
            sections.append({"name": name, "formulas": formulas[:18]})
    if not sections:
        return None
    return {
        "title": str(data.get("title") or fallback["title"]).strip()[:160],
        "topic": clean_text(topic) or fallback["topic"],
        "subject": clean_text(subject) or fallback["subject"],
        "level": level or "standard",
        "sections": sections,
        "note": "",
    }


# ───────────────────────── Learn Anything ─────────────────────────


def _learn_is_code(topic: str, subject: str) -> bool:
    hay = f"{topic} {subject}".lower()
    return any(k in hay for k in (
        "code", "coding", "program", "python", "javascript", "java", "c++", "c#",
        "html", "css", "sql", "rust", "golang", "kotlin", "swift", "react", "api",
    ))


def _learn_is_language(topic: str, subject: str) -> bool:
    hay = f"{topic} {subject}".lower()
    return any(k in hay for k in (
        "language", "spanish", "french", "german", "italian", "irish", "gaeilge",
        "japanese", "korean", "chinese", "mandarin", "arabic", "hindi", "portuguese",
        "russian", "dutch", "turkish", "polish", "vocab", "grammar",
    ))


def local_learn_anything(topic: str, subject: str = "", level: str = "beginner", goal: str = "") -> dict[str, Any]:
    topic_clean = clean_text(topic) or "Any subject"
    subject_clean = clean_text(subject) or "General"
    level_clean = clean_text(level) or "beginner"
    goal_clean = clean_text(goal)
    is_code = _learn_is_code(topic_clean, subject_clean)
    is_lang = _learn_is_language(topic_clean, subject_clean)
    kind = "coding" if is_code else "language" if is_lang else "subject"
    title = f"{topic_clean} — cheat sheet"
    overview = (
        f"A starter cheat sheet for {topic_clean}"
        + (f" in {subject_clean}" if subject_clean and subject_clean.lower() != "general" else "")
        + f", pitched at {level_clean} level"
        + (f" with the goal: {goal_clean}." if goal_clean else ".")
    )
    if is_code:
        core = [
            "Break the problem into input → process → output before writing code.",
            "Name variables for meaning, keep functions small, and test one behaviour at a time.",
            "Read error messages from the first line: file, line number, then message.",
            "Prefer clear built-ins and the language's standard library over clever one-liners.",
        ]
        terms = [
            {"term": "Syntax", "meaning": "The fixed grammar a language uses; small typos stop code running."},
            {"term": "Variable", "meaning": "A named container for a value you can reuse and change."},
            {"term": "Function", "meaning": "A reusable block of steps with inputs and an output."},
            {"term": "Bug", "meaning": "A mismatch between what the code does and what you intended."},
        ]
        examples = [
            {"title": "Think in steps", "walkthrough": "Write the steps in plain English first, then translate each step into one line of code. Run it after every small change."},
            {"title": "Debug loop", "walkthrough": "Reproduce the bug with the smallest input, print or inspect values before the failing line, fix one cause, then re-run."},
        ]
        practice = [
            {"question": "Write a function that takes a list of numbers and returns the largest one.", "answer": "Track a best value from the first item, compare each remaining item, then return the best value."},
            {"question": "What is the difference between a syntax error and a logic error?", "answer": "A syntax error stops the program from running; a logic error runs but produces the wrong result."},
            {"question": "How would you test a function that reverses a string?", "answer": "Check an empty string, one character, a normal word, and a palindrome."},
        ]
        mnemonic = "Read → Plan → Code small → Run → Fix → Repeat."
    elif is_lang:
        core = [
            "Learn high-frequency words and phrases first — they cover most everyday sentences.",
            "Listen and repeat short audio daily; mimic rhythm before perfect grammar.",
            "Use sentence frames (I want…, Where is…, Can I…?) to speak before you feel ready.",
            "Review with spaced repetition: recall the meaning before flipping the card.",
        ]
        terms = [
            {"term": "Phrase chunk", "meaning": "A short group of words you memorise and reuse as one unit."},
            {"term": "Cognate", "meaning": "A word that looks or sounds similar in both languages."},
            {"term": "Gendered noun", "meaning": "A noun that takes a grammatical gender in some languages."},
            {"term": "Listening input", "meaning": "Real spoken language you hear; it trains your ear for rhythm and sounds."},
        ]
        examples = [
            {"title": "Greeting frame", "walkthrough": "Learn one polite greeting, one introduction, and one thank-you phrase. Say them aloud five times, then vary the name or time of day."},
            {"title": "Daily mini-dialogue", "walkthrough": "Write four lines: greeting, name, where you are from, goodbye. Practise until you can say them without reading."},
        ]
        practice = [
            {"question": "What should you learn first in a new language?", "answer": "The most frequent words, polite phrases, and everyday sentence frames."},
            {"question": "Why is listening important?", "answer": "It builds sound recognition and rhythm so you can understand and imitate natural speech."},
            {"question": "How should you review vocabulary?", "answer": "Short, frequent active recall sessions with spaced repetition."},
        ]
        mnemonic = "Hear it → Say it → Use it → Review it."
    else:
        core = [
            f"Start with the big picture: what {topic_clean} is for and the main ideas that connect.",
            "Learn the core vocabulary first so explanations stop feeling like a foreign language.",
            "Work one small example by hand, then explain it aloud in your own words.",
            "Test yourself from memory instead of rereading; mistakes show what to review next.",
        ]
        terms = [
            {"term": "Core idea", "meaning": f"The main principle that explains most of {topic_clean}."},
            {"term": "Key process", "meaning": "The steps or cause-and-effect chain that links inputs to results."},
            {"term": "Example", "meaning": "A concrete case that makes the abstract rule easier to remember."},
            {"term": "Edge case", "meaning": "An unusual situation where the usual rule needs care."},
        ]
        examples = [
            {"title": "Explain it simply", "walkthrough": f"Write what {topic_clean} does in two sentences with no jargon, then add one concrete example and one exception."},
            {"title": "Worked example", "walkthrough": "Copy one short problem, list what is known, choose the rule or method that connects them, then check the answer against the question."},
        ]
        practice = [
            {"question": f"Summarise {topic_clean} in three sentences without looking at your notes.", "answer": "State what it is, how it works, and one example or use."},
            {"question": f"What is the most common mistake when first learning {topic_clean}?", "answer": "Trying to memorise details before understanding the main idea and vocabulary."},
            {"question": f"Create one test question you could answer about {topic_clean} tomorrow.", "answer": "A short recall or application question that requires explaining or using the idea, not just recognising it."},
        ]
        mnemonic = "Big picture → Vocabulary → Example → Recall → Review."

    return {
        "title": title,
        "topic": topic_clean,
        "subject": subject_clean,
        "level": level_clean,
        "goal": goal_clean,
        "kind": kind,
        "overview": overview,
        "cheatSheet": [
            {"heading": "Core ideas", "points": core},
            {"heading": "How to study it", "points": [
                "Do a 5-minute recall warm-up before new material.",
                "Study in short focused blocks and explain each idea aloud.",
                "End each session by writing one question you still cannot answer.",
            ]},
        ],
        "keyTerms": terms,
        "examples": examples,
        "practice": practice,
        "mnemonics": [mnemonic],
        "nextSteps": [
            f"Generate a quiz on {topic_clean} in Create to test recall.",
            f"Ask the AI Tutor to explain the part you found hardest about {topic_clean}.",
            "Come back tomorrow for a 5-minute review to keep your streak alive.",
        ],
        "note": "Local starter cheat sheet. Add an AI provider for a fully tailored, subject-specific cheat sheet.",
    }


def learn_anything_prompt(topic: str, subject: str = "", level: str = "beginner", goal: str = "") -> str:
    return f"""Create a compact, accurate cheat sheet so a student can start learning ANY subject. Return ONLY JSON:
{{"title":"","overview":"","cheatSheet":[{{"heading":"","points":[""]}}],"keyTerms":[{{"term":"","meaning":""}}],"examples":[{{"title":"","walkthrough":""}}],"practice":[{{"question":"","answer":""}}],"mnemonics":[""],"nextSteps":[""]}}

Rules:
- Adapt to the subject: languages need phrases/grammar patterns; coding needs syntax/idioms/debugging; maths/science need rules/formulas/units; humanities need frameworks/examples.
- Be accurate and concrete; do not invent fake facts or citations.
- 3-6 cheat-sheet sections with 3-6 short bullet points each.
- 5-10 key terms, 2-3 worked examples, 3-5 practice questions with answers, 1-3 memory hooks, 3 next steps.
- Keep the whole response practical and scannable for revision.

Topic: {clean_text(topic)}
Subject: {clean_text(subject) or 'General'}
Level: {level or 'beginner'}
Goal: {clean_text(goal) or 'learn the fundamentals'}
"""


def parse_learn_anything(raw: str, topic: str, subject: str = "", level: str = "beginner", goal: str = "") -> dict[str, Any] | None:
    data = _json_block(raw)
    if not isinstance(data, dict):
        return None
    fallback = local_learn_anything(topic, subject, level, goal)
    sections = []
    for sec in data.get("cheatSheet") if isinstance(data.get("cheatSheet"), list) else []:
        if not isinstance(sec, dict):
            continue
        heading = str(sec.get("heading") or "").strip()[:120]
        points = [
            str(p).strip()[:400]
            for p in (sec.get("points") if isinstance(sec.get("points"), list) else [])
            if str(p).strip()
        ]
        if heading and points:
            sections.append({"heading": heading, "points": points[:8]})
    if not sections:
        return None

    def clean_list(key: str, fields: tuple[str, ...], limit: int) -> list[dict[str, str]]:
        out = []
        for row in data.get(key) if isinstance(data.get(key), list) else []:
            if not isinstance(row, dict):
                continue
            item = {field: str(row.get(field) or "").strip()[:500] for field in fields}
            if all(item.values()):
                out.append(item)
            if len(out) >= limit:
                break
        return out

    def clean_strings(key: str, limit: int, max_len: int = 300) -> list[str]:
        out = []
        for value in data.get(key) if isinstance(data.get(key), list) else []:
            text = str(value or "").strip()[:max_len]
            if text:
                out.append(text)
            if len(out) >= limit:
                break
        return out

    return {
        "title": str(data.get("title") or fallback["title"]).strip()[:160],
        "topic": clean_text(topic) or fallback["topic"],
        "subject": clean_text(subject) or fallback["subject"],
        "level": level or fallback["level"],
        "goal": clean_text(goal) or fallback["goal"],
        "kind": fallback["kind"],
        "overview": str(data.get("overview") or fallback["overview"]).strip()[:1200],
        "cheatSheet": sections[:8],
        "keyTerms": clean_list("keyTerms", ("term", "meaning"), 12) or fallback["keyTerms"],
        "examples": clean_list("examples", ("title", "walkthrough"), 5) or fallback["examples"],
        "practice": clean_list("practice", ("question", "answer"), 8) or fallback["practice"],
        "mnemonics": clean_strings("mnemonics", 4) or fallback["mnemonics"],
        "nextSteps": clean_strings("nextSteps", 6) or fallback["nextSteps"],
        "note": "",
    }
