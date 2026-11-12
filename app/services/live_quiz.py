"""Live quiz helpers: question snapshots, grading, scoring, and state JSON.

The game runs entirely on the local server. Players poll the state endpoint,
answer through a per-player token, and the host advances questions. There is
no WebSocket, external realtime service, or AI key involved.
"""

from __future__ import annotations

import math
import re
import secrets
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models

JOIN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no I/O/0/1 confusion
PLAYABLE_TYPES = {"mcq", "tf", "multiselect", "fill", "short", "numeric", "cloze"}
TEXT_TYPES = {"fill", "short", "numeric", "cloze"}
MAX_QUESTIONS = 100
ONLINE_WINDOW_SECONDS = 45


def new_id(prefix: str = "live") -> str:
    return f"{prefix}_{secrets.token_urlsafe(12)}"


def clean_text(value: Any, limit: int = 10_000) -> str:
    if value is None:
        return ""
    return re.sub(r"[ \t]+", " ", str(value)).strip()[:limit]


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def iso(value: datetime | None) -> str | None:
    value = as_utc(value)
    return value.isoformat() if value else None


def _code(length: int = 6) -> str:
    return "".join(secrets.choice(JOIN_ALPHABET) for _ in range(length))


def new_join_code(db: Session, length: int = 6) -> str:
    for _ in range(10):
        candidate = _code(length)
        if not db.scalar(
            select(models.LiveSession.id).where(models.LiveSession.join_code == candidate)
        ):
            return candidate
    return _code(8)


def _normal_text(value: Any) -> str:
    text = clean_text(value, 500).casefold().strip("\"'")
    text = re.sub(r"\s+", " ", text)
    if text.endswith(".") and not text.endswith(".."):
        text = text[:-1].strip()
    return text


def _as_int(value: Any) -> int | None:
    try:
        if isinstance(value, bool):
            return int(value)
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _accepted_texts(raw: dict, qtype: str) -> list[str]:
    options = [clean_text(item, 500) for item in raw.get("options") or [] if clean_text(item, 500)]
    if options:
        return options[:20]
    correct = raw.get("correct")
    if qtype == "fill" and (correct is None or str(correct).strip() in {"", "0"}):
        return []
    if isinstance(correct, (list, tuple)):
        return [clean_text(item, 500) for item in correct if clean_text(item, 500)][:20]
    text = clean_text(correct, 500)
    return [text] if text else []


def normalize_question(raw: dict) -> dict | None:
    """Normalise a stored or client question into a live-playable shape.

    Returns ``None`` when the question cannot be run as a single live item
    (for example ordering/matching questions or an MCQ with no valid answer).
    """
    if not isinstance(raw, dict):
        return None
    qtype = str(raw.get("type") or raw.get("qtype") or "mcq").strip().lower()
    prompt = clean_text(raw.get("q") or raw.get("prompt") or raw.get("question"), 2_000)
    if not prompt or qtype not in PLAYABLE_TYPES:
        return None
    options = [clean_text(item, 500) for item in raw.get("options") or [] if clean_text(item, 500)]
    correct = raw.get("correct")
    image = clean_text(raw.get("image"), 500)
    explanation = clean_text(raw.get("explanation"), 5_000)

    if qtype == "tf":
        options = ["True", "False"]
        if isinstance(correct, bool):
            index = 0 if correct else 1
        else:
            number = _as_int(correct)
            if number in (0, 1):
                index = number
            else:
                text = _normal_text(correct)
                index = 0 if text in {"true", "t", "yes", "y", "1"} else 1
        correct = index
    elif qtype == "mcq":
        if len(options) < 2:
            return None
        index = _as_int(correct)
        if index is None:
            wanted = _normal_text(correct)
            index = next(
                (position for position, option in enumerate(options) if _normal_text(option) == wanted),
                None,
            )
        if index is None or index < 0 or index >= len(options):
            return None
        correct = index
    elif qtype == "multiselect":
        if len(options) < 2:
            return None
        parts: list[Any]
        if isinstance(correct, str):
            parts = [part for part in correct.split(",") if part.strip()]
        elif isinstance(correct, (list, tuple)):
            parts = list(correct)
        else:
            return None
        picked: set[int] = set()
        for part in parts:
            index = _as_int(part)
            if index is None:
                wanted = _normal_text(part)
                index = next(
                    (
                        position
                        for position, option in enumerate(options)
                        if _normal_text(option) == wanted
                    ),
                    None,
                )
            if index is None or index < 0 or index >= len(options):
                return None
            picked.add(index)
        if not picked:
            return None
        correct = sorted(picked)
    else:  # fill / short / numeric / cloze
        accepted = _accepted_texts(raw, qtype)
        if not accepted:
            return None
        options = []
        correct = accepted[0]

    data: dict[str, Any] = {
        "q": prompt,
        "type": qtype,
        "options": options,
        "correct": correct,
        "explanation": explanation,
        "image": image,
    }
    if qtype in TEXT_TYPES:
        data["accepted"] = _accepted_texts(raw, qtype)
    return data


