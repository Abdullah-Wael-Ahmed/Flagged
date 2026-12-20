"""Pydantic v2 request and response schemas for Flagged API endpoints."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any

from email_validator import EmailNotValidError, validate_email
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    WithJsonSchema,
    field_validator,
    model_serializer,
    model_validator,
)

from app.auth import MAX_BCRYPT_BYTES, is_official
from app.models import (
    AssignedDepartment,
    Attachment,
    Comment,
    Post,
    PostCategory,
    PostPriority,
    PostStatus,
    User,
    UserRole,
)

ANONYMOUS_AUTHOR_NAME = "Anonymous Student"


class PostSort(StrEnum):
    """Supported sorting modes for GET /api/posts."""

    TOP = "top"
    NEWEST = "newest"
    DISCUSSED = "discussed"


def _bounded_text(field_label: str, max_length: int) -> Callable[[str], str]:
    def _validate(value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"{field_label} must not be blank")
        if len(cleaned) > max_length:
            raise ValueError(f"{field_label} must be at most {max_length} characters")
        return cleaned

    return _validate


def _validate_email_address(value: str) -> str:
    try:
        info = validate_email(
            value.strip(),
            check_deliverability=False,
            test_environment=True,
        )
    except EmailNotValidError as exc:
        raise ValueError(str(exc)) from exc
    normalized = info.normalized.lower()
    if len(normalized) > 120:
        raise ValueError("Email must be at most 120 characters")
    return normalized


FullName = Annotated[
    str,
    AfterValidator(_bounded_text("Full name", 100)),
    WithJsonSchema({"type": "string", "maxLength": 100}),
]
PostTitle = Annotated[
    str,
    AfterValidator(_bounded_text("Title", 160)),
    WithJsonSchema({"type": "string", "maxLength": 160}),
]
PostDescription = Annotated[
    str,
    AfterValidator(_bounded_text("Description", 10000)),
    WithJsonSchema({"type": "string", "maxLength": 10000}),
]
PostLocation = Annotated[
    str,
    AfterValidator(_bounded_text("Location", 100)),
    WithJsonSchema({"type": "string", "maxLength": 100}),
]
CommentBody = Annotated[
    str,
    AfterValidator(_bounded_text("Comment body", 4000)),
    WithJsonSchema({"type": "string", "maxLength": 4000}),
]
NormalizedEmail = Annotated[
    str,
    AfterValidator(_validate_email_address),
    WithJsonSchema({"type": "string", "format": "email"}),
]


class RegisterRequest(BaseModel):
    """Payload to create a new synthetic student account."""

    full_name: FullName
    email: NormalizedEmail
    password: str

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if len(value) < 6:
            raise ValueError("Password must be at least 6 characters")
        if len(value.encode("utf-8")) > MAX_BCRYPT_BYTES:
            raise ValueError(f"Password must not exceed {MAX_BCRYPT_BYTES} bytes")
        return value


class LoginRequest(BaseModel):
    """Payload to authenticate an existing student or official account."""

    email: NormalizedEmail
    password: str = Field(min_length=1)


class UserPublic(BaseModel):
    """Public profile returned inside auth responses and /api/auth/me."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str
    role: UserRole
    department: str | None = None
    created_at: datetime


class AuthResponse(BaseModel):
    """JWT access token response returned on register and login."""

    access_token: str
    token_type: str = "bearer"
    user: UserPublic


class AttachmentMeta(BaseModel):
    """Metadata describing a stored image attachment (without raw bytes)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    mime_type: str
    size_bytes: int
    width: int
    height: int
    url: str


class DuplicateSummary(BaseModel):
    """Minimal summary of the parent issue referenced by duplicate_of_id."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    status: PostStatus


class CommentCreate(BaseModel):
    """Payload to append a comment to a post."""

    body: CommentBody


class CommentOut(BaseModel):
    """Serialized comment including commenter role for UI Official badges."""

    id: int
    post_id: int
    author_id: int
    author_name: str
    author_role: UserRole
    body: str
    created_at: datetime


class VoteResponse(BaseModel):
    """Result of toggling the current user's vote on a post."""

    voted: bool
    vote_count: int


class PostCreate(BaseModel):
    """Payload for creating a campus issue post."""

    title: PostTitle
    description: PostDescription
    category: PostCategory
    location: PostLocation
    is_anonymous: bool = False


class PostUpdate(BaseModel):
    """Partial update payload for editing a post."""

    title: PostTitle | None = None
    description: PostDescription | None = None
    category: PostCategory | None = None
    location: PostLocation | None = None
    is_anonymous: bool | None = None


