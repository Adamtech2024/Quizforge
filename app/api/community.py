"""Community: posts, polls, replies, likes, reports, badges, moderation."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.api import ai as ai_api
from app.accounts.auth import require_admin, require_user
from app.db import get_db
from app.deps import optional_user
from app.schemas import (
    CommunityModerationIn,
    CommunityPostIn,
    CommunityPostPatchIn,
    CommunityReplyIn,
    CommunityReportIn,
    CommunityVoteIn,
)
from app.security import iso
from app.services import community as svc
from app.services.community import new_id

log = logging.getLogger("quizforge.community")
router = APIRouter(prefix="/api/v1/community", tags=["community"])

STATUS_VISIBLE = "visible"


def _author(user: models.User | None) -> dict:
    if user is None:
        return {"id": None, "username": "", "displayName": "Deleted user", "avatarUrl": ""}
    return {
        "id": user.id,
        "username": user.username,
        "displayName": user.display_name or user.username,
        "avatarUrl": user.avatar_url or "",
    }


def _liked(db: Session, viewer: models.User | None, target_type: str, target_id: str) -> bool:
    if viewer is None:
        return False
    return (
        db.scalar(
            select(models.CommunityLike.id).where(
                models.CommunityLike.user_id == viewer.id,
                models.CommunityLike.target_type == target_type,
                models.CommunityLike.target_id == target_id,
            )
        )
        is not None
    )


def _poll_data(
    db: Session, post: models.CommunityPost, viewer: models.User | None
) -> tuple[list[int], int, int | None]:
    options = post.poll_options or []
    counts = [0] * len(options)
    my_vote: int | None = None
    rows = db.scalars(
        select(models.CommunityPollVote).where(models.CommunityPollVote.post_id == post.id)
    ).all()
    for row in rows:
        if 0 <= row.option_index < len(counts):
            counts[row.option_index] += 1
        if viewer is not None and row.user_id == viewer.id:
            my_vote = row.option_index
    return counts, sum(counts), my_vote


def _post_json(db: Session, post: models.CommunityPost, viewer: models.User | None) -> dict:
    author = db.get(models.User, post.author_id)
    counts, total, my_vote = _poll_data(db, post, viewer)
    return {
        "id": post.id,
        "kind": post.kind,
        "title": post.title,
        "body": post.body,
        "tags": post.tags or [],
        "linkUrl": post.link_url,
        "imageUrl": post.image_url,
        "pollOptions": post.poll_options or [],
        "pollVotes": counts,
        "pollTotal": total,
        "myVote": my_vote,
        "status": post.status,
        "pinned": bool(post.pinned),
        "likeCount": post.like_count,
        "replyCount": post.reply_count,
        "likedByMe": _liked(db, viewer, "post", post.id),
        "mine": viewer is not None and post.author_id == viewer.id,
        "author": _author(author),
        "createdAt": iso(post.created_at),
        "updatedAt": iso(post.updated_at),
    }


def _reply_json(db: Session, reply: models.CommunityReply, viewer: models.User | None) -> dict:
    author = db.get(models.User, reply.author_id)
    return {
        "id": reply.id,
        "postId": reply.post_id,
        "parentId": reply.parent_id,
        "body": reply.body,
        "status": reply.status,
        "likeCount": reply.like_count,
        "likedByMe": _liked(db, viewer, "reply", str(reply.id)),
        "mine": viewer is not None and reply.author_id == viewer.id,
        "author": _author(author),
        "createdAt": iso(reply.created_at),
    }


def _visible_post(db: Session, post_id: str, viewer: models.User | None) -> models.CommunityPost:
    post = db.get(models.CommunityPost, post_id)
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")
    if post.status != STATUS_VISIBLE and not (
        viewer is not None and (post.author_id == viewer.id or viewer.is_admin)
    ):
        raise HTTPException(status_code=404, detail="Post not found")
    return post


def _set_reply_status(
    db: Session, reply: models.CommunityReply, status: str, *, cascade: bool = False
) -> None:
    """Soft-delete a reply, optionally together with its one level of children."""
    reply.status = status
    if not cascade:
        return
    children = db.scalars(
        select(models.CommunityReply).where(models.CommunityReply.parent_id == reply.id)
    ).all()
    for child in children:
        child.status = status


def _sync_reply_count(db: Session, post: models.CommunityPost) -> None:
    post.reply_count = int(
        db.scalar(
            select(func.count())
            .select_from(models.CommunityReply)
            .where(
                models.CommunityReply.post_id == post.id,
                models.CommunityReply.status == STATUS_VISIBLE,
            )
        )
        or 0
    )


def _target_preview(db: Session, target_type: str, target_id: str) -> dict | None:
    if target_type == "post":
        post = db.get(models.CommunityPost, target_id)
        if post is None:
            return None
        author = db.get(models.User, post.author_id)
        return {
            "type": "post",
            "id": post.id,
            "title": post.title,
            "body": (post.body or "")[:400],
            "status": post.status,
            "author": _author(author),
        }
    if target_type == "reply":
        try:
            reply_id = int(target_id)
        except ValueError:
            return None
        reply = db.get(models.CommunityReply, reply_id)
        if reply is None:
            return None
        author = db.get(models.User, reply.author_id)
        return {
            "type": "reply",
            "id": str(reply.id),
            "title": "",
            "body": (reply.body or "")[:400],
            "status": reply.status,
            "author": _author(author),
        }
    return None


# ───────────────────────────── public reads ─────────────────────────────


@router.get("/feed")
def feed(
    sort: str = "new",
    tag: str = "",
    kind: str = "",
    offset: int = 0,
    limit: int = 12,
    user: models.User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    offset = max(0, min(int(offset or 0), 5_000))
    limit = max(1, min(int(limit or 12), 50))
    query = select(models.CommunityPost).where(models.CommunityPost.status == STATUS_VISIBLE)
    if kind in svc.KINDS:
        query = query.where(models.CommunityPost.kind == kind)
    posts = list(db.scalars(query).all())

    clean_tag = svc.clean_tags([tag])
    if clean_tag:
        wanted = clean_tag[0]
        posts = [p for p in posts if wanted in (p.tags or [])]

    if sort == "top":
        posts.sort(key=lambda p: (p.like_count + p.reply_count * 2), reverse=True)
        posts.sort(key=lambda p: bool(p.pinned), reverse=True)
    else:
        posts.sort(key=lambda p: p.created_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        posts.sort(key=lambda p: bool(p.pinned), reverse=True)

    total = len(posts)
    page = posts[offset : offset + limit]
    return {
        "posts": [_post_json(db, post, user) for post in page],
        "total": total,
        "offset": offset,
        "limit": limit,
        "hasMore": total > offset + limit,
    }


@router.get("/tags")
def tags(db: Session = Depends(get_db)):
    counts: dict[str, int] = {}
    posts = db.scalars(
        select(models.CommunityPost).where(models.CommunityPost.status == STATUS_VISIBLE)
    ).all()
    for post in posts:
        for tag in post.tags or []:
            counts[tag] = counts.get(tag, 0) + 1
    ordered = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:20]
    return {"tags": [{"tag": tag, "count": count} for tag, count in ordered]}


@router.get("/profile/{username}")
def profile(
    username: str,
    user: models.User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    person = db.scalar(select(models.User).where(models.User.username == username))
    if person is None:
        raise HTTPException(status_code=404, detail="User not found")
    posts = list(
        db.scalars(
            select(models.CommunityPost).where(
                models.CommunityPost.author_id == person.id,
                models.CommunityPost.status == STATUS_VISIBLE,
            )
        ).all()
    )
    replies = list(
        db.scalars(
            select(models.CommunityReply).where(
                models.CommunityReply.author_id == person.id,
                models.CommunityReply.status == STATUS_VISIBLE,
            )
        ).all()
    )
    likes_received = sum(post.like_count for post in posts) + sum(
        reply.like_count for reply in replies
    )
    poll_count = len([post for post in posts if post.kind == "poll"])
    posts.sort(
        key=lambda p: p.created_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True
    )
    return {
        "user": _author(person),
        "stats": {
            "posts": len(posts),
            "replies": len(replies),
            "likesReceived": likes_received,
            "polls": poll_count,
        },
        "badges": svc.badges(
            post_count=len(posts),
            reply_count=len(replies),
            likes_received=likes_received,
            poll_count=poll_count,
            is_admin=bool(person.is_admin),
        ),
        "recentPosts": [_post_json(db, post, user) for post in posts[:5]],
    }


@router.get("/posts/{post_id}")
def post_detail(
    post_id: str,
    user: models.User | None = Depends(optional_user),
    db: Session = Depends(get_db),
):
    post = _visible_post(db, post_id, user)
    replies = list(
        db.scalars(
            select(models.CommunityReply)
            .where(models.CommunityReply.post_id == post.id)
            .order_by(models.CommunityReply.created_at)
        ).all()
    )
    by_id = {reply.id: reply for reply in replies}

    def _shown(reply: models.CommunityReply) -> bool:
        if user is not None and (reply.author_id == user.id or user.is_admin):
            return True
        if reply.status != STATUS_VISIBLE:
            return False
        if reply.parent_id is None:
            return True
        parent = by_id.get(reply.parent_id)
        return parent is not None and parent.status == STATUS_VISIBLE

    visible = [reply for reply in replies if _shown(reply)]
    return {
        "post": _post_json(db, post, user),
        "replies": [_reply_json(db, reply, user) for reply in visible],
    }


# ───────────────────────────── writing ─────────────────────────────


@router.post("/posts", status_code=201)
def create_post(
    data: CommunityPostIn,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "community-post", limit=30)
    kind = svc.clean_text(data.kind, 20).lower()
    if kind not in svc.KINDS:
        raise HTTPException(status_code=400, detail="Choose discussion or poll")
    title = svc.clean_text(data.title, 200)
    body = svc.clean_text(data.body, 20_000)
    if not body and not title:
        raise HTTPException(status_code=400, detail="Write something first")
    poll_options = svc.clean_poll(data.pollOptions) if kind == "poll" else []
    if kind == "poll" and len(poll_options) < 2:
        raise HTTPException(status_code=400, detail="Add at least two poll options")
    post = models.CommunityPost(
        id=new_id("post"),
        author_id=user.id,
        kind=kind,
        title=title,
        body=body,
        tags=svc.clean_tags(data.tags),
        link_url=svc.safe_media_url(data.linkUrl),
        image_url=svc.safe_media_url(data.imageUrl),
        poll_options=poll_options,
        status=STATUS_VISIBLE,
    )
    db.add(post)
    db.commit()
    db.refresh(post)
    return _post_json(db, post, user)


@router.patch("/posts/{post_id}")
def update_post(
    post_id: str,
    data: CommunityPostPatchIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    post = _visible_post(db, post_id, user)
    if post.author_id != user.id:
        raise HTTPException(status_code=403, detail="Only the author can edit this post")
    if data.title is not None:
        post.title = svc.clean_text(data.title, 200)
    if data.body is not None:
        post.body = svc.clean_text(data.body, 20_000)
    if data.tags is not None:
        post.tags = svc.clean_tags(data.tags)
    if data.linkUrl is not None:
        post.link_url = svc.safe_media_url(data.linkUrl)
    if data.imageUrl is not None:
        post.image_url = svc.safe_media_url(data.imageUrl)
    if not post.body and not post.title:
        raise HTTPException(status_code=400, detail="Write something first")
    db.commit()
    db.refresh(post)
    return _post_json(db, post, user)


@router.delete("/posts/{post_id}")
def delete_post(
    post_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    post = _visible_post(db, post_id, user)
    if post.author_id != user.id and not user.is_admin:
        raise HTTPException(status_code=403, detail="Only the author or a moderator can delete this")
    post.status = "removed"
    db.commit()
    return {"ok": True}


@router.post("/posts/{post_id}/like")
def toggle_post_like(
    post_id: str,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    post = _visible_post(db, post_id, user)
    like = db.scalar(
        select(models.CommunityLike).where(
            models.CommunityLike.user_id == user.id,
            models.CommunityLike.target_type == "post",
            models.CommunityLike.target_id == post.id,
        )
    )
    if like is not None:
        db.delete(like)
        post.like_count = max(0, post.like_count - 1)
        liked = False
    else:
        db.add(
            models.CommunityLike(
                user_id=user.id, target_type="post", target_id=post.id
            )
        )
        post.like_count += 1
        liked = True
    db.commit()
    return {"liked": liked, "likeCount": post.like_count}


@router.post("/posts/{post_id}/vote")
def vote_poll(
    post_id: str,
    data: CommunityVoteIn,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    post = _visible_post(db, post_id, user)
    if post.kind != "poll":
        raise HTTPException(status_code=400, detail="This post is not a poll")
    options = post.poll_options or []
    if data.optionIndex >= len(options):
        raise HTTPException(status_code=400, detail="Choose one of the poll options")
    vote = db.scalar(
        select(models.CommunityPollVote).where(
            models.CommunityPollVote.post_id == post.id,
            models.CommunityPollVote.user_id == user.id,
        )
    )
    if vote is None:
        vote = models.CommunityPollVote(
            post_id=post.id, user_id=user.id, option_index=data.optionIndex
        )
        db.add(vote)
    else:
        vote.option_index = data.optionIndex
    db.commit()
    counts, total, my_vote = _poll_data(db, post, user)
    return {"pollVotes": counts, "pollTotal": total, "myVote": my_vote}


@router.post("/posts/{post_id}/replies", status_code=201)
def create_reply(
    post_id: str,
    data: CommunityReplyIn,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "community-reply", limit=60)
    post = _visible_post(db, post_id, user)
    body = svc.clean_text(data.body, 10_000)
    if not body:
        raise HTTPException(status_code=400, detail="Write a reply first")
    parent_id = data.parentId
    if parent_id is not None:
        parent = db.get(models.CommunityReply, parent_id)
        if parent is None or parent.post_id != post.id or parent.status != STATUS_VISIBLE:
            raise HTTPException(status_code=404, detail="That reply is not available")
        if parent.parent_id is not None:
            parent_id = parent.parent_id
    reply = models.CommunityReply(
        post_id=post.id,
        author_id=user.id,
        parent_id=parent_id,
        body=body,
        status=STATUS_VISIBLE,
    )
    db.add(reply)
    db.flush()
    _sync_reply_count(db, post)
    db.commit()
    db.refresh(reply)
    return {"reply": _reply_json(db, reply, user), "replyCount": post.reply_count}


@router.delete("/replies/{reply_id}")
def delete_reply(
    reply_id: int,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    reply = db.get(models.CommunityReply, reply_id)
    if reply is None:
        raise HTTPException(status_code=404, detail="Reply not found")
    if reply.author_id != user.id and not user.is_admin:
        raise HTTPException(status_code=403, detail="Only the author or a moderator can delete this")
    _set_reply_status(db, reply, "removed", cascade=True)
    db.flush()
    post = db.get(models.CommunityPost, reply.post_id)
    if post is not None:
        _sync_reply_count(db, post)
    db.commit()
    return {"ok": True}


@router.post("/replies/{reply_id}/like")
def toggle_reply_like(
    reply_id: int,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    reply = db.get(models.CommunityReply, reply_id)
    if reply is None or reply.status != STATUS_VISIBLE:
        raise HTTPException(status_code=404, detail="Reply not found")
    like = db.scalar(
        select(models.CommunityLike).where(
            models.CommunityLike.user_id == user.id,
            models.CommunityLike.target_type == "reply",
            models.CommunityLike.target_id == str(reply.id),
        )
    )
    if like is not None:
        db.delete(like)
        reply.like_count = max(0, reply.like_count - 1)
        liked = False
    else:
        db.add(
            models.CommunityLike(
                user_id=user.id, target_type="reply", target_id=str(reply.id)
            )
        )
        reply.like_count += 1
        liked = True
    db.commit()
    return {"liked": liked, "likeCount": reply.like_count}


@router.post("/report", status_code=201)
def report_target(
    data: CommunityReportIn,
    request: Request,
    user: models.User = Depends(require_user),
    db: Session = Depends(get_db),
):
    ai_api._check_rate(request, "community-report", limit=30)
    target_type = svc.clean_text(data.targetType, 10).lower()
    if target_type not in ("post", "reply"):
        raise HTTPException(status_code=400, detail="Unknown report target")
    target = _target_preview(db, target_type, data.targetId)
    if target is None or target["status"] != STATUS_VISIBLE:
        raise HTTPException(status_code=404, detail="That content is not available")
    reason = svc.clean_text(data.reason, 40).lower()
    if reason not in svc.REASONS:
        reason = "other"
    existing = db.scalar(
        select(models.CommunityReport).where(
            models.CommunityReport.reporter_id == user.id,
            models.CommunityReport.target_type == target_type,
            models.CommunityReport.target_id == data.targetId,
            models.CommunityReport.status == "open",
        )
    )
    if existing is not None:
        return {
            "id": existing.id,
            "status": existing.status,
            "reason": existing.reason,
            "alreadyReported": True,
        }
    report = models.CommunityReport(
        reporter_id=user.id,
        target_type=target_type,
        target_id=data.targetId,
        reason=reason,
        note=svc.clean_text(data.note, 1_000),
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return {
        "id": report.id,
        "status": report.status,
        "reason": report.reason,
        "alreadyReported": False,
    }


# ─────────────────────────── moderation ───────────────────────────


def _report_json(db: Session, report: models.CommunityReport) -> dict:
    return {
        "id": report.id,
        "targetType": report.target_type,
        "targetId": report.target_id,
        "reason": report.reason,
        "reasonLabel": svc.reason_label(report.reason),
        "note": report.note,
        "status": report.status,
        "reporter": _author(db.get(models.User, report.reporter_id)),
        "target": _target_preview(db, report.target_type, report.target_id),
        "createdAt": iso(report.created_at),
        "resolvedAt": iso(report.resolved_at),
    }


@router.get("/moderation")
def moderation_queue(
    user: models.User = Depends(require_admin), db: Session = Depends(get_db)
):
    reports = list(
        db.scalars(
            select(models.CommunityReport)
            .where(models.CommunityReport.status == "open")
            .order_by(models.CommunityReport.created_at.desc())
        ).all()
    )
    hidden = list(
        db.scalars(
            select(models.CommunityPost).where(models.CommunityPost.status != STATUS_VISIBLE)
        ).all()
    )
    return {
        "reports": [_report_json(db, report) for report in reports],
        "hiddenPosts": [
            {
                "id": post.id,
                "title": post.title,
                "body": (post.body or "")[:200],
                "status": post.status,
                "author": _author(db.get(models.User, post.author_id)),
                "createdAt": iso(post.created_at),
            }
            for post in hidden[:50]
        ],
    }


@router.post("/moderation/{report_id}")
def moderate(
    report_id: int,
    data: CommunityModerationIn,
    user: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    report = db.get(models.CommunityReport, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    action = svc.clean_text(data.action, 20).lower()
    if action not in svc.ACTIONS:
        raise HTTPException(status_code=400, detail="Unknown moderation action")
    if action != "dismiss":
        if report.target_type == "post":
            target = db.get(models.CommunityPost, report.target_id)
            if target is None:
                raise HTTPException(status_code=404, detail="Content not found")
            target.status = "visible" if action == "restore" else (
                "hidden" if action == "hide" else "removed"
            )
        else:
            try:
                reply_id = int(report.target_id)
            except ValueError:
                raise HTTPException(status_code=404, detail="Content not found") from None
            target = db.get(models.CommunityReply, reply_id)
            if target is None:
                raise HTTPException(status_code=404, detail="Content not found")
            new_status = "visible" if action == "restore" else (
                "hidden" if action == "hide" else "removed"
            )
            _set_reply_status(db, target, new_status, cascade=action != "restore")
            if action == "restore":
                children = db.scalars(
                    select(models.CommunityReply).where(
                        models.CommunityReply.parent_id == target.id,
                        models.CommunityReply.status != STATUS_VISIBLE,
                    )
                ).all()
                for child in children:
                    child.status = STATUS_VISIBLE
            db.flush()
            post = db.get(models.CommunityPost, target.post_id)
            if post is not None:
                _sync_reply_count(db, post)
    report.status = "dismissed" if action == "dismiss" else "resolved"
    report.resolved_at = datetime.now(timezone.utc)
    report.resolved_by = user.id
    db.commit()
    return {"ok": True, "action": action, "report": _report_json(db, report)}


@router.post("/posts/{post_id}/status")
def set_post_status(
    post_id: str,
    data: CommunityModerationIn,
    user: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    post = db.get(models.CommunityPost, post_id)
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")
    action = svc.clean_text(data.action, 20).lower()
    if action not in ("hide", "remove", "restore"):
        raise HTTPException(status_code=400, detail="Unknown moderation action")
    post.status = "visible" if action == "restore" else (
        "hidden" if action == "hide" else "removed"
    )
    db.commit()
    return {"ok": True, "status": post.status}


@router.post("/posts/{post_id}/pin")
def pin_post(
    post_id: str,
    user: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    post = _visible_post(db, post_id, user)
    post.pinned = not post.pinned
    db.commit()
    return {"pinned": bool(post.pinned)}
