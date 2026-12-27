"""Live quiz: host a quiz game, join by code, answer, and watch the board.

Players poll the state endpoint. Answers are scored on the server with a
speed bonus. No WebSocket, external service, or AI key is involved.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import models
from app.api import ai as ai_api
from app.accounts.auth import require_user
from app.db import get_db
from app.deps import optional_user
from app.schemas import (
    LiveAnswerIn,
    LiveJoinIn,
    LiveSessionIn,
    LiveSessionPatchIn,
)
from app.services import live_quiz as svc
from app.services.live_quiz import new_id
from app.services.quizzes import question_to_dict

log = logging.getLogger("quizforge.live_quiz")
router = APIRouter(prefix="/api/v1/live-quiz", tags=["live-quiz"])


def _session(db: Session, code: str) -> models.LiveSession:
    value = svc.clean_text(code, 20).upper()
    session = db.scalar(
        select(models.LiveSession).where(models.LiveSession.join_code == value)
    )
    if session is None:
        raise HTTPException(status_code=404, detail="No live quiz with that code")
    return session


def _host_session(db: Session, code: str, user: models.User) -> models.LiveSession:
    session = _session(db, code)
    if session.host_id != user.id:
        raise HTTPException(status_code=403, detail="Only the host can do that")
    return session


def _player(
    db: Session, session: models.LiveSession, token: str
) -> models.LivePlayer:
    value = svc.clean_text(token, 80)
    player = db.scalar(
        select(models.LivePlayer).where(
            models.LivePlayer.session_id == session.id,
            models.LivePlayer.token == value,
        )
    )
    if player is None:
        raise HTTPException(status_code=404, detail="Player not found in this game")
    if player.status != "joined":
        raise HTTPException(status_code=403, detail="You were removed from this game")
    return player


def _state(
    db: Session,
    session: models.LiveSession,
    viewer: models.User | None,
    player: models.LivePlayer | None,
) -> dict:
    return svc.state_json(db, session, viewer, player)


def _choice_valid(question: dict, choice) -> bool:
    qtype = question.get("type")
    if qtype in {"mcq", "tf"}:
        return (isinstance(choice, int) and not isinstance(choice, bool)) or (
            isinstance(choice, str) and choice.strip().isdigit()
        )
    if qtype == "multiselect":
        if isinstance(choice, str):
            return all(part.strip().isdigit() for part in choice.split(",") if part.strip())
        return isinstance(choice, list) and all(
            isinstance(item, int) and not isinstance(item, bool) for item in choice
        )
    return isinstance(choice, (str, int)) and not isinstance(choice, bool)


@router.get("/mine")
def my_sessions(
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    hosted = list(
        db.scalars(
            select(models.LiveSession)
            .where(models.LiveSession.host_id == user.id)
            .order_by(models.LiveSession.created_at.desc())
            .limit(30)
        ).all()
    )
    joined_sessions = list(
        db.scalars(
            select(models.LiveSession)
            .join(models.LivePlayer, models.LivePlayer.session_id == models.LiveSession.id)
            .where(
                models.LivePlayer.user_id == user.id,
                models.LivePlayer.status == "joined",
            )
            .order_by(models.LiveSession.created_at.desc())
            .limit(30)
        ).all()
    )
    seen = {session.id for session in hosted}
    joined = [session for session in joined_sessions if session.id not in seen]
    return {
        "hosted": [svc.session_summary(db, session, now) for session in hosted],
        "joined": [svc.session_summary(db, session, now) for session in joined],
    }


@router.post("")
def create_session(
    data: LiveSessionIn,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "live-quiz-create", limit=60)
    quiz = None
    if data.quizId:
        quiz = db.scalar(
            select(models.Quiz)
            .options(selectinload(models.Quiz.questions), selectinload(models.Quiz.owner))
            .where(models.Quiz.id == data.quizId.strip()[:80])
        )
        if quiz is not None and quiz.owner_id != user.id and not quiz.is_public and not user.is_admin:
            raise HTTPException(status_code=403, detail="That quiz is private")
    raw_questions = data.questions
    if not raw_questions and quiz is not None:
        raw_questions = [question_to_dict(question) for question in quiz.questions]
    questions = svc.snapshot_questions(raw_questions)
    if not questions:
        raise HTTPException(
            status_code=400,
            detail="That quiz has no questions Live Quiz can run. Use multiple choice, true/false, multi-select, or short-answer questions.",
        )
    title = svc.clean_text(data.title, 200) or (quiz.title if quiz is not None else "Live quiz")
    session = models.LiveSession(
        id=new_id("live"),
        host_id=user.id,
        quiz_id=quiz.id if quiz is not None else None,
        quiz_title=title[:200],
        join_code=svc.new_join_code(db),
        status="lobby",
        questions=questions,
        current_index=-1,
        question_seconds=int(data.questionSeconds or 20),
        revealed=False,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return _state(db, session, user, None)


@router.post("/join")
def join_session(
    data: LiveJoinIn,
    request: Request,
    viewer: models.User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "live-quiz-join", limit=90)
    session = _session(db, data.code)
    if session.status not in {"lobby", "active"}:
        raise HTTPException(status_code=400, detail="This game has ended")
    now = datetime.now(timezone.utc)

    token = svc.clean_text(data.playerToken, 80)
    if token:
        existing = db.scalar(
            select(models.LivePlayer).where(
                models.LivePlayer.session_id == session.id,
                models.LivePlayer.token == token,
            )
        )
        if existing is not None:
            if existing.status != "joined":
                raise HTTPException(status_code=403, detail="You were removed from this game")
            existing.last_seen_at = now
            db.commit()
            return {"token": existing.token, "state": _state(db, session, viewer, existing)}

    if viewer is not None:
        existing = db.scalar(
            select(models.LivePlayer).where(
                models.LivePlayer.session_id == session.id,
                models.LivePlayer.user_id == viewer.id,
            )
        )
        if existing is not None:
            if existing.status != "joined":
                raise HTTPException(status_code=403, detail="You were removed from this game")
            existing.last_seen_at = now
            existing.name = (viewer.display_name or viewer.username)[:80]
            db.commit()
            return {"token": existing.token, "state": _state(db, session, viewer, existing)}
        name = (viewer.display_name or viewer.username)[:80]
    else:
        name = svc.clean_text(data.name, 80)
        if not name:
            raise HTTPException(status_code=400, detail="Enter a name to join")

    player = models.LivePlayer(
        session_id=session.id,
        user_id=viewer.id if viewer is not None else None,
        name=name,
        token=secrets.token_urlsafe(24),
        status="joined",
        last_seen_at=now,
    )
    db.add(player)
    db.commit()
    db.refresh(player)
    return {"token": player.token, "state": _state(db, session, viewer, player)}


@router.get("/{code}/state")
def session_state(
    code: str,
    playerToken: str = Query(default="", max_length=80),
    viewer: models.User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    session = _session(db, code)
    player = None
    token = svc.clean_text(playerToken, 80)
    if token:
        player = db.scalar(
            select(models.LivePlayer).where(
                models.LivePlayer.session_id == session.id,
                models.LivePlayer.token == token,
            )
        )
        if player is not None and player.status == "joined":
            player.last_seen_at = datetime.now(timezone.utc)
            db.commit()
    return _state(db, session, viewer, player)


@router.post("/{code}/answer")
def submit_answer(
    code: str,
    data: LiveAnswerIn,
    request: Request,
    viewer: models.User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "live-quiz-answer", limit=600)
    session = _session(db, code)
    player = _player(db, session, data.playerToken)
    if session.status != "active":
        raise HTTPException(status_code=400, detail="The game is not accepting answers")
    if data.questionIndex != int(session.current_index):
        raise HTTPException(status_code=400, detail="That question is no longer open")
    if session.revealed:
        raise HTTPException(status_code=400, detail="This question has already been revealed")
    index = int(session.current_index)
    question = (session.questions or [])[index]
    if not _choice_valid(question, data.choice):
        raise HTTPException(status_code=400, detail="Choose an answer first")

    existing = db.scalar(
        select(models.LiveAnswer).where(
            models.LiveAnswer.player_id == player.id,
            models.LiveAnswer.question_index == index,
        )
    )
    if existing is not None:
        return {
            "alreadyAnswered": True,
            "correct": bool(existing.correct),
            "points": int(existing.points or 0),
            "score": int(player.score or 0),
            "answer": {
                "questionIndex": existing.question_index,
                "choice": existing.choice,
                "correct": bool(existing.correct),
                "points": int(existing.points or 0),
                "elapsedMs": int(existing.elapsed_ms or 0),
                "answeredAt": svc.iso(existing.answered_at),
            },
        }

    now = datetime.now(timezone.utc)
    started = svc.as_utc(session.question_started_at)
    elapsed_ms = int(max(0.0, (now - started).total_seconds() * 1000)) if started else 0
    correct, points = svc.grade(
        question, data.choice, elapsed_ms, int(session.question_seconds or 20)
    )
    answer = models.LiveAnswer(
        session_id=session.id,
        player_id=player.id,
        question_index=index,
        choice=data.choice,
        correct=correct,
        points=points,
        elapsed_ms=elapsed_ms,
        answered_at=now,
    )
    player.score = int(player.score or 0) + points
    player.last_seen_at = now
    db.add(answer)
    db.commit()
    db.refresh(answer)
    return {
        "alreadyAnswered": False,
        "correct": correct,
        "points": points,
        "score": int(player.score or 0),
        "answer": {
            "questionIndex": answer.question_index,
            "choice": answer.choice,
            "correct": bool(answer.correct),
            "points": int(answer.points or 0),
            "elapsedMs": int(answer.elapsed_ms or 0),
            "answeredAt": svc.iso(answer.answered_at),
        },
    }


@router.patch("/{code}")
def patch_session(
    code: str,
    data: LiveSessionPatchIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    session = _host_session(db, code, user)
    if session.status != "lobby":
        raise HTTPException(status_code=400, detail="Question time can only change in the lobby")
    session.question_seconds = int(data.questionSeconds)
    db.commit()
    return _state(db, session, user, None)


@router.post("/{code}/start")
def start_session(
    code: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    session = _host_session(db, code, user)
    if session.status != "lobby":
        raise HTTPException(status_code=400, detail="This game has already started")
    if not session.questions:
        raise HTTPException(status_code=400, detail="This game has no questions")
    now = datetime.now(timezone.utc)
    session.status = "active"
    session.current_index = 0
    session.question_started_at = now
    session.revealed = False
    session.started_at = now
    db.commit()
    return _state(db, session, user, None)


@router.post("/{code}/next")
def next_question(
    code: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    session = _host_session(db, code, user)
    if session.status != "active":
        raise HTTPException(status_code=400, detail="The game is not running")
    now = datetime.now(timezone.utc)
    if int(session.current_index) + 1 >= len(session.questions or []):
        session.status = "finished"
        session.ended_at = now
        session.revealed = True
    else:
        session.current_index = int(session.current_index) + 1
        session.question_started_at = now
        session.revealed = False
    db.commit()
    return _state(db, session, user, None)


@router.post("/{code}/reveal")
def reveal_question(
    code: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    session = _host_session(db, code, user)
    if session.status != "active":
        raise HTTPException(status_code=400, detail="The game is not running")
    session.revealed = True
    db.commit()
    return _state(db, session, user, None)


@router.post("/{code}/finish")
def finish_session(
    code: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    session = _host_session(db, code, user)
    if session.status != "finished":
        session.status = "finished"
        session.ended_at = datetime.now(timezone.utc)
        session.revealed = True
        db.commit()
    return _state(db, session, user, None)


@router.post("/{code}/players/{player_id}/remove")
def remove_player(
    code: str,
    player_id: int,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    session = _host_session(db, code, user)
    player = db.get(models.LivePlayer, player_id)
    if player is None or player.session_id != session.id:
        raise HTTPException(status_code=404, detail="Player not found")
    player.status = "removed"
    db.commit()
    return {"ok": True}


@router.delete("/{code}")
def delete_session(
    code: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    session = _host_session(db, code, user)
    db.delete(session)
    db.commit()
    return {"ok": True}
