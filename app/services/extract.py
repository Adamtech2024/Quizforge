"""Extract text (or image data) from uploaded study material."""

from __future__ import annotations

import base64
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

TEXT_EXTS = {
    ".txt", ".md", ".csv", ".tsv", ".py", ".js", ".ts", ".html", ".css",
    ".json", ".xml", ".yaml", ".yml", ".sql", ".sh", ".rtf",
}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
MAX_CHARS = 60_000
MAX_XML_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 200


def _read_limited(handle, limit: int | None = None) -> bytes:
    """Read a zip member with a hard cap so decompression bombs fail closed."""
    cap = MAX_XML_BYTES if limit is None else limit
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = handle.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > cap:
            raise ValueError("Document is too large after decompression")
        chunks.append(chunk)
    return b"".join(chunks)


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        with archive.open("word/document.xml") as handle:
            root = ET.fromstring(_read_limited(handle))
    chunks: list[str] = []
    for node in root.iter():
        if node.tag.endswith("}t") and node.text:
            chunks.append(node.text)
        elif node.tag.endswith("}p"):
            chunks.append("\n")
    return "".join(chunks)


def _odt_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        with archive.open("content.xml") as handle:
            root = ET.fromstring(_read_limited(handle))
    chunks: list[str] = []
    for node in root.iter():
        if node.text and node.text.strip():
            chunks.append(node.text.strip() + " ")
        if node.tag.endswith("}p"):
            chunks.append("\n")
    return "".join(chunks)


def _rtf_text(raw: str) -> str:
    raw = re.sub(r"\\'[0-9a-fA-F]{2}", " ", raw)
    raw = re.sub(r"\\[a-zA-Z]+-?\d*\s?", " ", raw)
    return re.sub(r"\s+", " ", raw.replace("{", " ").replace("}", " "))


def extract(path: Path, filename: str, mime: str = "") -> dict:
    ext = Path(filename).suffix.lower()

    if ext in IMAGE_EXTS or (mime or "").startswith("image/"):
        data = path.read_bytes()
        if len(data) > 8 * 1024 * 1024:
            raise ValueError("Image is larger than 8 MB")
        guessed = mime or f"image/{'jpeg' if ext in {'.jpg', '.jpeg'} else ext[1:]}"
        return {
            "type": "image",
            "content": base64.b64encode(data).decode("ascii"),
            "mime": guessed,
            "is_image": True,
            "filename": filename,
        }

    if ext == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            if len(reader.pages) > MAX_PDF_PAGES:
                raise ValueError(f"PDF has too many pages (max {MAX_PDF_PAGES})")
            parts: list[str] = []
            length = 0
            for page in reader.pages:
                chunk = page.extract_text() or ""
                parts.append(chunk)
                length += len(chunk) + 1
                if length >= MAX_CHARS:
                    break
            text = "\n".join(parts)
        except ValueError:
            raise
        except Exception:
            text = ""
        return {"type": "text", "content": text[:MAX_CHARS], "is_image": False, "filename": filename}

    if ext == ".docx":
        try:
            text = _docx_text(path)
        except ValueError:
            raise
        except Exception:
            text = ""
        return {"type": "text", "content": text[:MAX_CHARS], "is_image": False, "filename": filename}

    if ext == ".odt":
        try:
            text = _odt_text(path)
        except ValueError:
            raise
        except Exception:
            text = ""
        return {"type": "text", "content": text[:MAX_CHARS], "is_image": False, "filename": filename}

    raw = path.read_text("utf-8", errors="ignore")
    if ext == ".rtf":
        raw = _rtf_text(raw)
    return {"type": "text", "content": raw[:MAX_CHARS], "is_image": False, "filename": filename}
