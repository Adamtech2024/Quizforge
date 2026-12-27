"""SPA shell rendering with per-page title and Open Graph / Twitter meta tags.

Kept free of FastAPI/Pydantic imports so it can be unit-tested in isolation.
"""

from __future__ import annotations

import html as _html
import re

from app.config import settings

SITE_TITLE = "QuizForge — Turn anything you study into a quiz"
SITE_DESCRIPTION = (
    "Paste notes, a PDF, or a link — QuizForge's AI turns it into quizzes, flashcards, "
    "and exams in seconds, then helps you master them with 54 free study tools. "
    "No ads, no paywall."
)


def index_path():
    return settings.base_dir / "website" / "templates" / "index.html"


def esc_attr(value: str) -> str:
    return _html.escape(str(value or ""), quote=True)


def meta_block(title: str, description: str, image: str, url: str, page_type: str = "website") -> str:
    t, d, i, u = esc_attr(title), esc_attr(description), esc_attr(image), esc_attr(url)
    return "\n".join(
        [
            f'<meta name="description" content="{d}">',
            '<meta property="og:site_name" content="QuizForge">',
            f'<meta property="og:type" content="{esc_attr(page_type)}">',
            f'<meta property="og:title" content="{t}">',
            f'<meta property="og:description" content="{d}">',
            f'<meta property="og:url" content="{u}">',
            f'<meta property="og:image" content="{i}">',
            '<meta property="og:image:width" content="1200">',
            '<meta property="og:image:height" content="630">',
            '<meta name="twitter:card" content="summary_large_image">',
            f'<meta name="twitter:title" content="{t}">',
            f'<meta name="twitter:description" content="{d}">',
            f'<meta name="twitter:image" content="{i}">',
        ]
    )


def render_index_html(
    *,
    title: str = SITE_TITLE,
    description: str = SITE_DESCRIPTION,
    image_path: str = "/api/v1/og/brand.png",
    path: str = "/",
    page_type: str = "website",
) -> str | None:
    """Return index.html with per-page title + social meta, or None if missing."""
    template = index_path()
    if not template.exists():
        return None
    base = str(settings.app_base_url or "").rstrip("/")
    page_path = path if path.startswith("/") else "/" + path
    url = base + page_path
    image = base + image_path
    body = template.read_text("utf-8")
    body = re.sub(
        r"<title>.*?</title>",
        f"<title>{esc_attr(title)}</title>",
        body,
        count=1,
        flags=re.S,
    )
    meta = meta_block(title, description, image, url, page_type)
    if "<!--QF_META-->" in body:
        body = body.replace("<!--QF_META-->", meta, 1)
    else:
        body = body.replace("</head>", meta + "\n</head>", 1)
    return body
