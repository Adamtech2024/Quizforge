"""Bulk quiz import/export helpers (JSON, CSV, Quizlet TSV, Anki TSV / .apkg).

Pure stdlib implementation (csv, json, zipfile, sqlite3) so it works without
extra dependencies on both the i7 server and low-RAM dev devices.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from typing import Any


MAX_APKG_DB_BYTES = 32 * 1024 * 1024

def _clean_text(value: Any, limit: int = 2000) -> str:
    return str(value or "").strip()[:limit]


def _strip_html(value: Any) -> str:
    text = str(value or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return text.strip()


def _correct_text(q: dict) -> str:
    opts = q.get("options") or []
    corr = q.get("correct")
    if isinstance(corr, int) and 0 <= corr < len(opts):
        return str(opts[corr])
    if isinstance(corr, list):
        return "; ".join(str(x) for x in corr)
    if corr is not None and str(corr) != "":
        return str(corr)
    return ""


# ─────────────────────────── exporters ───────────────────────────


def export_json(quiz: dict) -> bytes:
    payload = {
        "format": "quizforge-json-v1",
        "title": quiz.get("title", "Untitled Quiz"),
        "description": quiz.get("description", ""),
        "category": quiz.get("category", "general"),
        "tags": list(quiz.get("tags") or []),
        "difficulty": quiz.get("difficulty", "Mixed"),
        "questions": list(quiz.get("questions") or []),
    }
    return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")


def export_csv(quiz: dict) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["type", "prompt", "option_a", "option_b", "option_c", "option_d", "correct", "explanation"]
    )
    for q in quiz.get("questions") or []:
        opts = list(q.get("options") or [])
        padded = [str(opts[i]) if i < len(opts) else "" for i in range(4)]
        writer.writerow(
            [
                str(q.get("qtype") or q.get("type") or "mcq"),
                str(q.get("prompt") or q.get("q") or ""),
                *padded,
                _correct_text(q),
                str(q.get("explanation") or q.get("exp") or ""),
            ]
        )
    return buf.getvalue().encode("utf-8")


def export_quizlet_tsv(quiz: dict) -> bytes:
    lines: list[str] = []
    for q in quiz.get("questions") or []:
        term = str(q.get("prompt") or q.get("q") or "").replace("\t", " ").replace("\n", " ").strip()
        defn = _correct_text(q).replace("\t", " ").replace("\n", " ").strip()
        if term:
            lines.append(f"{term}\t{defn}")
    return ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")


def export_anki_tsv(quiz: dict) -> bytes:
    """Export as Anki-importable tab-separated text (Front, Back, Tags)."""
    tags = " ".join(
        re.sub(r"\s+", "_", str(t).strip()) for t in (quiz.get("tags") or []) if str(t).strip()
    )
    lines: list[str] = ["#separator:tab", "#html:false"]
    for q in quiz.get("questions") or []:
        front = str(q.get("prompt") or q.get("q") or "").replace("\t", " ").replace("\n", " ").strip()
        back = _correct_text(q).replace("\t", " ").replace("\n", " ").strip()
        exp = str(q.get("explanation") or q.get("exp") or "").replace("\t", " ").replace("\n", " ").strip()
        if exp:
            back = f"{back} — {exp}" if back else exp
        if front:
            lines.append(f"{front}\t{back}\t{tags}")
    return ("\n".join(lines) + "\n").encode("utf-8")


# ─────────────────────────── importers ───────────────────────────


def normalize_imported_question(raw: dict) -> dict | None:
    prompt = _clean_text(raw.get("prompt") or raw.get("q") or raw.get("front") or raw.get("term"), 1500)
    if not prompt:
        return None
    qtype = str(raw.get("qtype") or raw.get("type") or "").strip().lower()
    raw_opts = raw.get("options") if isinstance(raw.get("options"), list) else []
    options = [_clean_text(o, 500) for o in raw_opts if str(o or "").strip()]
    correct = raw.get("correct")
    if correct is None:
        correct = raw.get("answer") if "answer" in raw else raw.get("back")
    if not qtype:
        qtype = "mcq" if len(options) >= 2 else "short"
    if qtype == "mcq" and len(options) >= 2:
        if isinstance(correct, int) and 0 <= correct < len(options):
            corr_val: Any = correct
        elif isinstance(correct, str) and correct.strip():
            needle = correct.strip().lower()
            idx = next((i for i, o in enumerate(options) if o.strip().lower() == needle), -1)
            if idx < 0 and needle in {"a", "b", "c", "d", "e"}:
                letter_idx = ord(needle) - ord("a")
                idx = letter_idx if letter_idx < len(options) else 0
            corr_val = idx if idx >= 0 else 0
        else:
            corr_val = 0
    else:
        corr_val = _clean_text(correct, 500)
        if qtype == "mcq":
            qtype = "short"
    return {
        "qtype": qtype[:20],
        "prompt": prompt,
        "options": options[:8],
        "correct": corr_val,
        "explanation": _clean_text(raw.get("explanation") or raw.get("exp") or "", 1500),
    }


def parse_json_import(text: str) -> tuple[str, list[dict], list[str]]:
    data = json.loads(text)
    if isinstance(data, list):
        raw_qs = data
        title = "Imported Quiz"
        tags: list[str] = []
    elif isinstance(data, dict):
        raw_qs = data.get("questions") or data.get("items") or []
        title = _clean_text(data.get("title") or "Imported Quiz", 200)
        tags = [str(t).strip()[:40] for t in (data.get("tags") or []) if str(t).strip()][:12]
    else:
        raise ValueError("JSON must be an object with 'questions' or a list of questions.")
    questions = [q for q in (normalize_imported_question(x) for x in raw_qs if isinstance(x, dict)) if q]
    return title, questions, tags


def parse_csv_import(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if not reader.fieldnames:
        return []
    out: list[dict] = []
    for row in reader:
        low = {str(k or "").strip().lower(): v for k, v in row.items()}
        prompt = low.get("prompt") or low.get("question") or low.get("front") or low.get("term") or ""
        opts = [
            low.get("option_a") or low.get("a") or "",
            low.get("option_b") or low.get("b") or "",
            low.get("option_c") or low.get("c") or "",
            low.get("option_d") or low.get("d") or "",
        ]
        opts = [str(o).strip() for o in opts if str(o).strip()]
        correct = low.get("correct") or low.get("answer") or low.get("back") or low.get("definition") or ""
        q = normalize_imported_question(
            {
                "qtype": low.get("type") or ("mcq" if len(opts) >= 2 else "short"),
                "prompt": prompt,
                "options": opts,
                "correct": correct,
                "explanation": low.get("explanation") or "",
            }
        )
        if q:
            out.append(q)
    return out


def parse_tsv_import(text: str) -> list[dict]:
    """Parse Quizlet / Anki TSV lines (front<TAB>back[<TAB>tags])."""
    out: list[dict] = []
    for line in text.lstrip("\ufeff").splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) < 2:
            # Also support Quizlet copy-paste with ' | ' or ' - '
            for sep in (" | ", " :: "):
                if sep in raw:
                    parts = raw.split(sep, 1)
                    break
        if len(parts) < 2:
            continue
        front = _strip_html(parts[0])
        back = _strip_html(parts[1])
        q = normalize_imported_question({"qtype": "short", "prompt": front, "correct": back})
        if q:
            out.append(q)
    return out


def parse_anki_apkg(blob: bytes, max_cards: int = 500) -> list[dict]:
    """Extract notes from an Anki .apkg archive (zip containing collection.anki2/21)."""
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        db_name = next(
            (n for n in ("collection.anki21", "collection.anki2") if n in zf.namelist()),
            None,
        )
        if not db_name:
            raise ValueError("Invalid .apkg file: missing Anki collection database.")
        info = zf.getinfo(db_name)
        if info.file_size > MAX_APKG_DB_BYTES:
            raise ValueError("Invalid .apkg file: collection is too large.")
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / db_name
            with zf.open(db_name) as src, db_path.open("wb") as dst:
                total = 0
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_APKG_DB_BYTES:
                        raise ValueError("Invalid .apkg file: collection is too large.")
                    dst.write(chunk)
            conn = sqlite3.connect(str(db_path))
            try:
                rows = conn.execute("SELECT flds FROM notes LIMIT ?", (max_cards,)).fetchall()
            finally:
                conn.close()
    out: list[dict] = []
    for (flds,) in rows:
        parts = str(flds or "").split("\x1f")
        if len(parts) < 2:
            continue
        front = _strip_html(parts[0])
        back = _strip_html(parts[1])
        q = normalize_imported_question({"qtype": "short", "prompt": front, "correct": back})
        if q:
            out.append(q)
    return out