class PostSummary(BaseModel):
    """Feed-level post representation with strict anonymity masking."""

    id: int
    title: str
    description: str
    category: PostCategory
    location: str
    status: PostStatus
    priority: PostPriority
    assigned_department: str | None = None
    duplicate_of_id: int | None = None
    official_note: str | None = None
    is_anonymous: bool
    is_archived: bool
    author_id: int | None = None
    author_name: str
    is_owner: bool
    has_voted: bool
    vote_count: int
    comment_count: int
    attachment_url: str | None = None
    created_at: datetime
    updated_at: datetime

    @model_serializer(mode="wrap")
    def _mask_anonymous_author(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data = handler(self)
        if self.is_anonymous:
            data["author_name"] = ANONYMOUS_AUTHOR_NAME
            # Omit author_id from serialized output for all callers when anonymous.
            data.pop("author_id", None)
        return data


class PostDetail(PostSummary):
    """Full post detail including attachment metadata, duplicate parent, and comments."""

    attachment: AttachmentMeta | None = None
    duplicate_of: DuplicateSummary | None = None
    comments: list[CommentOut] = Field(default_factory=list)


class PaginatedPostsResponse(BaseModel):
    """Paginated response wrapper for GET /api/posts."""

    items: list[PostSummary]
    total: int
    next_offset: int | None
    has_more: bool


class TriageRequest(BaseModel):
    """Partial triage update payload for PATCH /api/official/posts/{id}/triage."""

    status: PostStatus | None = None
    priority: PostPriority | None = None
    assigned_department: AssignedDepartment | None = None
    duplicate_of_id: int | None = Field(default=None, ge=1)
    official_note: str | None = None
    is_archived: bool | None = None

    @field_validator("official_note")
    @classmethod
    def validate_official_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) > 10000:
            raise ValueError("Official note must be at most 10000 characters")
        return cleaned or None

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> TriageRequest:
        for field in ("status", "priority", "is_archived"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class TrendPoint(BaseModel):
    """Single day bucket in the 7-day issue creation trend."""

    date: date
    count: int


class TopIssueItem(BaseModel):
    """Summary row for top unresolved highest-voted issues in official KPIs."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    category: PostCategory
    location: str
    status: PostStatus
    priority: PostPriority
    assigned_department: str | None = None
    vote_count: int
    comment_count: int
    created_at: datetime


class OfficialSummaryResponse(BaseModel):
    """Live SQL KPI aggregation response for GET /api/official/summary."""

    total_posts: int
    by_status: dict[str, int]
    by_category: dict[str, int]
    by_department: dict[str, int]
    by_priority: dict[str, int]
    fixed_this_week: int
    urgent_unassigned: int
    top_unresolved: list[TopIssueItem]
    trend_7d: list[TrendPoint]


class PublicConfigResponse(BaseModel):
    """Public UI feature flags and upload limits returned by GET /api/config."""

    show_demo_credentials: bool
    max_upload_mb: int


class DepartmentSuggestionRequest(BaseModel):
    """Issue text payload for POST /api/official/suggest-department."""

    model_config = ConfigDict(str_strip_whitespace=True)

    category: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    location: str = Field(min_length=1)


class DepartmentSuggestionResponse(BaseModel):
    """Non-mutating department prediction and confidence score."""

    department: str
    confidence: float


def _common_post_fields(
    post: Post,
    *,
    current_user: User | None,
    has_voted: bool,
) -> dict[str, Any]:
    attachment_url = f"/api/attachments/{post.attachment_id}" if post.attachment_id is not None else None
    is_owner = current_user is not None and post.author_id == current_user.id

    return {
        "id": post.id,
        "title": post.title,
        "description": post.description,
        "category": PostCategory(post.category),
        "location": post.location,
        "status": PostStatus(post.status),
        "priority": PostPriority(post.priority),
        "assigned_department": post.assigned_department,
        "duplicate_of_id": post.duplicate_of_id,
        "official_note": post.official_note,
        "is_anonymous": post.is_anonymous,
        "is_archived": post.is_archived,
        "author_id": None if post.is_anonymous else post.author_id,
        "author_name": ANONYMOUS_AUTHOR_NAME if post.is_anonymous else post.author.full_name,
        "is_owner": is_owner,
        "has_voted": has_voted,
        "vote_count": post.vote_count,
        "comment_count": post.comment_count,
        "attachment_url": attachment_url,
        "created_at": post.created_at,
        "updated_at": post.updated_at,
    }


def build_attachment_meta(attachment: Attachment) -> AttachmentMeta:
    """Convert an Attachment ORM row to AttachmentMeta."""
    return AttachmentMeta(
        id=attachment.id,
        filename=attachment.filename,
        mime_type=attachment.mime_type,
        size_bytes=attachment.size_bytes,
        width=attachment.width,
        height=attachment.height,
        url=f"/api/attachments/{attachment.id}",
    )


def build_comment_out(comment: Comment) -> CommentOut:
    """Convert a Comment ORM row (with author loaded) to CommentOut."""
    return CommentOut(
        id=comment.id,
        post_id=comment.post_id,
        author_id=comment.author_id,
        author_name=comment.author.full_name,
        author_role=UserRole(comment.author.role),
        body=comment.body,
        created_at=comment.created_at,
    )


def build_post_summary(
    post: Post,
    *,
    current_user: User | None,
    has_voted: bool,
) -> PostSummary:
    """Build a feed summary schema enforcing anonymity masking."""
    return PostSummary(**_common_post_fields(post, current_user=current_user, has_voted=has_voted))


def build_post_detail(
    post: Post,
    *,
    current_user: User | None,
    has_voted: bool,
    comments: list[Comment] | None = None,
) -> PostDetail:
    """Build a full post detail schema enforcing anonymity masking."""
    base = _common_post_fields(post, current_user=current_user, has_voted=has_voted)
    attachment_meta = build_attachment_meta(post.attachment) if post.attachment is not None else None
    parent = post.duplicate_of
    show_parent = parent is not None and (not parent.is_archived or is_official(current_user))
    duplicate_summary = (
        DuplicateSummary(
            id=parent.id,
            title=parent.title,
            status=PostStatus(parent.status),
        )
        if show_parent and parent is not None
        else None
    )
    comment_items = [build_comment_out(comment) for comment in (comments or ())]
    return PostDetail(
        **base,
        attachment=attachment_meta,
        duplicate_of=duplicate_summary,
        comments=comment_items,
    )