def snapshot_questions(raw_questions: Any) -> list[dict]:
    if not isinstance(raw_questions, list):
        return []
    out: list[dict] = []
    for raw in raw_questions[:MAX_QUESTIONS]:
        question = normalize_question(raw)
        if question is not None:
            out.append(question)
    return out


def answer_matches(question: dict, choice: Any) -> bool:
    qtype = question.get("type")
    correct = question.get("correct")
    if qtype in {"mcq", "tf"}:
        value = _as_int(choice)
        return value is not None and value == correct
    if qtype == "multiselect":
        if isinstance(choice, str):
            parts: list[Any] = [part for part in choice.split(",") if part.strip()]
        elif isinstance(choice, (list, tuple)):
            parts = list(choice)
        else:
            return False
        picked: set[int] = set()
        for part in parts:
            value = _as_int(part)
            if value is None:
                return False
            picked.add(value)
        return picked == set(correct or [])
    if qtype in TEXT_TYPES:
        if isinstance(choice, (list, tuple, dict)):
            return False
        if qtype == "numeric":
            try:
                wanted = float(str(correct).strip())
                got = float(str(choice).strip())
                if math.isclose(got, wanted, rel_tol=1e-9, abs_tol=1e-9):
                    return True
            except (TypeError, ValueError):
                pass
        accepted = {
            _normal_text(item) for item in (question.get("accepted") or [])
        }
        return _normal_text(choice) in accepted
    return False


def grade(question: dict, choice: Any, elapsed_ms: int, question_seconds: int) -> tuple[bool, int]:
    """Return ``(correct, points)``; correct answers earn 1000 + up to 500 speed."""
    if not answer_matches(question, choice):
        return False, 0
    total = max(1, int(question_seconds)) * 1000
    elapsed = max(0, min(int(elapsed_ms), total))
    ratio = 1.0 - (elapsed / total)
    return True, 1000 + int(round(500 * max(0.0, min(1.0, ratio))))


def question_for_client(
    question: dict, index: int, total: int, reveal: bool
) -> dict:
    payload: dict[str, Any] = {
        "index": index,
        "total": total,
        "q": question.get("q") or "",
        "type": question.get("type") or "mcq",
        "options": list(question.get("options") or []),
        "image": question.get("image") or "",
    }
    if reveal:
        payload["correct"] = question.get("correct")
        payload["accepted"] = list(question.get("accepted") or [])
        payload["explanation"] = question.get("explanation") or ""
    return payload


def player_json(player: models.LivePlayer, now: datetime, include_token: bool = False) -> dict:
    last_seen = as_utc(player.last_seen_at)
    data = {
        "id": player.id,
        "name": player.name,
        "userId": player.user_id,
        "score": int(player.score or 0),
        "status": player.status,
        "online": bool(
            player.status == "joined"
            and last_seen
            and (now - last_seen).total_seconds() <= ONLINE_WINDOW_SECONDS
        ),
        "joinedAt": iso(player.joined_at),
        "lastSeenAt": iso(player.last_seen_at),
    }
    if include_token:
        data["token"] = player.token
    return data


def ranked_players(db: Session, session_id: str) -> list[models.LivePlayer]:
    return list(
        db.scalars(
            select(models.LivePlayer)
            .where(
                models.LivePlayer.session_id == session_id,
                models.LivePlayer.status == "joined",
            )
            .order_by(
                models.LivePlayer.score.desc(),
                models.LivePlayer.joined_at.asc(),
                models.LivePlayer.id.asc(),
            )
        ).all()
    )


def leaderboard(db: Session, session_id: str, viewer_player_id: int | None = None) -> list[dict]:
    rows = ranked_players(db, session_id)
    return [
        {
            "rank": position + 1,
            "playerId": player.id,
            "name": player.name,
            "score": int(player.score or 0),
            "isYou": viewer_player_id is not None and player.id == viewer_player_id,
        }
        for position, player in enumerate(rows[:20])
    ]


def player_rank(db: Session, session_id: str, player_id: int) -> tuple[int | None, int]:
    rows = ranked_players(db, session_id)
    for position, player in enumerate(rows):
        if player.id == player_id:
            return position + 1, len(rows)
    return None, len(rows)


def answer_counts(db: Session, session: models.LiveSession, index: int) -> list[int] | None:
    if index < 0 or index >= len(session.questions or []):
        return None
    question = session.questions[index]
    if question.get("type") not in {"mcq", "tf", "multiselect"}:
        return None
    counts = [0] * len(question.get("options") or [])
    rows = db.scalars(
        select(models.LiveAnswer).where(
            models.LiveAnswer.session_id == session.id,
            models.LiveAnswer.question_index == index,
        )
    ).all()
    for row in rows:
        choice = row.choice
        values = choice if isinstance(choice, list) else [choice]
        for value in values:
            number = _as_int(value)
            if number is not None and 0 <= number < len(counts):
                counts[number] += 1
    return counts


