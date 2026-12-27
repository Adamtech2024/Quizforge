"""Classrooms: teacher rosters, assignments, grading, attendance, report cards.

All signed-in users can teach a class. Students join with a short code, hand in
work, and see their own marks; teachers see the whole roster. Nothing here uses
AI, so every endpoint works offline and without an API key.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.accounts.auth import require_user
from app.db import get_db
from app.schemas import (
    AttendanceIn,
    ClassroomAssignmentIn,
    ClassroomGradeIn,
    ClassroomIn,
    ClassroomJoinIn,
    ClassroomMemberIn,
    ClassroomPatchIn,
    ClassroomSubmitIn,
)
from app.services import classrooms as svc
from app.services.classrooms import new_id

log = logging.getLogger("quizforge.classrooms")
router = APIRouter(prefix="/api/v1", tags=["classrooms"])

STATUSES = ("active", "archived")


def _iso(value: datetime | None) -> str | None:
    return svc._iso(value)


def _classroom(db: Session, classroom_id: str) -> models.Classroom:
    row = db.get(models.Classroom, classroom_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Classroom not found")
    return row


def _teacher(db: Session, user: models.User, classroom_id: str) -> models.Classroom:
    row = _classroom(db, classroom_id)
    if row.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Only the class teacher can do that")
    return row


def _member_row(db: Session, user: models.User, classroom_id: str) -> models.ClassroomMember | None:
    return db.scalar(
        select(models.ClassroomMember).where(
            models.ClassroomMember.classroom_id == classroom_id,
            models.ClassroomMember.user_id == user.id,
        )
    )


def _count(db: Session, model, *where) -> int:
    return int(db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


def _classroom_json(
    db: Session,
    row: models.Classroom,
    role: str,
    member_count: int | None = None,
    assignment_count: int | None = None,
) -> dict:
    data = {
        "id": row.id,
        "name": row.name,
        "subject": row.subject,
        "description": row.description,
        "status": row.status,
        "role": role,
        "memberCount": member_count
        if member_count is not None
        else _count(db, models.ClassroomMember, models.ClassroomMember.classroom_id == row.id),
        "assignmentCount": assignment_count
        if assignment_count is not None
        else _count(
            db,
            models.ClassroomAssignment,
            models.ClassroomAssignment.classroom_id == row.id,
        ),
        "createdAt": _iso(row.created_at),
        "updatedAt": _iso(row.updated_at),
    }
    if role == "teacher":
        data["joinCode"] = row.join_code
    return data


def _docs(db: Session, classroom_id: str) -> list[models.ClassroomAssignment]:
    return list(
        db.scalars(
            select(models.ClassroomAssignment)
            .where(models.ClassroomAssignment.classroom_id == classroom_id)
            .order_by(models.ClassroomAssignment.created_at)
        ).all()
    )


def _roster(db: Session, classroom_id: str) -> list[models.ClassroomMember]:
    return list(
        db.scalars(
            select(models.ClassroomMember)
            .where(models.ClassroomMember.classroom_id == classroom_id)
            .order_by(models.ClassroomMember.joined_at)
        ).all()
    )


def _users_for(db: Session, members: list[models.ClassroomMember]) -> dict[int, models.User]:
    ids = [m.user_id for m in members if m.user_id is not None]
    if not ids:
        return {}
    rows = db.scalars(select(models.User).where(models.User.id.in_(ids))).all()
    return {row.id: row for row in rows}


def _submissions(db: Session, assignment_ids: list[str]) -> list[models.ClassroomSubmission]:
    if not assignment_ids:
        return []
    return list(
        db.scalars(
            select(models.ClassroomSubmission).where(
                models.ClassroomSubmission.assignment_id.in_(assignment_ids)
            )
        ).all()
    )


def _attendance(db: Session, classroom_id: str) -> list[models.AttendanceRecord]:
    return list(
        db.scalars(
            select(models.AttendanceRecord)
            .where(models.AttendanceRecord.classroom_id == classroom_id)
            .order_by(models.AttendanceRecord.day.desc())
        ).all()
    )


def _teacher_assignments(
    assignments: list[models.ClassroomAssignment],
    submissions: list[models.ClassroomSubmission],
) -> list[dict]:
    by_assignment: dict[str, list[models.ClassroomSubmission]] = {}
    for row in submissions:
        by_assignment.setdefault(row.assignment_id, []).append(row)
    out = []
    for assignment in assignments:
        rows = by_assignment.get(assignment.id, [])
        graded = [r.percentage for r in rows if r.status == "graded" and r.percentage is not None]
        data = svc.assignment_json(assignment)
        data.update(
            {
                "submittedCount": len([r for r in rows if r.status in ("submitted", "graded", "late")]),
                "gradedCount": len(graded),
                "average": svc.average(graded),
                "grades": {str(r.member_id): svc.submission_json(r) for r in rows},
            }
        )
        out.append(data)
    return out


# ───────────────────────────── teacher: classes ─────────────────────────────


@router.get("/classrooms")
def list_classrooms(
    user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    """Classes I teach, and classes I belong to as a student."""
    teaching = list(
        db.scalars(
            select(models.Classroom)
            .where(models.Classroom.owner_id == user.id)
            .order_by(models.Classroom.created_at.desc())
        ).all()
    )
    memberships = list(
        db.scalars(
            select(models.ClassroomMember).where(models.ClassroomMember.user_id == user.id)
        ).all()
    )
    joined_ids = [m.classroom_id for m in memberships if m.classroom_id]
    joined_rows = (
        db.scalars(
            select(models.Classroom)
            .where(models.Classroom.id.in_(joined_ids))
            .order_by(models.Classroom.created_at.desc())
        ).all()
        if joined_ids
        else []
    )
    return {
        "teaching": [_classroom_json(db, row, "teacher") for row in teaching],
        "joined": [_classroom_json(db, row, "student") for row in joined_rows],
    }


@router.post("/classrooms", status_code=201)
def create_classroom(
    data: ClassroomIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    name = svc.clean_text(data.name, 160)
    if not name:
        raise HTTPException(status_code=400, detail="Give the class a name")
    row = models.Classroom(
        id=new_id("cls"),
        owner_id=user.id,
        name=name,
        subject=svc.clean_text(data.subject, 80),
        description=svc.clean_text(data.description, 4_000),
        join_code=svc.new_join_code(db),
        status="active",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _classroom_json(db, row, "teacher", 0, 0)


@router.get("/classrooms/joined")
def joined_classrooms(
    user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    memberships = list(
        db.scalars(
            select(models.ClassroomMember)
            .where(models.ClassroomMember.user_id == user.id)
            .order_by(models.ClassroomMember.joined_at.desc())
        ).all()
    )
    out = []
    for member in memberships:
        row = db.get(models.Classroom, member.classroom_id)
        if row is not None:
            out.append(_classroom_json(db, row, "student"))
    return {"classes": out}


@router.get("/classrooms/my-assignments")
def my_assignments(
    user: models.User = Depends(require_user), db: Session = Depends(get_db)
):
    """Student-facing list of assignments across all joined classrooms."""
    memberships = list(
        db.scalars(
            select(models.ClassroomMember).where(models.ClassroomMember.user_id == user.id)
        ).all()
    )
    if not memberships:
        return {"assignments": [], "summary": {"total": 0, "pending": 0, "overdue": 0, "graded": 0}}

    member_by_class = {m.classroom_id: m for m in memberships}
    class_ids = list(member_by_class.keys())
    classes = {
        c.id: c
        for c in db.scalars(
            select(models.Classroom).where(models.Classroom.id.in_(class_ids))
        ).all()
    }
    assignments = list(
        db.scalars(
            select(models.ClassroomAssignment)
            .where(models.ClassroomAssignment.classroom_id.in_(class_ids))
            .order_by(models.ClassroomAssignment.created_at.desc())
        ).all()
    )
    asg_ids = [a.id for a in assignments]
    member_ids = [m.id for m in memberships]
    subs_by_asg: dict[str, models.ClassroomSubmission] = {}
    if asg_ids and member_ids:
        for sub in db.scalars(
            select(models.ClassroomSubmission).where(
                models.ClassroomSubmission.assignment_id.in_(asg_ids),
                models.ClassroomSubmission.member_id.in_(member_ids),
            )
        ).all():
            subs_by_asg[sub.assignment_id] = sub

    now = datetime.now(timezone.utc)
    items: list[dict] = []
    pending = overdue = graded = 0

    for asg in assignments:
        cls = classes.get(asg.classroom_id)
        if cls is None:
            continue
        sub = subs_by_asg.get(asg.id)
        status = (sub.status if sub is not None else "assigned").lower()
        due = asg.due_at
        if due is not None and due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        is_overdue = bool(due is not None and due < now and status == "assigned")
        if status == "graded":
            graded += 1
        elif status == "assigned":
            pending += 1
            if is_overdue:
                overdue += 1
        items.append(
            {
                "id": asg.id,
                "title": asg.title,
                "instructions": asg.instructions,
                "quizId": asg.quiz_id,
                "classroomId": cls.id,
                "classroomName": cls.name,
                "subject": cls.subject,
                "dueAt": _iso(asg.due_at),
                "isOverdue": is_overdue,
                "points": asg.points,
                "status": status,
                "score": sub.score if sub is not None else None,
                "total": sub.total if sub is not None else None,
                "percentage": sub.percentage if sub is not None else None,
                "feedback": sub.feedback if sub is not None else "",
            }
        )

    # Sort: overdue first, then upcoming by due date, then undated, then graded
    def _sort_key(item: dict):
        if item["status"] == "graded":
            return (3, item["dueAt"] or "9999")
        if item["isOverdue"]:
            return (0, item["dueAt"] or "")
        if item["dueAt"]:
            return (1, item["dueAt"])
        return (2, item["title"].lower())

    items.sort(key=_sort_key)
    return {
        "assignments": items,
        "summary": {
            "total": len(items),
            "pending": pending,
            "overdue": overdue,
            "graded": graded,
        },
    }


@router.post("/classrooms/join")
def join_classroom(
    data: ClassroomJoinIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    code = svc.clean_text(data.code, 20).upper().replace(" ", "")
    if not code:
        raise HTTPException(status_code=400, detail="Enter the class code")
    row = db.scalar(select(models.Classroom).where(models.Classroom.join_code == code))
    if row is None:
        raise HTTPException(status_code=404, detail="No class matches that code")
    if row.status != "active":
        raise HTTPException(status_code=400, detail="That class is no longer accepting students")
    existing = _member_row(db, user, row.id)
    if existing is not None:
        return {"classroom": _classroom_json(db, row, "student"), "alreadyJoined": True}
    member = models.ClassroomMember(
        classroom_id=row.id,
        user_id=user.id,
        role="student",
        display_name=user.display_name or user.username,
    )
    db.add(member)
    db.commit()
    return {"classroom": _classroom_json(db, row, "student"), "alreadyJoined": False}


@router.get("/classrooms/{classroom_id}")
def classroom_detail(
    classroom_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    row = _classroom(db, classroom_id)
    is_teacher = row.owner_id == user.id
    member = _member_row(db, user, classroom_id)
    if not is_teacher and member is None:
        raise HTTPException(status_code=404, detail="Classroom not found")

    assignments = _docs(db, classroom_id)
    members = _roster(db, classroom_id)
    users = _users_for(db, members)
    attendance = _attendance(db, classroom_id)

    base = _classroom_json(db, row, "teacher" if is_teacher else "student", len(members), len(assignments))

    if is_teacher:
        submissions = _submissions(db, [a.id for a in assignments])
        by_member: dict[int, list[models.ClassroomSubmission]] = {}
        for submission in submissions:
            by_member.setdefault(submission.member_id, []).append(submission)
        roster = []
        for person in members:
            report = svc.report_card(
                person,
                assignments,
                by_member.get(person.id, []),
                [a for a in attendance if a.member_id == person.id],
                users.get(person.user_id) if person.user_id else None,
            )
            entry = svc.member_json(person, users.get(person.user_id) if person.user_id else None)
            entry["stats"] = {
                "submitted": report["submitted"],
                "graded": report["graded"],
                "average": report["average"],
                "letter": report["letter"],
                "attendance": report["attendance"],
            }
            roster.append(entry)
        today = datetime.now(timezone.utc).date()
        today_rows = [a for a in attendance if a.day == today]
        gclass_link = db.scalar(
            select(models.GClassCourseLink).where(
                models.GClassCourseLink.classroom_id == row.id
            )
        )
        gclass_payload = None
        teacher_assignments = _teacher_assignments(assignments, submissions)
        if gclass_link is not None:
            gclass_payload = {
                "courseId": gclass_link.course_id,
                "courseName": gclass_link.course_name,
                "courseSection": gclass_link.course_section,
                "enrollmentCode": gclass_link.enrollment_code,
                "alternateLink": gclass_link.alternate_link,
                "linkedAt": _iso(gclass_link.created_at),
            }
            mappings = {
                cw.assignment_id: cw
                for cw in db.scalars(
                    select(models.GClassCourseworkLink).where(
                        models.GClassCourseworkLink.course_link_id == gclass_link.id
                    )
                ).all()
            }
            for item in teacher_assignments:
                cw = mappings.get(item["id"])
                if cw is not None:
                    item["gclass"] = {
                        "courseworkId": cw.coursework_id,
                        "alternateLink": cw.alternate_link,
                        "state": cw.state,
                        "postedAt": _iso(cw.posted_at),
                        "syncedAt": _iso(cw.synced_at),
                    }
        base.update(
            {
                "gclass": gclass_payload,
                "roster": roster,
                "assignments": teacher_assignments,
                "attendance": {
                    "summary": svc.attendance_summary(attendance),
                    "today": {
                        "day": today.isoformat(),
                        "count": len(today_rows),
                        "summary": svc.attendance_summary(today_rows),
                    },
                },
            }
        )
        return base

    submissions = [s for s in _submissions(db, [a.id for a in assignments]) if s.member_id == member.id]
    by_assignment = {s.assignment_id: s for s in submissions}
    base.update(
        {
            "assignments": [
                {**svc.assignment_json(a), "submission": svc.submission_json(by_assignment.get(a.id))}
                for a in assignments
            ],
            "attendance": {
                "summary": svc.attendance_summary(
                    [a for a in attendance if a.member_id == member.id]
                ),
                "recent": [
                    {
                        "day": svc.day_iso(a.day),
                        "status": a.status,
                        "note": a.note,
                    }
                    for a in attendance
                    if a.member_id == member.id
                ][:20],
            },
            "reportCard": svc.report_card(
                member,
                assignments,
                submissions,
                [a for a in attendance if a.member_id == member.id],
                user,
            ),
        }
    )
    return base


@router.patch("/classrooms/{classroom_id}")
def update_classroom(
    classroom_id: str,
    data: ClassroomPatchIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    row = _teacher(db, user, classroom_id)
    if data.name is not None:
        name = svc.clean_text(data.name, 160)
        if not name:
            raise HTTPException(status_code=400, detail="Give the class a name")
        row.name = name
    if data.subject is not None:
        row.subject = svc.clean_text(data.subject, 80)
    if data.description is not None:
        row.description = svc.clean_text(data.description, 4_000)
    if data.status is not None:
        status = svc.clean_text(data.status, 20).lower()
        if status not in STATUSES:
            raise HTTPException(status_code=400, detail="Unknown class status")
        row.status = status
    db.commit()
    db.refresh(row)
    return _classroom_json(db, row, "teacher")


@router.delete("/classrooms/{classroom_id}")
def delete_classroom(
    classroom_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    row = _teacher(db, user, classroom_id)
    db.delete(row)
    db.commit()
    return {"ok": True}


@router.post("/classrooms/{classroom_id}/rotate-code")
def rotate_code(
    classroom_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    row = _teacher(db, user, classroom_id)
    row.join_code = svc.new_join_code(db)
    db.commit()
    db.refresh(row)
    return {"joinCode": row.join_code}


# ──────────────────────────── teacher: roster ────────────────────────────


@router.post("/classrooms/{classroom_id}/members", status_code=201)
def add_member(
    classroom_id: str,
    data: ClassroomMemberIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    row = _teacher(db, user, classroom_id)
    name = svc.clean_text(data.name, 80)
    if not name:
        raise HTTPException(status_code=400, detail="Give the student a name")
    member = models.ClassroomMember(
        classroom_id=row.id, user_id=None, role="student", display_name=name
    )
    db.add(member)
    db.commit()
    db.refresh(member)
    return svc.member_json(member)


@router.delete("/classrooms/{classroom_id}/members/{member_id}")
def remove_member(
    classroom_id: str,
    member_id: int,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    _teacher(db, user, classroom_id)
    member = db.get(models.ClassroomMember, member_id)
    if member is None or member.classroom_id != classroom_id:
        raise HTTPException(status_code=404, detail="Student not found in this class")
    db.delete(member)
    db.commit()
    return {"ok": True}


# ───────────────────────── teacher: assignments ─────────────────────────


def _assignment(db: Session, classroom_id: str, assignment_id: str) -> models.ClassroomAssignment:
    row = db.get(models.ClassroomAssignment, assignment_id)
    if row is None or row.classroom_id != classroom_id:
        raise HTTPException(status_code=404, detail="Assignment not found")
    return row


@router.post("/classrooms/{classroom_id}/assignments", status_code=201)
def create_assignment(
    classroom_id: str,
    data: ClassroomAssignmentIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    row = _teacher(db, user, classroom_id)
    title = svc.clean_text(data.title, 200)
    if not title:
        raise HTTPException(status_code=400, detail="Give the assignment a title")
    quiz_id = svc.clean_text(data.quizId, 80) or None
    if quiz_id and db.get(models.Quiz, quiz_id) is None:
        raise HTTPException(status_code=404, detail="That quiz no longer exists")
    due_at = None
    if data.due:
        due_at = svc.parse_when(data.due)
        if due_at is None:
            raise HTTPException(status_code=400, detail="Use a valid due date")
    assignment = models.ClassroomAssignment(
        id=new_id("asg"),
        classroom_id=row.id,
        title=title,
        instructions=svc.clean_text(data.instructions, 8_000),
        quiz_id=quiz_id,
        due_at=due_at,
        points=max(0, min(10_000, int(data.points))),
    )
    db.add(assignment)
    db.commit()
    db.refresh(assignment)
    return svc.assignment_json(assignment)


@router.patch("/classrooms/{classroom_id}/assignments/{assignment_id}")
def update_assignment(
    classroom_id: str,
    assignment_id: str,
    data: ClassroomAssignmentIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    _teacher(db, user, classroom_id)
    row = _assignment(db, classroom_id, assignment_id)
    title = svc.clean_text(data.title, 200)
    if not title:
        raise HTTPException(status_code=400, detail="Give the assignment a title")
    quiz_id = svc.clean_text(data.quizId, 80) or None
    if quiz_id and db.get(models.Quiz, quiz_id) is None:
        raise HTTPException(status_code=404, detail="That quiz no longer exists")
    due_at = row.due_at
    if data.due is not None:
        due_at = svc.parse_when(data.due) if data.due else None
        if data.due and due_at is None:
            raise HTTPException(status_code=400, detail="Use a valid due date")
    row.title = title
    row.instructions = svc.clean_text(data.instructions, 8_000)
    row.quiz_id = quiz_id
    row.due_at = due_at
    row.points = max(0, min(10_000, int(data.points)))
    db.commit()
    db.refresh(row)
    return svc.assignment_json(row)


@router.delete("/classrooms/{classroom_id}/assignments/{assignment_id}")
def delete_assignment(
    classroom_id: str,
    assignment_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    _teacher(db, user, classroom_id)
    row = _assignment(db, classroom_id, assignment_id)
    db.delete(row)
    db.commit()
    return {"ok": True}


# ─────────────────────── student: hand in work ───────────────────────


@router.post("/classrooms/{classroom_id}/assignments/{assignment_id}/submit")
def submit_assignment(
    classroom_id: str,
    assignment_id: str,
    data: ClassroomSubmitIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    _classroom(db, classroom_id)
    member = _member_row(db, user, classroom_id)
    if member is None:
        raise HTTPException(status_code=403, detail="Join this class first")
    assignment = _assignment(db, classroom_id, assignment_id)
    work = db.scalar(
        select(models.ClassroomSubmission).where(
            models.ClassroomSubmission.assignment_id == assignment.id,
            models.ClassroomSubmission.member_id == member.id,
        )
    )
    if work is not None and work.status == "graded":
        raise HTTPException(status_code=400, detail="This work has already been graded")
    if work is None:
        work = models.ClassroomSubmission(assignment_id=assignment.id, member_id=member.id)
        db.add(work)
    now = datetime.now(timezone.utc)
    due = svc.as_utc(assignment.due_at)
    work.status = "late" if due and now > due else "submitted"
    work.submitted_at = now
    if data.score is not None:
        work.score = float(data.score)
        work.total = float(data.total) if data.total is not None else float(assignment.points)
        work.percentage = svc.percentage(work.score, work.total)
    if data.note:
        work.feedback = data.note
    db.commit()
    db.refresh(work)
    return svc.submission_json(work)


@router.post("/classrooms/{classroom_id}/assignments/{assignment_id}/grade")
def grade_submission(
    classroom_id: str,
    assignment_id: str,
    data: ClassroomGradeIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    _teacher(db, user, classroom_id)
    assignment = _assignment(db, classroom_id, assignment_id)
    member = db.get(models.ClassroomMember, data.memberId)
    if member is None or member.classroom_id != classroom_id:
        raise HTTPException(status_code=404, detail="Student not found in this class")
    work = db.scalar(
        select(models.ClassroomSubmission).where(
            models.ClassroomSubmission.assignment_id == assignment.id,
            models.ClassroomSubmission.member_id == member.id,
        )
    )
    if work is None:
        work = models.ClassroomSubmission(assignment_id=assignment.id, member_id=member.id)
        db.add(work)
    status = svc.clean_text(data.status, 20).lower()
    if status not in svc.ASSIGNMENT_STATUSES:
        status = "graded"
    work.status = status
    if data.score is not None:
        work.score = float(data.score)
        work.total = float(data.total) if data.total is not None else float(assignment.points)
        work.percentage = svc.percentage(work.score, work.total)
    work.feedback = svc.clean_text(data.feedback, 4_000)
    work.graded_at = datetime.now(timezone.utc) if status == "graded" else None
    if work.submitted_at is None and status in ("graded", "missing"):
        work.submitted_at = None
    db.commit()
    db.refresh(work)
    return svc.submission_json(work)


# ─────────────────────────── teacher: attendance ───────────────────────────


@router.get("/classrooms/{classroom_id}/attendance")
def get_attendance(
    classroom_id: str,
    day: str | None = None,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    _teacher(db, user, classroom_id)
    target = svc.parse_day(day) if day else datetime.now(timezone.utc).date()
    if target is None:
        raise HTTPException(status_code=400, detail="Use a valid date (YYYY-MM-DD)")
    members = _roster(db, classroom_id)
    users = _users_for(db, members)
    rows = list(
        db.scalars(
            select(models.AttendanceRecord).where(
                models.AttendanceRecord.classroom_id == classroom_id,
                models.AttendanceRecord.day == target,
            )
        ).all()
    )
    by_member = {row.member_id: row for row in rows}
    return {
        "day": target.isoformat(),
        "records": [
            {
                **svc.member_json(member, users.get(member.user_id) if member.user_id else None),
                "status": by_member[member.id].status if member.id in by_member else "",
                "note": by_member[member.id].note if member.id in by_member else "",
            }
            for member in members
        ],
        "summary": svc.attendance_summary(rows),
    }


@router.post("/classrooms/{classroom_id}/attendance")
def save_attendance(
    classroom_id: str,
    data: AttendanceIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    _teacher(db, user, classroom_id)
    day = svc.parse_day(data.day)
    if day is None:
        raise HTTPException(status_code=400, detail="Use a valid date (YYYY-MM-DD)")
    member_ids = {m.id for m in _roster(db, classroom_id)}
    existing = {
        row.member_id: row
        for row in db.scalars(
            select(models.AttendanceRecord).where(
                models.AttendanceRecord.classroom_id == classroom_id,
                models.AttendanceRecord.day == day,
            )
        ).all()
    }
    saved = 0
    for item in data.records:
        if item.memberId not in member_ids:
            continue
        status = svc.clean_text(item.status, 20).lower()
        if status not in svc.ATTENDANCE_STATUSES:
            raise HTTPException(status_code=400, detail=f"Unknown attendance status: {status}")
        row = existing.get(item.memberId)
        if row is None:
            row = models.AttendanceRecord(
                classroom_id=classroom_id,
                member_id=item.memberId,
                day=day,
                status=status,
                note=svc.clean_text(item.note, 200),
            )
            db.add(row)
            existing[item.memberId] = row
        else:
            row.status = status
            row.note = svc.clean_text(item.note, 200)
            row.recorded_at = datetime.now(timezone.utc)
        saved += 1
    db.commit()
    rows = list(existing.values())
    return {"day": day.isoformat(), "saved": saved, "summary": svc.attendance_summary(rows)}


# ───────────────────────── report cards (teacher) ─────────────────────────


@router.get("/classrooms/{classroom_id}/report-cards")
def report_cards(
    classroom_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    _teacher(db, user, classroom_id)
    assignments = _docs(db, classroom_id)
    members = _roster(db, classroom_id)
    users = _users_for(db, members)
    submissions = _submissions(db, [a.id for a in assignments])
    attendance = _attendance(db, classroom_id)
    by_member: dict[int, list[models.ClassroomSubmission]] = {}
    for submission in submissions:
        by_member.setdefault(submission.member_id, []).append(submission)
    cards = [
        svc.report_card(
            member,
            assignments,
            by_member.get(member.id, []),
            [a for a in attendance if a.member_id == member.id],
            users.get(member.user_id) if member.user_id else None,
        )
        for member in members
    ]
    return {
        "classroom": {"id": classroom_id, "name": _classroom(db, classroom_id).name},
        "assignmentCount": len(assignments),
        "cards": cards,
        "average": svc.average([c["average"] for c in cards if c["average"] is not None]),
    }
