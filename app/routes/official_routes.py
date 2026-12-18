"""University Official triage, KPI summary, CSV streaming, and PDF export endpoints."""

from __future__ import annotations

import socket

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.auth import require_official
from app.database import get_db
from app.models import Post, PostStatus, User
from app.routes._post_helpers import (
    build_detail_response,
    get_post_filter_params,
    load_post_for_detail,
)
from app.schemas import (
    DepartmentSuggestionRequest,
    DepartmentSuggestionResponse,
    OfficialSummaryResponse,
    PostDetail,
    TriageRequest,
)
from app.services.department_service import suggest_department
from app.services.report_service import (
    PostFilters,
    build_status_report_pdf,
    get_official_summary,
    stream_posts_csv,
)

DUPLICATE_LINK_LOCK_ID = 322002

router = APIRouter(
    prefix="/api/official",
    tags=["official"],
    dependencies=[Depends(require_official)],
)


def _validate_duplicate_target(db: Session, *, post_id: int, target_id: int) -> None:
    """Reject self-links, missing/archived targets, and transitive duplicate cycles."""
    if target_id == post_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A post cannot be marked as a duplicate of itself",
        )

    target = db.execute(
        select(Post.id, Post.is_archived, Post.duplicate_of_id).where(Post.id == target_id)
    ).first()
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Duplicate target post does not exist",
        )
    if target.is_archived:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Cannot link a post as a duplicate of an archived post",
        )

    visited: set[int] = {post_id, target.id}
    cursor_id: int | None = target.duplicate_of_id
    while cursor_id is not None:
        if cursor_id == post_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Circular duplicate link detected",
            )
        if cursor_id in visited:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Target post is part of a circular duplicate chain",
            )
        visited.add(cursor_id)
        cursor_id = db.scalar(select(Post.duplicate_of_id).where(Post.id == cursor_id))


@router.patch("/posts/{post_id}/triage", response_model=PostDetail)
def triage_post(
    post_id: int,
    payload: TriageRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_official),
) -> PostDetail:
    """Update triage metadata, link non-cyclic duplicates, or archive/unarchive a post."""
    linking_duplicate = (
        "duplicate_of_id" in payload.model_fields_set
        and payload.duplicate_of_id is not None
    )
    if linking_duplicate:
        # Serialize non-null duplicate mutations across replicas to prevent concurrent cycles.
        db.execute(
            text("SELECT pg_advisory_xact_lock(:lock_id)"),
            {"lock_id": DUPLICATE_LINK_LOCK_ID},
        )

    post = db.get(Post, post_id)
    if post is None:
        if linking_duplicate:
            db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")

    changed = False

    if "duplicate_of_id" in payload.model_fields_set:
        if payload.duplicate_of_id is None:
            post.duplicate_of_id = None
            changed = True
        elif payload.duplicate_of_id != post.duplicate_of_id:
            try:
                _validate_duplicate_target(
                    db,
                    post_id=post.id,
                    target_id=payload.duplicate_of_id,
                )
            except HTTPException:
                db.rollback()
                raise
            post.duplicate_of_id = payload.duplicate_of_id
            if "status" not in payload.model_fields_set:
                post.status = PostStatus.CLOSED
            changed = True

    if "status" in payload.model_fields_set and payload.status is not None:
        post.status = payload.status
        changed = True

    if "priority" in payload.model_fields_set and payload.priority is not None:
        post.priority = payload.priority
        changed = True

    if "assigned_department" in payload.model_fields_set:
        post.assigned_department = (
            payload.assigned_department.value
            if payload.assigned_department is not None
            else None
        )
        changed = True

    if "official_note" in payload.model_fields_set:
        post.official_note = payload.official_note
        changed = True

    if "is_archived" in payload.model_fields_set and payload.is_archived is not None:
        post.is_archived = payload.is_archived
        changed = True

    if changed:
        post.updated_at = func.now()
        db.commit()
    elif linking_duplicate:
        db.rollback()

    refreshed = load_post_for_detail(db, post_id)
    assert refreshed is not None
    return build_detail_response(db, refreshed, current_user)


@router.get("/summary", response_model=OfficialSummaryResponse)
def get_summary(db: Session = Depends(get_db)) -> OfficialSummaryResponse:
    """Return live SQL KPI aggregations, top 10 unresolved issues, and 7-day trend."""
    return get_official_summary(db)


@router.post("/suggest-department", response_model=DepartmentSuggestionResponse)
def suggest_post_department(
    payload: DepartmentSuggestionRequest,
) -> DepartmentSuggestionResponse:
    """Suggest an owning department and confidence score without modifying the database."""
    prediction = suggest_department(
        category=payload.category,
        title=payload.title,
        description=payload.description,
        location=payload.location,
    )
    return DepartmentSuggestionResponse(**prediction)


@router.get("/export.csv")
def export_csv(
    filters: PostFilters = Depends(get_post_filter_params),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Stream all matching filtered campus issues as an uncapped CSV download."""
    return StreamingResponse(
        stream_posts_csv(db, filters),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="flagged_issues.csv"',
        },
    )


@router.get("/export.pdf")
def export_pdf(
    filters: PostFilters = Depends(get_post_filter_params),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> Response:
    """Generate an in-memory ReportLab PDF status report with full KPIs and capped rows."""
    pdf_bytes = build_status_report_pdf(
        db,
        filters,
        limit=limit,
        host=socket.gethostname(),
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="flagged_report.pdf"',
            "Content-Length": str(len(pdf_bytes)),
        },
    )
