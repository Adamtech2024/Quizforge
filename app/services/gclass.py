"""Google Classroom API v1 client and grade-mapping helpers.

Pure HTTP + pure functions: nothing here imports the database or FastAPI, so
the module can be unit-tested with an ``httpx.MockTransport``. Database
persistence lives in ``app/api/gclass.py``.

Two-way flow:
  * Push  — ``create_coursework`` / ``update_coursework`` post a QuizForge
    assignment to Google Classroom as an ASSIGNMENT (with due date, points
    and a link back to the quiz).
  * Pull  — ``list_students`` + ``list_student_submissions`` bring roster,
    completion state and grades back; ``plan_local_update`` maps a Google
    submission onto the local gradebook rules.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

log = logging.getLogger("quizforge.gclass")

API_BASE = "https://classroom.googleapis.com/v1"

# Test seam: tests may install an ``httpx.MockTransport`` here.
TRANSPORT: httpx.AsyncBaseTransport | None = None

# Google Classroom caps: title 1000 chars, description 30000 chars.
MAX_TITLE = 1_000
MAX_DESCRIPTION = 30_000
MAX_PAGES = 8


class GClassAPIError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class GClassAuthError(GClassAPIError):
    """Google rejected our token (expired, revoked, or missing scope)."""

    def __init__(self, message: str = "Google Classroom access expired. Please reconnect your account.") -> None:
        super().__init__(message, status_code=401)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=25, transport=TRANSPORT)


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "QuizForge/2.0",
    }


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except Exception:
        body = None
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            msg = str(err.get("message") or "").strip()
            if msg:
                return msg[:300]
        elif isinstance(err, str):
            return err[:300]
        detail = body.get("detail")
        if detail:
            return str(detail)[:300]
    return f"Google Classroom returned HTTP {response.status_code}."


async def _request(
    token: str,
    method: str,
    path: str,
    *,
    params: dict | None = None,
    json_body: dict | None = None,
) -> dict:
    url = f"{API_BASE}/{path.lstrip('/')}"
    async with _client() as client:
        response = await client.request(
            method,
            url,
            headers=_headers(token),
            params=params,
            json=json_body,
        )
    if response.status_code in (401, 403):
        message = _error_message(response)
        if response.status_code == 401 or "insufficient" in message.lower() or "scope" in message.lower():
            raise GClassAuthError(message or None)
        raise GClassAPIError("You are not allowed to do that in Google Classroom.", status_code=403)
    if response.status_code == 404:
        raise GClassAPIError("That Google Classroom item was not found.", status_code=404)
    if response.status_code >= 300:
        raise GClassAPIError(_error_message(response), status_code=502)
    if not response.content:
        return {}
    try:
        body = response.json()
    except Exception as exc:  # pragma: no cover - malformed upstream reply
        raise GClassAPIError("Google Classroom returned an invalid response.") from exc
    return body if isinstance(body, dict) else {}


async def _paged_list(
    token: str,
    path: str,
    key: str,
    *,
    params: dict | None = None,
    max_pages: int = MAX_PAGES,
) -> list[dict]:
    items: list[dict] = []
    page_token = ""
    for _ in range(max_pages):
        query = dict(params or {})
        if page_token:
            query["pageToken"] = page_token
        body = await _request(token, "GET", path, params=query)
        chunk = body.get(key)
        if isinstance(chunk, list):
            items.extend(item for item in chunk if isinstance(item, dict))
        page_token = str(body.get("nextPageToken") or "")
        if not page_token:
            break
    return items


# ───────────────────────────── courses ─────────────────────────────


def normalize_course(raw: dict) -> dict:
    return {
        "id": str(raw.get("id") or ""),
        "name": str(raw.get("name") or "").strip(),
        "section": str(raw.get("section") or "").strip(),
        "descriptionHeading": str(raw.get("descriptionHeading") or "").strip(),
        "room": str(raw.get("room") or "").strip(),
        "enrollmentCode": str(raw.get("enrollmentCode") or "").strip(),
        "courseState": str(raw.get("courseState") or "").upper(),
        "alternateLink": str(raw.get("alternateLink") or "").strip(),
        "ownerId": str(raw.get("ownerId") or ""),
        "creationTime": str(raw.get("creationTime") or ""),
    }


async def list_courses(token: str) -> list[dict]:
    """Active courses the connected Google account teaches or attends."""
    raw = await _paged_list(
        token,
        "courses",
        "courses",
        params={"courseStates": "ACTIVE", "pageSize": 100},
    )
    courses = [normalize_course(item) for item in raw]
    return [c for c in courses if c["id"]]


async def get_course(token: str, course_id: str) -> dict:
    raw = await _request(token, "GET", f"courses/{course_id}")
    course = normalize_course(raw)
    if not course["id"]:
        raise GClassAPIError("Google Classroom returned an empty course.", status_code=404)
    return course


# ───────────────────────────── roster ─────────────────────────────


def normalize_student(raw: dict) -> dict:
    profile = raw.get("profile") if isinstance(raw.get("profile"), dict) else {}
    name = profile.get("name") if isinstance(profile.get("name"), dict) else {}
    return {
        "userId": str(raw.get("userId") or ""),
        "email": str(profile.get("emailAddress") or "").strip().lower(),
        "fullName": str(name.get("fullName") or "").strip(),
        "givenName": str(name.get("givenName") or "").strip(),
        "familyName": str(name.get("familyName") or "").strip(),
        "photoUrl": str(profile.get("photoUrl") or "").strip(),
    }


async def list_students(token: str, course_id: str) -> list[dict]:
    raw = await _paged_list(
        token,
        f"courses/{course_id}/students",
        "students",
        params={"pageSize": 100},
    )
    students = [normalize_student(item) for item in raw]
    return [s for s in students if s["userId"]]


# ─────────────────────────── coursework ───────────────────────────


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def build_coursework_payload(
    *,
    title: str,
    description: str,
    due_at: datetime | None = None,
    points: float | int | None = 100,
    state: str = "PUBLISHED",
) -> dict:
    """Translate a local assignment into a Classroom courseWork resource.

    Classroom expects due dates as UTC ``dueDate`` + ``dueTime`` parts.
    """
    payload: dict[str, Any] = {
        "title": (title or "Untitled assignment").strip()[:MAX_TITLE] or "Untitled assignment",
        "description": (description or "")[:MAX_DESCRIPTION],
        "workType": "ASSIGNMENT",
        "state": "DRAFT" if str(state).upper() == "DRAFT" else "PUBLISHED",
    }
    if points is not None and float(points) > 0:
        payload["maxPoints"] = float(points)
    due = _as_utc(due_at)
    if due is not None:
        payload["dueDate"] = {"year": due.year, "month": due.month, "day": due.day}
        payload["dueTime"] = {
            "hours": due.hour,
            "minutes": due.minute,
            "seconds": due.second,
        }
    return payload


def coursework_update_mask(payload: dict) -> str:
    """Top-level fields we manage on an already-posted assignment."""
    fields = ["title", "description", "state", "maxPoints", "dueDate", "dueTime"]
    return ",".join(f for f in fields if f in payload)


def normalize_coursework(raw: dict) -> dict:
    return {
        "id": str(raw.get("id") or ""),
        "courseId": str(raw.get("courseId") or ""),
        "title": str(raw.get("title") or "").strip(),
        "state": str(raw.get("state") or "PUBLISHED").upper(),
        "alternateLink": str(raw.get("alternateLink") or "").strip(),
        "maxPoints": raw.get("maxPoints"),
        "updateTime": str(raw.get("updateTime") or ""),
    }


def _material_attachments(raw: dict) -> list[dict]:
    """Flatten the material attachment shapes returned by Classroom."""
    out: list[dict] = []
    for key, kind in (("driveFile", "drive"), ("youtubeVideo", "video"), ("link", "link"), ("form", "form")):
        item = raw.get(key)
        if not isinstance(item, dict):
            continue
        if key == "driveFile":
            item = item.get("driveFile") if isinstance(item.get("driveFile"), dict) else item
        title = str(item.get("title") or item.get("displayName") or "").strip()
        url = str(item.get("alternateLink") or item.get("url") or "").strip()
        if title or url:
            out.append({"kind": kind, "title": title, "url": url})
    return out


def normalize_coursework_detail(raw: dict) -> dict:
    """Coursework fields needed by the read-only scheduled-test analyser."""
    base = normalize_coursework(raw)
    attachments = _material_attachments(raw)
    for item in raw.get("materials") or []:
        if isinstance(item, dict):
            attachments.extend(_material_attachments(item))
    return {
        **base,
        "description": str(raw.get("description") or "").strip(),
        "creationTime": str(raw.get("creationTime") or ""),
        "dueDate": raw.get("dueDate") if isinstance(raw.get("dueDate"), dict) else None,
        "dueTime": raw.get("dueTime") if isinstance(raw.get("dueTime"), dict) else None,
        "attachments": attachments,
        "topicId": str(raw.get("topicId") or ""),
    }


def normalize_material(raw: dict) -> dict:
    attachments = _material_attachments(raw)
    for item in raw.get("materials") or []:
        if isinstance(item, dict):
            attachments.extend(_material_attachments(item))
    return {
        "id": str(raw.get("id") or ""),
        "title": str(raw.get("title") or "").strip(),
        "description": str(raw.get("description") or "").strip(),
        "state": str(raw.get("state") or "PUBLISHED").upper(),
        "alternateLink": str(raw.get("alternateLink") or "").strip(),
        "creationTime": str(raw.get("creationTime") or ""),
        "updateTime": str(raw.get("updateTime") or ""),
        "attachments": attachments,
    }


async def list_coursework_full(token: str, course_id: str) -> list[dict]:
    """Read-only list of coursework for a course (student or teacher)."""
    raw = await _paged_list(
        token,
        f"courses/{course_id}/courseWork",
        "courseWork",
        params={"pageSize": 100},
    )
    rows = [normalize_coursework_detail(item) for item in raw]
    return [row for row in rows if row["id"]]


async def list_coursework_materials(token: str, course_id: str) -> list[dict]:
    """Read-only list of course materials (fewest read-only scopes)."""
    raw = await _paged_list(
        token,
        f"courses/{course_id}/courseWorkMaterials",
        "courseWorkMaterials",
        params={"pageSize": 100},
    )
    rows = [normalize_material(item) for item in raw]
    return [row for row in rows if row["id"]]


async def create_coursework(token: str, course_id: str, payload: dict) -> dict:
    raw = await _request(token, "POST", f"courses/{course_id}/courseWork", json_body=payload)
    item = normalize_coursework(raw)
    if not item["id"]:
        raise GClassAPIError("Google Classroom did not return the new assignment id.")
    return item


async def update_coursework(token: str, course_id: str, coursework_id: str, payload: dict) -> dict:
    raw = await _request(
        token,
        "PATCH",
        f"courses/{course_id}/courseWork/{coursework_id}",
        params={"updateMask": coursework_update_mask(payload)},
        json_body=payload,
    )
    return normalize_coursework(raw)


def _parse_time(value: Any) -> datetime | None:
    text = str(value or "").strip().replace("Z", "+00:00")
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalize_submission(raw: dict) -> dict:
    history = raw.get("submissionHistory")
    turned_in_at = None
    returned_at = None
    if isinstance(history, list):
        for entry in history:
            if not isinstance(entry, dict):
                continue
            state_history = entry.get("stateHistory") if isinstance(entry.get("stateHistory"), dict) else entry
            state = str(state_history.get("state") or "").upper()
            stamp = state_history.get("stateTimestamp")
            if state == "TURNED_IN" and stamp:
                turned_in_at = stamp
            elif state == "RETURNED" and stamp:
                returned_at = stamp
    return {
        "id": str(raw.get("id") or ""),
        "userId": str(raw.get("userId") or ""),
        "state": str(raw.get("state") or "NEW").upper(),
        "late": bool(raw.get("late", False)),
        "assignedGrade": raw.get("assignedGrade"),
        "draftGrade": raw.get("draftGrade"),
        "updateTime": str(raw.get("updateTime") or ""),
        "turnedInAt": turned_in_at,
        "returnedAt": returned_at,
    }


async def list_student_submissions(token: str, course_id: str, coursework_id: str) -> list[dict]:
    raw = await _paged_list(
        token,
        f"courses/{course_id}/courseWork/{coursework_id}/studentSubmissions",
        "studentSubmissions",
        params={"pageSize": 100},
    )
    return [normalize_submission(item) for item in raw]


def scale_local_to_google(
    score: Any,
    local_points: Any,
    max_points: Any,
) -> float:
    """Scale a local QuizForge score onto a Classroom courseWork maxPoints scale."""
    try:
        sc = max(0.0, float(score))
    except (TypeError, ValueError):
        sc = 0.0
    try:
        lp = float(local_points)
    except (TypeError, ValueError):
        lp = 0.0
    try:
        mx = float(max_points)
    except (TypeError, ValueError):
        mx = 0.0
    if mx <= 0:
        return round(sc, 2)
    if lp <= 0:
        return round(min(sc, mx), 2)
    pct = max(0.0, min(1.0, sc / lp))
    return round(pct * mx, 2)


async def patch_student_submission_grade(
    token: str,
    course_id: str,
    coursework_id: str,
    submission_id: str,
    *,
    assigned_grade: float,
    draft_only: bool = False,
) -> dict:
    """Write a grade back to a Google Classroom studentSubmission."""
    grade = max(0.0, float(assigned_grade))
    if draft_only:
        body = {"draftGrade": grade}
        mask = "draftGrade"
    else:
        body = {"assignedGrade": grade, "draftGrade": grade}
        mask = "assignedGrade,draftGrade"
    raw = await _request(
        token,
        "PATCH",
        f"courses/{course_id}/courseWork/{coursework_id}/studentSubmissions/{submission_id}",
        params={"updateMask": mask},
        json_body=body,
    )
    return normalize_submission(raw)


# ───────────────────── grade / status mapping (pure) ─────────────────────


def local_grade(
    assigned_grade: Any,
    max_points: Any,
    local_points: Any,
) -> tuple[float, float, float]:
    """Scale a Classroom grade (out of ``max_points``) onto local points.

    Returns ``(score, total, percentage)``.
    """
    try:
        grade = float(assigned_grade)
    except (TypeError, ValueError):
        grade = 0.0
    try:
        mx = float(max_points)
    except (TypeError, ValueError):
        mx = 0.0
    try:
        pts = float(local_points)
    except (TypeError, ValueError):
        pts = 0.0
    if pts <= 0:
        pts = mx if mx > 0 else 100.0
    if mx > 0:
        pct = round(max(0.0, min(100.0, (max(0.0, grade) / mx) * 100.0)), 1)
    else:
        pct = 100.0 if grade > 0 else 0.0
    score = round(pct / 100.0 * pts, 2)
    return score, pts, pct


def plan_local_update(
    remote: dict,
    *,
    local_points: float,
    local_status: str | None,
    local_score: float | None = None,
    local_total: float | None = None,
) -> dict | None:
    """Map a Classroom submission onto fields for the local gradebook.

    Returns ``None`` when the local row should be left untouched (for example
    a locally graded submission that Classroom still reports as ``NEW``, or a
    student who has not started in either system). Google grades win when a
    grade exists remotely; otherwise a Classroom turn-in only advances a local
    row that was not yet submitted/graded.

    Returned dict fields:
      status: ``graded`` | ``submitted`` | ``late``
      score / total / percentage: floats (only for graded)
      submitted_at / graded_at: UTC datetimes or None
      remote_state / late / assigned_grade / draft_grade: audit values
    """
    state = str(remote.get("state") or "NEW").upper()
    assigned = remote.get("assignedGrade")
    draft = remote.get("draftGrade")
    local_status = (local_status or "assigned").lower()

    if assigned is not None:
        score, total, pct = local_grade(assigned, remote.get("maxPoints"), local_points)
        if (
            local_status == "graded"
            and local_score is not None
            and local_total is not None
            and abs(float(local_score) - score) < 0.005
            and abs(float(local_total) - total) < 0.005
        ):
            return None
        submitted_at = _parse_time(remote.get("turnedInAt"))
        graded_at = _parse_time(remote.get("returnedAt")) or _parse_time(remote.get("updateTime"))
        return {
            "status": "graded",
            "score": score,
            "total": total,
            "percentage": pct,
            "submitted_at": submitted_at,
            "graded_at": graded_at,
            "remote_state": state,
            "late": bool(remote.get("late")),
            "assigned_grade": float(assigned) if assigned is not None else None,
            "draft_grade": float(draft) if draft is not None else None,
        }

    if state == "TURNED_IN":
        if local_status == "graded":
            return None
        status = "late" if remote.get("late") else "submitted"
        return {
            "status": status,
            "submitted_at": _parse_time(remote.get("turnedInAt")) or _parse_time(remote.get("updateTime")),
            "remote_state": state,
            "late": bool(remote.get("late")),
            "assigned_grade": None,
            "draft_grade": float(draft) if draft is not None else None,
        }

    # NEW / CREATED / RECLAIMED_BY_STUDENT without a grade: never downgrade.
    return None


# ───────────────────────── posting description ─────────────────────────


def compose_description(
    instructions: str,
    *,
    quiz_url: str = "",
    join_code: str = "",
    site_url: str = "",
) -> str:
    """Build the Classroom assignment description: instructions + links back."""
    parts: list[str] = []
    text = (instructions or "").strip()
    if text:
        parts.append(text)
    links: list[str] = []
    if quiz_url:
        links.append(f"Take the quiz on QuizForge: {quiz_url}")
    if join_code:
        links.append(f"Join the local class on QuizForge with code {join_code} to track your marks.")
    if links:
        parts.append("\n".join(links))
    if site_url:
        parts.append(f"Powered by QuizForge — {site_url}")
    return "\n\n".join(parts)[:MAX_DESCRIPTION]


# ───────────────────────── token expiry helpers ─────────────────────────


def token_needs_refresh(expires_at: datetime | None, now: datetime | None = None, skew_seconds: int = 120) -> bool:
    if expires_at is None:
        return True
    expiry = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return expiry <= current + timedelta(seconds=skew_seconds)


def expiry_from_now(expires_in: Any, now: datetime | None = None) -> datetime:
    try:
        seconds = max(60, int(float(expires_in)))
    except (TypeError, ValueError):
        seconds = 3_600
    base = now or datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    return base + timedelta(seconds=seconds)
