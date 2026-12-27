"""Server-side Open Graph / social share cards (1200x630 PNG).

Renders branded QuizForge cards with Pillow so shared links on WhatsApp,
Discord, X, Telegram, etc. show a rich preview, and learners can post a
"result card" of their score.

Fonts are the bundled OFL brand fonts (Playfair Display, DM Sans) with a
graceful fallback to common system fonts and finally Pillow's built-in font,
so card rendering never blocks the app when a font file is missing.
"""

from __future__ import annotations

import io
import logging
import re
from collections import OrderedDict
from pathlib import Path
from typing import Any

from app.config import settings

log = logging.getLogger("quizforge.og")

WIDTH = 1200
HEIGHT = 630
MAX_CACHE = 128

BG = (13, 13, 18)
BG_DEEP = (7, 7, 10)
GRID = (21, 21, 26)
GOLD = (240, 202, 85)
GOLD_DIM = (200, 168, 75)
GOLD_LINE = (62, 55, 33)
MUTED = (140, 133, 120)
TEXT = (240, 236, 222)

_FONT_DIR = Path(__file__).resolve().parents[2] / "website" / "static" / "fonts"

_SYSTEM_FONTS = {
    "serif": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    "sans": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ],
    "sans_bold": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ],
}

_FONT_CACHE: dict[tuple, Any] = {}
_CARD_CACHE: "OrderedDict[tuple, bytes]" = OrderedDict()


def pillow_available() -> bool:
    try:
        import PIL  # noqa: F401

        return True
    except Exception:
        return False


def _clean(value: Any, limit: int = 120) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _load_font(path: str, size: int) -> Any:
    from PIL import ImageFont

    return ImageFont.truetype(path, size)


def _font(family: str, size: int, weight: int = 400) -> Any:
    """Return a cached Pillow font, falling back through the font chain."""
    size = max(8, int(size))
    weight = max(100, min(900, int(weight)))
    key = (family, size, weight)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]

    from PIL import ImageFont

    font = None
    if family == "serif" and (_FONT_DIR / "PlayfairDisplay.ttf").exists():
        try:
            font = _load_font(str(_FONT_DIR / "PlayfairDisplay.ttf"), size)
            _set_axes(font, [weight])
        except Exception:
            font = None
    elif family in ("sans", "sans_bold") and (_FONT_DIR / "DMSans.ttf").exists():
        try:
            font = _load_font(str(_FONT_DIR / "DMSans.ttf"), size)
            _set_axes(font, [14, weight if family == "sans_bold" else max(400, weight)])
        except Exception:
            font = None

    if font is None:
        candidates = _SYSTEM_FONTS.get(family) or _SYSTEM_FONTS["sans_bold"]
        for path in candidates:
            if Path(path).exists():
                try:
                    font = _load_font(path, size)
                    break
                except Exception:
                    continue

    if font is None:
        try:
            font = ImageFont.load_default(size=size)
        except Exception:
            font = ImageFont.load_default()

    _FONT_CACHE[key] = font
    return font


def _set_axes(font: Any, values: list[int]) -> None:
    try:
        font.set_variation_by_axes(values)
    except Exception:
        pass  # non-variable font build / Pillow without variation support


def _wrap(draw: Any, text: str, font: Any, max_width: int) -> list[str]:
    words = str(text or "").split()
    if not words:
        return []
    lines: list[str] = []
    current = ""
    for word in words:
        trial = (current + " " + word).strip()
        if not current or draw.textlength(trial, font=font) <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _fit_text(
    draw: Any,
    text: str,
    family: str,
    weight: int,
    max_size: int,
    min_size: int,
    max_width: int,
    max_lines: int,
) -> tuple[Any, list[str]]:
    size = max_size
    while size >= min_size:
        font = _font(family, size, weight)
        lines = _wrap(draw, text, font, max_width)
        if len(lines) <= max_lines:
            return font, lines
        size -= 4
    font = _font(family, min_size, weight)
    lines = _wrap(draw, text, font, max_width)[:max_lines]
    if lines:
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return font, lines


