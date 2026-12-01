"""Post feed, full-text search, CRUD, voting, and comment endpoints."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError
from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.auth import (
    bearer_scheme,
    get_current_user,
    get_optional_user,
    get_settings,
    is_official,
    verify_bearer_token_stateless,
)
from app.config import Settings
from app.database import get_db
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
from app.routes._multipart import InMemoryUpload, parse_multipart_in_memory
from app.schemas import (
    CommentCreate,
    CommentOut,
    PaginatedPostsResponse,
    PostCreate,
    PostDetail,
    PostSort,
    PostUpdate,
    VoteResponse,
    build_comment_out,
    build_post_detail,
    build_post_summary,
)
from app.services.image_service import process_image_bytes

router = APIRouter(prefix="/api/posts", tags=["posts"])


def _build_create_post_openapi_extra() -> dict[str, Any]:
    raw_schema = PostCreate.model_json_schema()
    defs = raw_schema.pop("$defs", {})
    properties: dict[str, Any] = {}
    for prop_name, prop_schema in raw_schema.get("properties", {}).items():
        ref = prop_schema.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            properties[prop_name] = defs[ref.removeprefix("#/$defs/")]
        else:
            properties[prop_name] = prop_schema

    json_schema = {
        "type": "object",
        "required": raw_schema.get("required", []),
        "properties": properties,
    }
    multipart_schema = {
        **json_schema,
        "properties": {
            **properties,
            "photo": {"type": "string", "format": "binary"},
        },
    }
    return {
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": json_schema},
                "multipart/form-data": {"schema": multipart_schema},
            },
        }
    }


_CREATE_POST_OPENAPI_EXTRA = _build_create_post_openapi_extra()


class _PostAction(StrEnum):
    EDIT = "edit"
    DELETE = "delete"


_ACTION_VERBS: dict[_PostAction, tuple[str, str]] = {
    _PostAction.EDIT: ("edit", "edited"),
    _PostAction.DELETE: ("delete", "deleted"),
}


@dataclass(frozen=True)
class _CreatePostInput:
    post: PostCreate
    photo: InMemoryUpload | None


@dataclass(frozen=True)
class _PostFilters:
    q: str | None = None
    category: PostCategory | None = None
    status: PostStatus | None = None
    priority: PostPriority | None = None
    department: AssignedDepartment | None = None
    include_archived: bool = False


def _parse_bool_form_field(value: str) -> bool | str:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off", ""}:
        return False
    return value


def _validation_error(
    loc: tuple[str | int, ...],
    msg: str,
    err_type: str = "value_error",
) -> RequestValidationError:
    return RequestValidationError(
        [{"type": err_type, "loc": list(loc), "msg": msg, "input": None}]
    )


def _validate_post_create(raw_data: dict[str, Any]) -> PostCreate:
    try:
        return PostCreate.model_validate(raw_data)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc


async def _parse_create_post_payload(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    app_settings: Settings = Depends(get_settings),
) -> _CreatePostInput:
    """Validate JWT statelessly, then parse JSON or in-memory multipart before touching DB."""
    verify_bearer_token_stateless(credentials, app_settings)

    content_type = (request.headers.get("content-type") or "").lower()
    if content_type.startswith("multipart/form-data"):
        parsed_form = await parse_multipart_in_memory(
            request,
            max_upload_mb=app_settings.max_upload_mb,
        )
        raw_fields: dict[str, Any] = {}
        for field in ("title", "description", "category", "location"):
            if field in parsed_form.files:
                raise _validation_error(("body", field), "Expected text value", "string_type")
            if field in parsed_form.fields:
                raw_fields[field] = parsed_form.fields[field]

        if "is_anonymous" in parsed_form.files:
            raise _validation_error(("body", "is_anonymous"), "Expected boolean string", "bool_parsing")
        if "is_anonymous" in parsed_form.fields:
            raw_fields["is_anonymous"] = _parse_bool_form_field(parsed_form.fields["is_anonymous"])

        post_data = _validate_post_create(raw_fields)

        raw_photo: InMemoryUpload | None = None
        if "photo" in parsed_form.files:
            candidate = parsed_form.files["photo"]
            # Ignore unpopulated HTML file inputs (`<input type="file">` left blank).
            if candidate.filename or candidate.data:
                raw_photo = candidate
        elif parsed_form.fields.get("photo", "").strip():
            raise _validation_error(("body", "photo"), "Expected uploaded image file", "value_error")

        return _CreatePostInput(post=post_data, photo=raw_photo)

    try:
        raw_body = await request.body()
        body = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _validation_error(("body",), "Invalid JSON request body", "json_invalid") from exc

    if not isinstance(body, dict):
        raise _validation_error(("body",), "Input should be a valid JSON object", "dict_type")

    return _CreatePostInput(post=_validate_post_create(body), photo=None)


def _apply_post_filters(stmt: Select, filters: _PostFilters) -> Select:
    if not filters.include_archived:
        stmt = stmt.where(Post.is_archived.is_(False))
    if filters.q and filters.q.strip():
        stmt = stmt.where(
            Post.search_tsv.op("@@")(func.plainto_tsquery("english", filters.q.strip()))
        )
    if filters.category is not None:
        stmt = stmt.where(Post.category == filters.category)
    if filters.status is not None:
        stmt = stmt.where(Post.status == filters.status)
    if filters.priority is not None:
        stmt = stmt.where(Post.priority == filters.priority)
    if filters.department is not None:
        stmt = stmt.where(Post.assigned_department == filters.department.value)
    return stmt


def _apply_post_sort(stmt: Select, sort: PostSort) -> Select:
    if sort == PostSort.NEWEST:
        return stmt.order_by(Post.created_at.desc(), Post.id.desc())
    if sort == PostSort.DISCUSSED:
        return stmt.order_by(Post.comment_count.desc(), Post.created_at.desc(), Post.id.desc())
    return stmt.order_by(Post.vote_count.desc(), Post.created_at.desc(), Post.id.desc())


def _ensure_visible_or_404(is_archived: bool, current_user: User | None) -> None:
    if is_archived and not is_official(current_user):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")


def _load_post_for_detail(db: Session, post_id: int) -> Post | None:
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


def _get_visible_post_or_404(db: Session, post_id: int, current_user: User | None) -> Post:
    post = _load_post_for_detail(db, post_id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    _ensure_visible_or_404(post.is_archived, current_user)
    return post


def _ensure_post_visible_for_write(db: Session, post_id: int, current_user: User) -> None:
    row = db.execute(select(Post.id, Post.is_archived).where(Post.id == post_id)).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    _ensure_visible_or_404(row.is_archived, current_user)


def _build_detail_response(
    db: Session,
    post: Post,
    current_user: User | None,
) -> PostDetail:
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


def _enforce_edit_or_delete_permission(post: Post, current_user: User, action: _PostAction) -> None:
    if is_official(current_user):
        return
    base_verb, past_verb = _ACTION_VERBS[action]
    if post.author_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You can only {base_verb} your own posts",
        )
    if post.status != PostStatus.OPEN:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Posts can only be {past_verb} while status is 'open'",
        )


def _apply_vote_delta(db: Session, post_id: int, *, increment: bool) -> VoteResponse:
    next_count_expr = Post.vote_count + 1 if increment else func.greatest(Post.vote_count - 1, 0)
    new_count = db.execute(
        update(Post)
        .where(Post.id == post_id)
        .values(vote_count=next_count_expr)
        .returning(Post.vote_count)
    ).scalar_one_or_none()
    if new_count is None:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    db.commit()
    return VoteResponse(voted=increment, vote_count=new_count)


@router.get("", response_model=PaginatedPostsResponse)
def list_posts(
    q: str | None = Query(default=None),
    category: PostCategory | None = Query(default=None),
    status_filter: PostStatus | None = Query(default=None, alias="status"),
    priority: PostPriority | None = Query(default=None),
    department: AssignedDepartment | None = Query(default=None),
    sort: PostSort = Query(default=PostSort.TOP),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    include_archived: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> PaginatedPostsResponse:
    """List paginated campus issues with PostgreSQL full-text search, filters, and sorting."""
    filters = _PostFilters(
        q=q,
        category=category,
        status=status_filter,
        priority=priority,
        department=department,
        include_archived=include_archived and is_official(current_user),
    )

    total = db.scalar(_apply_post_filters(select(func.count(Post.id)), filters)) or 0

    posts_stmt = (
        _apply_post_sort(_apply_post_filters(select(Post), filters), sort)
        .options(
            joinedload(Post.author),
            joinedload(Post.attachment).load_only(Attachment.id),
        )
        .limit(limit)
        .offset(offset)
    )
    posts = list(db.scalars(posts_stmt).all())

    voted_post_ids: set[int] = set()
    if current_user is not None and posts:
        post_ids = [post.id for post in posts]
        voted_post_ids = set(
            db.scalars(
                select(Vote.post_id).where(
                    Vote.user_id == current_user.id,
                    Vote.post_id.in_(post_ids),
                )
            ).all()
        )

    items = [
        build_post_summary(
            post,
            current_user=current_user,
            has_voted=(post.id in voted_post_ids),
        )
        for post in posts
    ]
    has_more = (offset + len(items)) < total
    next_offset = (offset + len(items)) if has_more else None
    return PaginatedPostsResponse(
        items=items,
        total=total,
        next_offset=next_offset,
        has_more=has_more,
    )


@router.post(
    "",
    response_model=PostDetail,
    status_code=status.HTTP_201_CREATED,
    openapi_extra=_CREATE_POST_OPENAPI_EXTRA,
)
def create_post(
    parsed: _CreatePostInput = Depends(_parse_create_post_payload),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> PostDetail:
    """Create a campus issue via JSON or multipart/form-data with optional photo."""
    processed = (
        process_image_bytes(
            parsed.photo.data,
            filename=parsed.photo.filename,
            max_upload_mb=app_settings.max_upload_mb,
        )
        if parsed.photo is not None
        else None
    )

    post = Post(
        author_id=current_user.id,
        is_anonymous=parsed.post.is_anonymous,
        title=parsed.post.title,
        description=parsed.post.description,
        category=parsed.post.category,
        location=parsed.post.location,
    )
    db.add(post)
    if processed is not None:
        db.flush()
        db.add(
            Attachment(
                post_id=post.id,
                filename=processed.filename,
                mime_type=processed.mime_type,
                size_bytes=processed.size_bytes,
                width=processed.width,
                height=processed.height,
                data=processed.data,
            )
        )

    db.commit()
    loaded = _load_post_for_detail(db, post.id)
    assert loaded is not None
    return build_post_detail(loaded, current_user=current_user, has_voted=False, comments=[])


@router.get("/{post_id}", response_model=PostDetail)
def get_post(
    post_id: int,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> PostDetail:
    """Retrieve full post detail, attachment metadata, duplicate parent, and comments."""
    post = _get_visible_post_or_404(db, post_id, current_user)
    return _build_detail_response(db, post, current_user)


@router.patch("/{post_id}", response_model=PostDetail)
def update_post(
    post_id: int,
    payload: PostUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PostDetail:
    """Edit post fields (allowed for post author while 'open', or any official)."""
    post = _get_visible_post_or_404(db, post_id, current_user)
    _enforce_edit_or_delete_permission(post, current_user, _PostAction.EDIT)

    editable_fields = ("title", "description", "category", "location", "is_anonymous")
    changed = False
    for field in editable_fields:
        if field in payload.model_fields_set:
            value = getattr(payload, field)
            if value is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"{field} cannot be null",
                )
            # Never allow non-owners (including officials) to unmask an anonymous post.
            if (
                field == "is_anonymous"
                and post.is_anonymous
                and value is False
                and post.author_id != current_user.id
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Anonymous posts cannot be unmasked by another user",
                )
            setattr(post, field, value)
            changed = True

    if changed:
        post.updated_at = func.now()
        db.commit()

    refreshed = _load_post_for_detail(db, post_id)
    assert refreshed is not None
    return _build_detail_response(db, refreshed, current_user)


@router.delete("/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_post(
    post_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """Hard-delete a post and cascade its attachment, votes, and comments."""
    post = db.get(Post, post_id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    _ensure_visible_or_404(post.is_archived, current_user)

    _enforce_edit_or_delete_permission(post, current_user, _PostAction.DELETE)
    db.delete(post)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{post_id}/vote", response_model=VoteResponse)
def toggle_vote(
    post_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VoteResponse:
    """Atomically toggle the authenticated user's upvote on a post."""
    _ensure_post_visible_for_write(db, post_id, current_user)

    deleted_id = db.execute(
        delete(Vote)
        .where(Vote.post_id == post_id, Vote.user_id == current_user.id)
        .returning(Vote.id)
    ).scalar_one_or_none()

    if deleted_id is not None:
        return _apply_vote_delta(db, post_id, increment=False)

    insert_stmt = (
        pg_insert(Vote)
        .values(post_id=post_id, user_id=current_user.id)
        .on_conflict_do_nothing(index_elements=["post_id", "user_id"])
        .returning(Vote.id)
    )
    try:
        inserted_id = db.execute(insert_stmt).scalar_one_or_none()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found") from exc

    if inserted_id is not None:
        return _apply_vote_delta(db, post_id, increment=True)

    # Another concurrent transaction inserted this user's vote while we awaited the unique lock.
    current_count = db.scalar(select(Post.vote_count).where(Post.id == post_id))
    db.commit()
    if current_count is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    return VoteResponse(voted=True, vote_count=current_count)


@router.post(
    "/{post_id}/comments",
    response_model=CommentOut,
    status_code=status.HTTP_201_CREATED,
)
def add_comment(
    post_id: int,
    payload: CommentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CommentOut:
    """Append a comment and atomically increment posts.comment_count."""
    _ensure_post_visible_for_write(db, post_id, current_user)

    comment = Comment(
        post_id=post_id,
        author=current_user,
        body=payload.body,
    )
    db.add(comment)

    try:
        updated_id = db.execute(
            update(Post)
            .where(Post.id == post_id)
            .values(comment_count=Post.comment_count + 1)
            .returning(Post.id)
        ).scalar_one_or_none()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found") from exc

    if updated_id is None:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")

    db.commit()
    db.refresh(comment)
    return build_comment_out(comment)
