"""Google Classroom integration: connect, link, push assignments, pull grades.

Two-way flow on top of the existing local Classrooms feature:

  Connect  — a separate OAuth grant (offline refresh token) with Classroom
             scopes; plain login OAuth stays minimal.
  Link     — one local classroom maps to one Google Classroom course.
  Push     — post/update a local assignment as Google courseWork (with quiz
             link, due date and points), returning the Classroom link.
  Pull     — import the Google roster and sync completion state + grades back
             into local ClassroomSubmission rows.
  Unlink   — local data is never deleted; only the mappings go away.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.accounts.auth import require_user, resolve_session
from app.config import settings
from app.db import get_db
from app.accounts.oauth import (
    OAuthError,
    STATE_MAX_AGE,
    build_classroom_authorize_url,
    classroom_provider,
    classroom_redirect_uri,
    exchange_code_full,
    fetch_profile,
    refresh_access_token,
    state_matches,
    state_payload,
)
from app.security import sign_payload, verify_payload
from app.services import classrooms as cls_svc
from app.services import gclass
from app.services.gclass import GClassAPIError, GClassAuthError
from app.services.rate_limit import check_rate

log = logging.getLogger("quizforge.gclass")
router = APIRouter(prefix="/api/v1/gclass", tags=["gclass"])

GCLASS_COOKIE = "qf_gclass"
GCLASS_COOKIE_PATH = "/api/v1/gclass"
STATE_PURPOSE = "gclass"


# ───────────────────────────── helpers ─────────────────────────────


def _iso(value: datetime | None) -> str | None:
    return cls_svc._iso(value)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _redirect_success() -> RedirectResponse:
    response = RedirectResponse("/classrooms?gclass=connected", status_code=303)
    response.delete_cookie(GCLASS_COOKIE, path=GCLASS_COOKIE_PATH)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


def _redirect_error(message: str, *, clear_state: bool = False) -> RedirectResponse:
    response = RedirectResponse(f"/classrooms?gclass_error={quote(message)}", status_code=303)
    if clear_state:
        response.delete_cookie(GCLASS_COOKIE, path=GCLASS_COOKIE_PATH)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


def _connection(db: Session, user: models.User) -> models.GClassConnection | None:
    return db.scalar(
        select(models.GClassConnection).where(models.GClassConnection.user_id == user.id)
    )


def _require_connection(db: Session, user: models.User) -> models.GClassConnection:
    if classroom_provider() is None:
        raise HTTPException(
            status_code=503,
            detail="Google Classroom is not configured on this server.",
        )
    conn = _connection(db, user)
    if conn is None:
        raise HTTPException(
            status_code=409,
            detail="Connect Google Classroom first.",
        )
    if conn.status != "connected" or not conn.refresh_token:
        raise HTTPException(
            status_code=409,
            detail="Google Classroom needs to be reconnected.",
        )
    return conn


def _teacher_classroom(db: Session, user: models.User, classroom_id: str) -> models.Classroom:
    row = db.get(models.Classroom, classroom_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Classroom not found")
    if row.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Only the class teacher can do that")
    return row


def _assignment_for(
    db: Session, classroom: models.Classroom, assignment_id: str
) -> models.ClassroomAssignment:
    row = db.get(models.ClassroomAssignment, assignment_id)
    if row is None or row.classroom_id != classroom.id:
        raise HTTPException(status_code=404, detail="Assignment not found")
    return row


def _course_link(db: Session, classroom_id: str) -> models.GClassCourseLink | None:
    return db.scalar(
        select(models.GClassCourseLink).where(
            models.GClassCourseLink.classroom_id == classroom_id
        )
    )


def _require_course_link(db: Session, classroom_id: str) -> models.GClassCourseLink:
    link = _course_link(db, classroom_id)
    if link is None:
        raise HTTPException(
            status_code=409,
            detail="Link this class to a Google Classroom course first.",
        )
    return link


def _mark_reauth(db: Session, conn: models.GClassConnection) -> None:
    conn.status = "needs_reauth"
    conn.access_token = ""
    conn.updated_at = _now()
    db.commit()


def _google_error(db: Session, conn: models.GClassConnection, exc: GClassAPIError) -> HTTPException:
    if isinstance(exc, GClassAuthError):
        _mark_reauth(db, conn)
        return HTTPException(
            status_code=409,
            detail="Google Classroom access expired. Please reconnect your account.",
        )
    if exc.status_code == 403:
        return HTTPException(
            status_code=403,
            detail="Google Classroom refused that action. Make sure you teach that Google class and granted all requested permissions.",
        )
    if exc.status_code == 404:
        return HTTPException(status_code=404, detail=exc.message)
    return HTTPException(status_code=502, detail=exc.message)


async def _access_token(db: Session, conn: models.GClassConnection) -> str:
    """Return a valid access token, refreshing with the offline grant if needed."""
    if conn.status != "connected" or not conn.refresh_token:
        raise GClassAuthError("Reconnect Google Classroom to continue.")
    if conn.access_token and not gclass.token_needs_refresh(conn.token_expires_at):
        return conn.access_token
    provider = classroom_provider()
    if provider is None:
        raise GClassAPIError("Google Classroom is not configured on this server.", status_code=503)
    try:
        payload = await refresh_access_token(provider, conn.refresh_token)
    except OAuthError as exc:
        _mark_reauth(db, conn)
        raise GClassAuthError("Google Classroom access expired. Please reconnect your account.") from exc
    conn.access_token = str(payload.get("access_token") or "")
    conn.token_expires_at = gclass.expiry_from_now(payload.get("expires_in"))
    if payload.get("scope"):
        conn.scope = str(payload.get("scope"))[:4000]
    conn.updated_at = _now()
    db.commit()
    return conn.access_token


def _connection_json(conn: models.GClassConnection) -> dict:
    return {
        "connected": conn.status == "connected",
        "status": conn.status,
        "reauthRequired": conn.status != "connected",
        "email": conn.email,
        "name": conn.name,
        "googleUserId": conn.google_user_id,
        "connectedAt": _iso(conn.connected_at),
        "updatedAt": _iso(conn.updated_at),
    }


def _course_link_json(link: models.GClassCourseLink) -> dict:
    return {
        "classroomId": link.classroom_id,
        "courseId": link.course_id,
        "courseName": link.course_name,
        "courseSection": link.course_section,
        "enrollmentCode": link.enrollment_code,
        "alternateLink": link.alternate_link,
        "linkedAt": _iso(link.created_at),
        "updatedAt": _iso(link.updated_at),
    }


def _coursework_json(cw: models.GClassCourseworkLink) -> dict:
    return {
        "assignmentId": cw.assignment_id,
        "courseworkId": cw.coursework_id,
        "alternateLink": cw.alternate_link,
        "state": cw.state,
        "maxPoints": cw.max_points,
        "postedAt": _iso(cw.posted_at),
        "syncedAt": _iso(cw.synced_at),
    }


def _save_connection(
    db: Session,
    user: models.User,
    profile: dict,
    tokens: dict,
    scope: str,
) -> models.GClassConnection:
    conn = _connection(db, user)
    now = _now()
    if conn is None:
        conn = models.GClassConnection(user_id=user.id)
        db.add(conn)
    refresh = str(tokens.get("refresh_token") or "")
    conn.google_user_id = str(profile.get("id") or "")[:120]
    conn.email = str(profile.get("email") or "").strip().lower()[:255]
    conn.name = str(profile.get("name") or "").strip()[:160]
    conn.access_token = str(tokens.get("access_token") or "")
    conn.refresh_token = refresh or conn.refresh_token or ""
    conn.token_expires_at = gclass.expiry_from_now(tokens.get("expires_in"))
    conn.scope = str(tokens.get("scope") or scope or "")[:4000]
    conn.status = "connected"
    conn.connected_at = now
    conn.updated_at = now
    db.commit()
    db.refresh(conn)
    return conn


# ─────────────────────────── connection ───────────────────────────


@router.get("/status")
def gclass_status(
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    conn = _connection(db, user)
    links = db.scalars(
        select(models.GClassCourseLink).where(models.GClassCourseLink.user_id == user.id)
    ).all()
    return {
        "enabled": bool(settings.google_classroom_enabled),
        "configured": classroom_provider() is not None,
        "connected": bool(conn and conn.status == "connected"),
        "account": _connection_json(conn) if conn is not None else None,
        "links": {link.classroom_id: _course_link_json(link) for link in links},
    }


@router.get("/connect")
def gclass_connect(request: Request, db: Session = Depends(get_db)):
    """Start the Classroom OAuth grant. Browser navigation: cookie session."""
    check_rate(request, "gclass", limit=60)
    user, _ = resolve_session(db, request)
    if user is None:
        return RedirectResponse("/login?next=%2Fclassrooms", status_code=303)
    provider = classroom_provider()
    if provider is None:
        return _redirect_error("Google Classroom is not configured on this server.")
    state, challenge, payload = state_payload(STATE_PURPOSE, user.id)
    response = RedirectResponse(
        build_classroom_authorize_url(provider, state, challenge), status_code=303
    )
    response.set_cookie(
        GCLASS_COOKIE,
        sign_payload(payload, settings.session_secret),
        max_age=STATE_MAX_AGE,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path=GCLASS_COOKIE_PATH,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/callback")
async def gclass_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    db: Session = Depends(get_db),
):
    if error:
        return _redirect_error("Google Classroom connection was cancelled.", clear_state=True)
    provider = classroom_provider()
    if provider is None:
        return _redirect_error(
            "Google Classroom is not configured on this server.", clear_state=True
        )

    raw_state = request.cookies.get(GCLASS_COOKIE)
    payload = (
        verify_payload(raw_state, settings.session_secret, max_age=STATE_MAX_AGE)
        if raw_state
        else None
    )
    if not state_matches(payload, STATE_PURPOSE, state):
        return _redirect_error("That connection link expired. Please try again.", clear_state=True)
    if not code:
        return _redirect_error(
            "Google did not return an authorization code.", clear_state=True
        )

    user_id = payload.get("link_user_id")
    user = db.get(models.User, int(user_id)) if user_id else None
    if user is None or user.is_banned:
        return _redirect_error("Sign in again, then connect Google Classroom.", clear_state=True)

    try:
        tokens = await exchange_code_full(
            provider,
            code,
            str(payload.get("verifier") or ""),
            classroom_redirect_uri(),
        )
        access = str(tokens.get("access_token") or "")
        profile = await fetch_profile(provider, access)
        previous = _connection(db, user)
        if not tokens.get("refresh_token") and not (previous and previous.refresh_token):
            raise OAuthError(
                "Google did not return an offline token. Remove QuizForge from your "
                "Google account permissions and try connecting again.",
                "offline_missing",
            )
        _save_connection(db, user, profile, tokens, provider.scope)
    except OAuthError as exc:
        log.info("Google Classroom connect failed for user %s: %s", user.id, exc.message)
        return _redirect_error(exc.message, clear_state=True)
    except Exception:
        log.exception("Google Classroom callback failed for user %s", user.id)
        return _redirect_error("Could not connect Google Classroom. Please try again.", clear_state=True)
    return _redirect_success()


@router.post("/disconnect")
def gclass_disconnect(
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "gclass", limit=60)
    conn = _connection(db, user)
    if conn is None:
        return {"ok": True, "connected": False}
    links = db.scalars(
        select(models.GClassCourseLink).where(models.GClassCourseLink.user_id == user.id)
    ).all()
    for link in links:
        db.delete(link)
    db.flush()
    # Disconnecting Classroom also removes any opt-in scheduled-test imports
    # derived from that connection.
    from app.api.scheduled_tests import delete_user_scheduled_data

    delete_user_scheduled_data(db, user, delete_quizzes=False)
    db.delete(conn)
    db.commit()
    return {"ok": True, "connected": False}


# ───────────────────────────── courses ─────────────────────────────


@router.get("/courses")
async def gclass_courses(
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    conn = _require_connection(db, user)
    try:
        token = await _access_token(db, conn)
        rows = await gclass.list_courses(token)
    except GClassAPIError as exc:
        raise _google_error(db, conn, exc) from exc
    links = {
        link.course_id: link
        for link in db.scalars(
            select(models.GClassCourseLink).where(models.GClassCourseLink.user_id == user.id)
        ).all()
    }
    return {
        "courses": [
            {
                **course,
                "isOwner": bool(
                    course.get("ownerId") and course["ownerId"] == conn.google_user_id
                ),
                "linkedClassroomId": links[course["id"]].classroom_id
                if course["id"] in links
                else None,
            }
            for course in rows
        ]
    }


@router.post("/classrooms/{classroom_id}/link")
async def gclass_link_course(
    classroom_id: str,
    request: Request,
    payload: dict = Body(default={}),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "gclass", limit=90)
    classroom = _teacher_classroom(db, user, classroom_id)
    conn = _require_connection(db, user)
    course_id = re.sub(r"[^A-Za-z0-9_-]", "", str(payload.get("courseId") or ""))[:80]
    if not course_id:
        raise HTTPException(status_code=400, detail="Pick a Google Classroom course")
    try:
        token = await _access_token(db, conn)
        course = await gclass.get_course(token, course_id)
    except GClassAPIError as exc:
        raise _google_error(db, conn, exc) from exc

    link = _course_link(db, classroom.id)
    now = _now()
    if link is None:
        link = models.GClassCourseLink(
            classroom_id=classroom.id, user_id=user.id, course_id=course["id"]
        )
        db.add(link)
    elif link.course_id != course["id"]:
        # Relinking to a different Google course retires old mappings.
        for cw in db.scalars(
            select(models.GClassCourseworkLink).where(
                models.GClassCourseworkLink.course_link_id == link.id
            )
        ).all():
            db.delete(cw)
        for roster in db.scalars(
            select(models.GClassRosterLink).where(
                models.GClassRosterLink.course_link_id == link.id
            )
        ).all():
            db.delete(roster)
        db.flush()
    link.user_id = user.id
    link.course_id = course["id"]
    link.course_name = course["name"][:300]
    link.course_section = course["section"][:200]
    link.enrollment_code = course["enrollmentCode"][:40]
    link.alternate_link = course["alternateLink"]
    link.updated_at = now
    db.commit()
    db.refresh(link)
    return {"link": _course_link_json(link)}


@router.delete("/classrooms/{classroom_id}/link")
def gclass_unlink_course(
    classroom_id: str,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "gclass", limit=90)
    classroom = _teacher_classroom(db, user, classroom_id)
    link = _course_link(db, classroom.id)
    if link is not None:
        db.delete(link)
        db.commit()
    return {"ok": True, "linked": False}


# ────────────────────────── roster import ──────────────────────────


def _import_roster(
    db: Session,
    classroom: models.Classroom,
    link: models.GClassCourseLink,
    students: list[dict],
    *,
    commit: bool = True,
) -> dict:
    """Create/match local members for Google students and remember the mapping."""
    now = _now()
    members = list(
        db.scalars(
            select(models.ClassroomMember).where(
                models.ClassroomMember.classroom_id == classroom.id
            )
        ).all()
    )
    user_ids = [m.user_id for m in members if m.user_id is not None]
    users_by_id = (
        {
            u.id: u
            for u in db.scalars(select(models.User).where(models.User.id.in_(user_ids))).all()
        }
        if user_ids
        else {}
    )
    emails = {s["email"] for s in students if s.get("email")}
    users_by_email: dict[str, models.User] = {}
    if emails:
        for row in db.scalars(
            select(models.User).where(func.lower(models.User.email).in_(emails))
        ).all():
            if row.email:
                users_by_email[row.email.lower()] = row
                users_by_id[row.id] = row
    roster_links = {
        rl.google_user_id: rl
        for rl in db.scalars(
            select(models.GClassRosterLink).where(
                models.GClassRosterLink.course_link_id == link.id
            )
        ).all()
    }
    members_by_id = {m.id: m for m in members}
    by_user = {m.user_id: m for m in members if m.user_id is not None}
    name_counts: dict[str, int] = {}
    for member in members:
        name = cls_svc.member_name(
            member, users_by_id.get(member.user_id) if member.user_id else None
        )
        key = name.strip().lower()
        name_counts[key] = name_counts.get(key, 0) + 1
    manual_by_name = {
        (m.display_name or "").strip().lower(): m
        for m in members
        if m.user_id is None
        and (m.display_name or "").strip()
        and name_counts.get((m.display_name or "").strip().lower(), 0) == 1
    }

    created = 0
    matched = 0
    details: list[dict] = []
    for student in students:
        gid = str(student.get("userId") or "").strip()
        if not gid:
            continue
        email = str(student.get("email") or "").strip().lower()
        full_name = str(student.get("fullName") or "").strip()
        fallback = email.split("@")[0] if email else "Student"
        display = (full_name or fallback or "Student")[:80]

        existing_link = roster_links.get(gid)
        member = (
            members_by_id.get(existing_link.member_id)
            if existing_link is not None and existing_link.member_id
            else None
        )
        user = users_by_email.get(email) if email else None
        if member is None and user is not None:
            member = by_user.get(user.id)
        if member is None and user is None and full_name:
            member = manual_by_name.get(full_name.lower())

        was_created = False
        if member is None:
            member = models.ClassroomMember(
                classroom_id=classroom.id,
                user_id=user.id if user is not None else None,
                role="student",
                display_name=((user.display_name or user.username) if user else display)[:80],
            )
            db.add(member)
            db.flush()
            members_by_id[member.id] = member
            members.append(member)
            if user is not None:
                by_user[user.id] = member
            created += 1
            was_created = True
        else:
            matched += 1
            if user is not None and member.user_id is None:
                member.user_id = user.id
                by_user[user.id] = member
                member.display_name = (user.display_name or user.username or display)[:80]

        if existing_link is None:
            existing_link = models.GClassRosterLink(
                course_link_id=link.id,
                google_user_id=gid[:120],
            )
            db.add(existing_link)
            roster_links[gid] = existing_link
        existing_link.email = email[:255]
        existing_link.full_name = full_name[:160]
        existing_link.member_id = member.id
        existing_link.updated_at = now
        linked = member.user_id is not None
        if member.user_id is not None and member.user_id not in users_by_id:
            owner = db.get(models.User, member.user_id)
            if owner is not None:
                users_by_id[owner.id] = owner
        details.append(
            {
                "memberId": member.id,
                "name": cls_svc.member_name(member, users_by_id.get(member.user_id or -1)),
                "email": email,
                "googleUserId": gid,
                "linkedAccount": linked,
                "created": was_created,
            }
        )

    db.flush()
    if commit:
        db.commit()
    return {
        "total": len(details),
        "imported": created,
        "matched": matched,
        "linkedAccounts": sum(1 for row in details if row["linkedAccount"]),
        "students": details,
    }


@router.post("/classrooms/{classroom_id}/import-roster")
async def gclass_import_roster(
    classroom_id: str,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "gclass", limit=60)
    classroom = _teacher_classroom(db, user, classroom_id)
    conn = _require_connection(db, user)
    link = _require_course_link(db, classroom.id)
    try:
        token = await _access_token(db, conn)
        students = await gclass.list_students(token, link.course_id)
    except GClassAPIError as exc:
        raise _google_error(db, conn, exc) from exc
    summary = _import_roster(db, classroom, link, students)
    summary["ok"] = True
    return summary


# ──────────────────────── push: post assignments ────────────────────────


@router.post("/classrooms/{classroom_id}/assignments/{assignment_id}/post")
async def gclass_post_assignment(
    classroom_id: str,
    assignment_id: str,
    request: Request,
    payload: dict = Body(default={}),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "gclass", limit=90)
    classroom = _teacher_classroom(db, user, classroom_id)
    conn = _require_connection(db, user)
    link = _require_course_link(db, classroom.id)
    assignment = _assignment_for(db, classroom, assignment_id)
    state = "DRAFT" if str(payload.get("state") or "").upper() == "DRAFT" else "PUBLISHED"

    base = str(settings.app_base_url or "").rstrip("/")
    quiz = db.get(models.Quiz, assignment.quiz_id) if assignment.quiz_id else None
    quiz_url = f"{base}/quiz/{quiz.id}" if quiz is not None else ""
    description = gclass.compose_description(
        assignment.instructions,
        quiz_url=quiz_url,
        join_code=classroom.join_code,
        site_url=base,
    )
    body = gclass.build_coursework_payload(
        title=assignment.title,
        description=description,
        due_at=assignment.due_at,
        points=assignment.points,
        state=state,
    )

    mapping = db.scalar(
        select(models.GClassCourseworkLink).where(
            models.GClassCourseworkLink.assignment_id == assignment.id
        )
    )
    now = _now()
    action = "posted"
    try:
        token = await _access_token(db, conn)
        if mapping is not None and mapping.course_link_id == link.id:
            try:
                remote = await gclass.update_coursework(
                    token, link.course_id, mapping.coursework_id, body
                )
                action = "updated"
            except GClassAPIError as exc:
                if exc.status_code != 404:
                    raise
                remote = await gclass.create_coursework(token, link.course_id, body)
                action = "reposted"
        else:
            remote = await gclass.create_coursework(token, link.course_id, body)
            if mapping is None:
                mapping = models.GClassCourseworkLink(
                    course_link_id=link.id,
                    assignment_id=assignment.id,
                    coursework_id=remote["id"],
                )
                db.add(mapping)
    except GClassAPIError as exc:
        raise _google_error(db, conn, exc) from exc

    mapping.course_link_id = link.id
    mapping.coursework_id = remote["id"]
    if remote.get("alternateLink"):
        mapping.alternate_link = remote["alternateLink"]
    mapping.state = remote.get("state") or state
    remote_points = remote.get("maxPoints")
    mapping.max_points = float(
        remote_points if remote_points is not None else (assignment.points or 0)
    )
    mapping.updated_at = now
    if action in ("posted", "reposted"):
        mapping.posted_at = now
    db.commit()
    db.refresh(mapping)
    return {"action": action, "coursework": _coursework_json(mapping)}


# ─────────────────────── pull: sync completion + grades ───────────────────────


def _sync_submissions(
    db: Session,
    classroom: models.Classroom,
    link: models.GClassCourseLink,
    assignment: models.ClassroomAssignment,
    mapping: models.GClassCourseworkLink,
    students: list[dict],
    submissions: list[dict],
) -> dict:
    """Apply Classroom studentSubmissions to the local gradebook (pure DB work)."""
    now = _now()
    roster_summary = _import_roster(db, classroom, link, students, commit=False)
    roster_by_google = {
        rl.google_user_id: rl
        for rl in db.scalars(
            select(models.GClassRosterLink).where(
                models.GClassRosterLink.course_link_id == link.id
            )
        ).all()
    }
    member_ids = {rl.member_id for rl in roster_by_google.values() if rl.member_id}
    member_users: dict[int, models.User] = {}
    if member_ids:
        members = db.scalars(
            select(models.ClassroomMember).where(models.ClassroomMember.id.in_(member_ids))
        ).all()
        members_by_id = {m.id: m for m in members}
        user_ids = [m.user_id for m in members if m.user_id]
        users_by_id = (
            {
                u.id: u
                for u in db.scalars(
                    select(models.User).where(models.User.id.in_(user_ids))
                ).all()
            }
            if user_ids
            else {}
        )
        for m in members:
            if m.user_id and m.user_id in users_by_id:
                member_users[m.id] = users_by_id[m.user_id]
    else:
        members_by_id = {}

    existing_work = {
        row.member_id: row
        for row in db.scalars(
            select(models.ClassroomSubmission).where(
                models.ClassroomSubmission.assignment_id == assignment.id
            )
        ).all()
    }
    states = {
        row.google_user_id: row
        for row in db.scalars(
            select(models.GClassSubmissionState).where(
                models.GClassSubmissionState.coursework_link_id == mapping.id
            )
        ).all()
    }

    max_points = float(mapping.max_points or assignment.points or 0)
    local_points = float(assignment.points or 0)
    updated = graded = marked_submitted = unchanged = 0
    unmatched: list[dict] = []
    rows_out: list[dict] = []

    for remote in submissions:
        gid = str(remote.get("userId") or "").strip()
        if not gid:
            continue
        roster = roster_by_google.get(gid)
        member = members_by_id.get(roster.member_id) if roster and roster.member_id else None
        assigned = remote.get("assignedGrade")
        draft = remote.get("draftGrade")

        state_row = states.get(gid)
        if state_row is None:
            state_row = models.GClassSubmissionState(
                coursework_link_id=mapping.id, google_user_id=gid
            )
            db.add(state_row)
            states[gid] = state_row
        state_row.state = str(remote.get("state") or "NEW").upper()[:30]
        state_row.late = bool(remote.get("late"))
        state_row.assigned_grade = float(assigned) if assigned is not None else None
        state_row.draft_grade = float(draft) if draft is not None else None
        state_row.member_id = member.id if member is not None else None
        state_row.updated_at = now

        if member is None:
            unmatched.append(
                {
                    "googleUserId": gid,
                    "name": roster.full_name if roster else "",
                    "state": state_row.state,
                }
            )
            continue

        member_name = cls_svc.member_name(member, member_users.get(member.id))
        work = existing_work.get(member.id)
        plan = gclass.plan_local_update(
            {**remote, "maxPoints": max_points},
            local_points=local_points,
            local_status=work.status if work is not None else "assigned",
            local_score=work.score if work is not None else None,
            local_total=work.total if work is not None else None,
        )
        outcome = "unchanged"
        if (
            plan is not None
            and plan["status"] in ("submitted", "late")
            and work is not None
            and work.status == plan["status"]
        ):
            # Already recorded that hand-in; nothing new to write.
            plan = None
        if plan is not None:
            if work is None:
                work = models.ClassroomSubmission(
                    assignment_id=assignment.id, member_id=member.id
                )
                db.add(work)
                existing_work[member.id] = work
            work.status = plan["status"]
            if plan["status"] == "graded":
                work.score = plan["score"]
                work.total = plan["total"]
                work.percentage = plan["percentage"]
                work.graded_at = plan.get("graded_at") or now
                if plan.get("submitted_at") is not None:
                    work.submitted_at = plan["submitted_at"]
                if not (work.feedback or "").strip() or work.feedback == "Synced from Google Classroom":
                    work.feedback = "Synced from Google Classroom"
                graded += 1
                outcome = "graded"
            else:
                if plan.get("submitted_at") is not None:
                    work.submitted_at = plan["submitted_at"]
                outcome = "submitted"
                marked_submitted += 1
            updated += 1
        else:
            unchanged += 1
        rows_out.append(
            {
                "memberId": member.id,
                "name": member_name,
                "googleUserId": gid,
                "state": state_row.state,
                "late": bool(remote.get("late")),
                "assignedGrade": state_row.assigned_grade,
                "outcome": outcome,
                "status": work.status if work is not None else "assigned",
                "score": work.score if work is not None else None,
                "total": work.total if work is not None else None,
                "percentage": work.percentage if work is not None else None,
            }
        )

    mapping.synced_at = now
    mapping.updated_at = now
    db.commit()
    return {
        "ok": True,
        "syncedAt": _iso(now),
        "assignmentId": assignment.id,
        "courseworkId": mapping.coursework_id,
        "alternateLink": mapping.alternate_link,
        "totalStudents": roster_summary["total"],
        "submissions": len(rows_out),
        "updated": updated,
        "graded": graded,
        "markedSubmitted": marked_submitted,
        "unchanged": unchanged,
        "importedMembers": roster_summary["imported"],
        "linkedAccounts": roster_summary["linkedAccounts"],
        "unmatched": unmatched,
        "students": rows_out,
    }


@router.post("/classrooms/{classroom_id}/assignments/{assignment_id}/sync")
async def gclass_sync_assignment(
    classroom_id: str,
    assignment_id: str,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    check_rate(request, "gclass", limit=60)
    classroom = _teacher_classroom(db, user, classroom_id)
    conn = _require_connection(db, user)
    link = _require_course_link(db, classroom.id)
    assignment = _assignment_for(db, classroom, assignment_id)
    mapping = db.scalar(
        select(models.GClassCourseworkLink).where(
            models.GClassCourseworkLink.assignment_id == assignment.id
        )
    )
    if mapping is None or mapping.course_link_id != link.id:
        raise HTTPException(
            status_code=409,
            detail="Post this assignment to Google Classroom before syncing grades.",
        )
    try:
        token = await _access_token(db, conn)
        students = await gclass.list_students(token, link.course_id)
        submissions = await gclass.list_student_submissions(
            token, link.course_id, mapping.coursework_id
        )
    except GClassAPIError as exc:
        raise _google_error(db, conn, exc) from exc
    return _sync_submissions(
        db, classroom, link, assignment, mapping, students, submissions
    )


@router.post("/classrooms/{classroom_id}/assignments/{assignment_id}/push-grades")
async def gclass_push_grades(
    classroom_id: str,
    assignment_id: str,
    request: Request,
    payload: dict = Body(default={}),
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """Push locally graded ClassroomSubmission scores back to Google Classroom."""
    check_rate(request, "gclass", limit=60)
    classroom = _teacher_classroom(db, user, classroom_id)
    conn = _require_connection(db, user)
    link = _require_course_link(db, classroom.id)
    assignment = _assignment_for(db, classroom, assignment_id)
    mapping = db.scalar(
        select(models.GClassCourseworkLink).where(
            models.GClassCourseworkLink.assignment_id == assignment.id
        )
    )
    if mapping is None or mapping.course_link_id != link.id:
        raise HTTPException(
            status_code=409,
            detail="Post this assignment to Google Classroom before pushing grades.",
        )
    draft_only = bool(payload.get("draftOnly", False))

    roster_by_member = {
        rl.member_id: rl
        for rl in db.scalars(
            select(models.GClassRosterLink).where(
                models.GClassRosterLink.course_link_id == link.id
            )
        ).all()
        if rl.member_id is not None
    }
    local_subs = [
        sub
        for sub in db.scalars(
            select(models.ClassroomSubmission).where(
                models.ClassroomSubmission.assignment_id == assignment.id,
                models.ClassroomSubmission.status == "graded",
            )
        ).all()
        if sub.score is not None
    ]
    if not local_subs:
        return {"ok": True, "pushed": 0, "skipped": 0, "errors": [], "draftOnly": draft_only}

    try:
        token = await _access_token(db, conn)
        remote_subs = await gclass.list_student_submissions(
            token, link.course_id, mapping.coursework_id
        )
    except GClassAPIError as exc:
        raise _google_error(db, conn, exc) from exc

    remote_by_google = {r["userId"]: r for r in remote_subs if r.get("userId") and r.get("id")}
    max_points = float(mapping.max_points or assignment.points or 100.0)
    local_points = float(assignment.points or max_points or 100.0)

    pushed = 0
    skipped = 0
    errors: list[dict] = []
    now = _now()

    for sub in local_subs:
        rl = roster_by_member.get(sub.member_id)
        if rl is None:
            skipped += 1
            continue
        remote = remote_by_google.get(rl.google_user_id)
        if remote is None:
            skipped += 1
            continue
        grade = gclass.scale_local_to_google(sub.score, local_points, max_points)
        try:
            updated = await gclass.patch_student_submission_grade(
                token,
                link.course_id,
                mapping.coursework_id,
                remote["id"],
                assigned_grade=grade,
                draft_only=draft_only,
            )
            state_row = db.scalar(
                select(models.GClassSubmissionState).where(
                    models.GClassSubmissionState.coursework_link_id == mapping.id,
                    models.GClassSubmissionState.google_user_id == rl.google_user_id,
                )
            )
            if state_row is None:
                state_row = models.GClassSubmissionState(
                    coursework_link_id=mapping.id,
                    google_user_id=rl.google_user_id,
                )
                db.add(state_row)
            state_row.member_id = sub.member_id
            state_row.state = str(updated.get("state") or state_row.state or "RETURNED")[:30]
            if draft_only:
                state_row.draft_grade = grade
            else:
                state_row.assigned_grade = grade
                state_row.draft_grade = grade
            state_row.updated_at = now
            pushed += 1
        except GClassAPIError as exc:
            errors.append({"memberId": sub.member_id, "error": exc.message})

    mapping.synced_at = now
    mapping.updated_at = now
    db.commit()
    return {
        "ok": True,
        "pushed": pushed,
        "skipped": skipped,
        "errors": errors,
        "draftOnly": draft_only,
        "syncedAt": _iso(now),
    }