def _base_card() -> tuple[Any, Any]:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(img)

    # Subtle grid, matching the app shell background.
    for x in range(0, WIDTH + 1, 48):
        draw.line([(x, 0), (x, HEIGHT)], fill=GRID, width=1)
    for y in range(0, HEIGHT + 1, 48):
        draw.line([(0, y), (WIDTH, y)], fill=GRID, width=1)

    # Top + bottom accent rails and an inset frame.
    draw.rectangle([0, 0, WIDTH, 6], fill=GOLD)
    draw.rounded_rectangle([28, 28, WIDTH - 28, HEIGHT - 28], radius=18, outline=GOLD_LINE, width=2)
    return img, draw


def _wordmark(draw: Any) -> None:
    draw.text((64, 60), "QuizForge", font=_font("serif", 34, 800), fill=GOLD)


def _chip(draw: Any, text: str, right: int, y: int) -> None:
    label = _clean(text, 32).upper() or "QUIZ"
    font = _font("sans_bold", 20, 700)
    width = int(draw.textlength(label, font=font))
    pad_x, pad_y = 18, 10
    x0 = right - width - pad_x * 2
    draw.rounded_rectangle(
        [x0, y, right, y + 44], radius=22, outline=GOLD_LINE, width=2, fill=BG_DEEP
    )
    draw.text((x0 + pad_x, y + pad_y), label, font=font, fill=GOLD_DIM)


def _truncate(draw: Any, text: str, font: Any, max_width: int) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    trimmed = text
    while trimmed and draw.textlength(trimmed + "…", font=font) > max_width:
        trimmed = trimmed[:-1]
    return trimmed.rstrip() + "…"


def _footer(draw: Any, text: str, max_width: int | None = None) -> None:
    draw.rectangle([64, HEIGHT - 68, 68, HEIGHT - 40], fill=GOLD)  # accent tick
    font = _font("sans", 22, 500)
    label = _truncate(draw, text, font, max_width or (WIDTH - 160))
    draw.text((80, HEIGHT - 62), label, font=font, fill=MUTED)


def _cached(key: tuple, builder) -> bytes:
    if key in _CARD_CACHE:
        _CARD_CACHE.move_to_end(key)
        return _CARD_CACHE[key]
    data = builder()
    _CARD_CACHE[key] = data
    if len(_CARD_CACHE) > MAX_CACHE:
        _CARD_CACHE.popitem(last=False)
    return data


def brand_host() -> str:
    return (
        str(settings.app_base_url or "")
        .replace("https://", "")
        .replace("http://", "")
        .rstrip("/")
    ) or "quizforge.tunnelmy.app"


def render_brand_card() -> bytes:
    """Default site-wide card for the home page and non-quiz routes."""

    def build() -> bytes:
        from PIL import Image  # noqa: F401  (ensures Pillow is importable)

        img, draw = _base_card()
        _wordmark(draw)
        _chip(draw, "41 study tools", WIDTH - 64, 58)

        font, lines = _fit_text(
            draw, "Turn anything you study into a quiz.", "serif", 900, 86, 54, WIDTH - 128, 2
        )
        line_height = int(font.size * 1.14) if hasattr(font, "size") else 96
        y = 188
        for line in lines:
            draw.text((64, y), line, font=font, fill=TEXT)
            y += line_height

        sub = "Quizzes · Flashcards · Exams · AI Tutor · Mind maps · Live games"
        draw.text((68, y + 22), _truncate(draw, sub, _font("sans", 27, 500), WIDTH - 128),
                  font=_font("sans", 27, 500), fill=MUTED)

        _footer(draw, f"Free forever · No ads · No paywall · {brand_host()}")
        out = io.BytesIO()
        img.save(out, format="PNG", optimize=True)
        return out.getvalue()

    return _cached(("brand",), build)


