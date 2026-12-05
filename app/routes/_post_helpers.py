"""Shared FastAPI query-filter and post-detail helpers reused across route modules."""

from __future__ import annotations

from fastapi import Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import (
    AssignedDepartment,
    Attachment,
    Comment,
    Post,
    PostCategory,
    PostPriority,
    PostStatus,
    User,
    Vote,
)
from app.schemas import PostDetail, build_post_detail
from app.services.report_service import PostFilters


def get_post_filter_params(
    q: str | None = Query(default=None),
    category: PostCategory | None = Query(default=None),
    status_filter: list[PostStatus] | None = Query(default=None, alias="status"),
    priority: PostPriority | None = Query(default=None),
    department: AssignedDepartment | None = Query(default=None),
    include_archived: bool = Query(default=False),
) -> PostFilters:
    """Parse shared HTTP filter query parameters for feed and export endpoints."""
    return PostFilters(
        q=q,
        category=category,
        status=tuple(status_filter) if status_filter else None,
        priority=priority,
        department=department,
        include_archived=include_archived,
    )


def load_post_for_detail(db: Session, post_id: int) -> Post | None:
    """Load a Post with author, duplicate_of parent, and lightweight attachment metadata."""
    stmt = (
        select(Post)
        .where(Post.id == post_id)
        .options(
            joinedload(Post.author),
            joinedload(Post.duplicate_of),
            joinedload(Post.attachment).load_only(
                Attachment.id,
                Attachment.filename,
                Attachment.mime_type,
                Attachment.size_bytes,
                Attachment.width,
                Attachment.height,
            ),
        )
    )
    return db.scalar(stmt)


def build_detail_response(
    db: Session,
    post: Post,
    current_user: User | None,
) -> PostDetail:
    """Build PostDetail response including comments and viewer's vote state."""
    comments = list(
        db.scalars(
            select(Comment)
            .where(Comment.post_id == post.id)
            .options(joinedload(Comment.author))
            .order_by(Comment.created_at.asc(), Comment.id.asc())
        ).all()
    )
    has_voted = False
    if current_user is not None:
        has_voted = (
            db.scalar(
                select(Vote.id).where(
                    Vote.post_id == post.id,
                    Vote.user_id == current_user.id,
                )
            )
            is not None
        )
    return build_post_detail(
        post,
        current_user=current_user,
        has_voted=has_voted,
        comments=comments,
    )