def session_summary(
    db: Session, session: models.LiveSession, now: datetime | None = None
) -> dict:
    now = now or datetime.now(timezone.utc)
    player_count = int(
        db.scalar(
            select(func.count())
            .select_from(models.LivePlayer)
            .where(
                models.LivePlayer.session_id == session.id,
                models.LivePlayer.status == "joined",
            )
        )
        or 0
    )
    online_count = 0
    for player in db.scalars(
        select(models.LivePlayer).where(
            models.LivePlayer.session_id == session.id,
            models.LivePlayer.status == "joined",
        )
    ).all():
        last_seen = as_utc(player.last_seen_at)
        if last_seen and (now - last_seen).total_seconds() <= ONLINE_WINDOW_SECONDS:
            online_count += 1
    host = db.get(models.User, session.host_id)
    return {
        "id": session.id,
        "code": session.join_code,
        "quizTitle": session.quiz_title,
        "status": session.status,
        "questionCount": len(session.questions or []),
        "questionSeconds": int(session.question_seconds or 20),
        "playerCount": player_count,
        "onlineCount": online_count,
        "host": None
        if host is None
        else {"id": host.id, "name": host.display_name or host.username, "username": host.username},
        "createdAt": iso(session.created_at),
        "startedAt": iso(session.started_at),
        "endedAt": iso(session.ended_at),
    }


def state_json(
    db: Session,
    session: models.LiveSession,
    viewer: models.User | None,
    player: models.LivePlayer | None,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    is_host = viewer is not None and viewer.id == session.host_id
    questions = session.questions or []
    status = session.status
    current_index = int(session.current_index if session.current_index is not None else -1)
    question_payload = None
    reveal = False
    seconds_remaining = 0
    deadline = None
    if status == "active" and 0 <= current_index < len(questions):
        question = questions[current_index]
        started = as_utc(session.question_started_at)
        seconds = max(1, int(session.question_seconds or 20))
        remaining = 0
        expired = False
        if started is not None:
            elapsed = max(0.0, (now - started).total_seconds())
            remaining = max(0, int(math.ceil(seconds - elapsed)))
            expired = remaining <= 0
            deadline = started.timestamp() + seconds
        reveal = bool(session.revealed) or expired
        seconds_remaining = remaining
        question_payload = question_for_client(question, current_index, len(questions), reveal)
        if deadline is not None:
            question_payload["deadline"] = deadline
        question_payload["secondsRemaining"] = remaining
        question_payload["revealed"] = reveal

    my_answer = None
    if player is not None and 0 <= current_index < len(questions):
        answer = db.scalar(
            select(models.LiveAnswer).where(
                models.LiveAnswer.player_id == player.id,
                models.LiveAnswer.question_index == current_index,
            )
        )
        if answer is not None:
            my_answer = {
                "questionIndex": answer.question_index,
                "choice": answer.choice,
                "correct": bool(answer.correct),
                "points": int(answer.points or 0),
                "elapsedMs": int(answer.elapsed_ms or 0),
                "answeredAt": iso(answer.answered_at),
            }

    counts = answer_counts(db, session, current_index) if (is_host or reveal) else None
    answered_count = int(
        db.scalar(
            select(func.count())
            .select_from(models.LiveAnswer)
            .where(
                models.LiveAnswer.session_id == session.id,
                models.LiveAnswer.question_index == current_index,
            )
        )
        or 0
    )
    players = ranked_players(db, session.id)
    answered_ids = {
        answer.player_id
        for answer in db.scalars(
            select(models.LiveAnswer).where(
                models.LiveAnswer.session_id == session.id,
                models.LiveAnswer.question_index == current_index,
            )
        ).all()
    }
    board = leaderboard(db, session.id, player.id if player else None)
    rank = None
    total_players = len(players)
    if player is not None:
        for position, row in enumerate(players):
            if row.id == player.id:
                rank = position + 1
                break
    host = db.get(models.User, session.host_id)

    return {
        "session": {
            "id": session.id,
            "code": session.join_code,
            "quizTitle": session.quiz_title,
            "status": status,
            "currentIndex": current_index,
            "questionCount": len(questions),
            "questionSeconds": int(session.question_seconds or 20),
            "revealed": reveal,
            "isHost": is_host,
            "host": None
            if host is None
            else {
                "id": host.id,
                "name": host.display_name or host.username,
                "username": host.username,
            },
            "startedAt": iso(session.started_at),
            "endedAt": iso(session.ended_at),
            "createdAt": iso(session.created_at),
        },
        "question": question_payload,
        "answer": my_answer,
        "answerCounts": counts,
        "answeredCount": answered_count,
        "playerCount": total_players,
        "players": [
            {**player_json(row, now), "answered": row.id in answered_ids}
            for row in players
        ]
        if is_host
        else [],
        "leaderboard": board,
        "player": None
        if player is None
        else {
            **player_json(player, now),
            "rank": rank,
            "totalPlayers": total_players,
        },
        "serverTime": iso(now),
    }