def render_quiz_card(
    quiz_id: str,
    title: str,
    category: str = "",
    author: str = "",
    question_count: int = 0,
    plays: int = 0,
    likes: int | None = None,
    updated_at: Any = None,
) -> bytes:
    """Return a 1200x630 PNG preview card for a shared quiz."""
    cleaned_title = _clean(title, 140) or "Untitled Quiz"
    cleaned_cat = _clean(category, 32) or "Quiz"
    cleaned_author = _clean(author, 40)
    q_count = int(question_count or 0)
    play_count = int(plays or 0)
    like_count = int(likes or 0)
    stamp = str(updated_at or "")

    def build() -> bytes:
        from PIL import Image

        img, draw = _base_card()
        _wordmark(draw)
        _chip(draw, cleaned_cat, WIDTH - 64, 58)

        font, lines = _fit_text(
            draw, cleaned_title, "serif", 900, 70, 40, WIDTH - 128, 3
        )
        line_height = int(font.size * 1.16) if hasattr(font, "size") else 60
        y = 172
        for line in lines:
            draw.text((64, y), line, font=font, fill=TEXT)
            y += line_height

        parts = []
        if q_count:
            parts.append(f"{q_count} question{'s' if q_count != 1 else ''}")
        if cleaned_author:
            parts.append(f"by @{cleaned_author}")
        if play_count:
            parts.append(f"{play_count} play{'s' if play_count != 1 else ''}")
        if like_count:
            parts.append(f"{like_count} like{'s' if like_count != 1 else ''}")
        meta = "  ·  ".join(parts) or "A free QuizForge quiz"
        _footer(draw, meta, WIDTH - 64 - 240 if q_count else None)

        # Best-score badge on the right.
        if q_count:
            badge = f"{q_count} Qs"
            font_b = _font("serif", 54, 800)
            bw = int(draw.textlength(badge, font=font_b))
            bx = WIDTH - 64 - bw
            draw.text((bx, HEIGHT - 124), badge, font=font_b, fill=GOLD)

        out = io.BytesIO()
        img.save(out, format="PNG", optimize=True)
        return out.getvalue()

    key = ("quiz", quiz_id, cleaned_title, cleaned_cat, cleaned_author, q_count, play_count, like_count, stamp)
    return _cached(key, build)


def render_result_card(
    quiz_id: str,
    title: str,
    score: int = 0,
    total: int = 0,
    player: str = "",
) -> bytes:
    """Return a 1200x630 PNG result card ('I scored X% — can you beat me?')."""
    cleaned_title = _clean(title, 140) or "Untitled Quiz"
    cleaned_player = _clean(player, 40)
    total_safe = max(0, min(10_000, int(total or 0)))
    score_safe = max(0, int(score or 0))
    if total_safe <= 0:
        pct = 0
    else:
        score_safe = min(score_safe, total_safe)
        pct = max(0, min(100, round(100 * score_safe / total_safe)))

    def build() -> bytes:
        from PIL import Image

        img, draw = _base_card()
        _wordmark(draw)
        _chip(draw, "Quiz Result", WIDTH - 64, 58)

        # Big percentage.
        pct_text = f"{pct}%"
        pct_font = _font("serif", 190, 900)
        draw.text((64, 118), pct_text, font=pct_font, fill=GOLD)
        if total_safe > 0:
            sub = f"{score_safe} / {total_safe} correct"
            draw.text((72, 366), sub, font=_font("sans_bold", 28, 700), fill=GOLD_DIM)

        # Quiz title under the score.
        font, lines = _fit_text(draw, cleaned_title, "serif", 700, 42, 26, WIDTH - 128, 2)
        line_height = int(font.size * 1.18) if hasattr(font, "size") else 44
        y = 424
        for line in lines:
            draw.text((64, y), line, font=font, fill=TEXT)
            y += line_height

        who = f"@{cleaned_player} · " if cleaned_player else ""
        _footer(draw, f"{who}Think you can beat it? Free quiz at QuizForge", WIDTH - 64 - 300)
        draw.text(
            (WIDTH - 300, HEIGHT - 62),
            brand_host()[:34],
            font=_font("sans_bold", 20, 700),
            fill=GOLD_DIM,
        )

        out = io.BytesIO()
        img.save(out, format="PNG", optimize=True)
        return out.getvalue()

    key = ("result", quiz_id, cleaned_title, pct, score_safe, total_safe, cleaned_player)
    return _cached(key, build)
