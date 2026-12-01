"""SQLAlchemy ORM models mirroring scripts/schema.sql."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class UserRole(StrEnum):
    """Allowed values for users.role."""

    STUDENT = "student"
    OFFICIAL = "official"


class PostCategory(StrEnum):
    """Allowed values for posts.category."""

    LABS = "labs"
    WIFI_IT = "wifi_it"
    FACILITIES = "facilities"
    ACADEMICS = "academics"
    CAMPUS_SERVICES = "campus_services"


class PostStatus(StrEnum):
    """Allowed values for posts.status."""

    OPEN = "open"
    UNDER_REVIEW = "under_review"
    IN_PROGRESS = "in_progress"
    FIXED = "fixed"
    CLOSED = "closed"


class PostPriority(StrEnum):
    """Allowed values for posts.priority."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class AssignedDepartment(StrEnum):
    """Allowed values for posts.assigned_department."""

    IT = "IT"
    FACILITIES = "Facilities"
    STUDENT_AFFAIRS = "Student Affairs"
    ACADEMIC_AFFAIRS = "Academic Affairs"
    CAMPUS_SERVICES = "Campus Services"


def _sql_in_check(column: str, enum_cls: type[StrEnum]) -> str:
    quoted = ", ".join(f"'{member.value}'" for member in enum_cls)
    return f"{column} IN ({quoted})"


class User(Base):
    """Synthetic student or university official account."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(_sql_in_check("role", UserRole), name="users_role_check"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        String(16),
        nullable=False,
        default=UserRole.STUDENT,
        server_default=text(f"'{UserRole.STUDENT.value}'"),
    )
    department: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )

    posts: Mapped[list[Post]] = relationship(
        back_populates="author",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    votes: Mapped[list[Vote]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    comments: Mapped[list[Comment]] = relationship(
        back_populates="author",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Post(Base):
    """Campus issue or feedback post."""

    __tablename__ = "posts"
    __table_args__ = (
        CheckConstraint(_sql_in_check("category", PostCategory), name="posts_category_check"),
        CheckConstraint(_sql_in_check("status", PostStatus), name="posts_status_check"),
        CheckConstraint(_sql_in_check("priority", PostPriority), name="posts_priority_check"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    author_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    is_anonymous: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("FALSE"),
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[PostCategory] = mapped_column(String(32), nullable=False)
    location: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[PostStatus] = mapped_column(
        String(24),
        nullable=False,
        default=PostStatus.OPEN,
        server_default=text(f"'{PostStatus.OPEN.value}'"),
    )
    priority: Mapped[PostPriority] = mapped_column(
        String(16),
        nullable=False,
        default=PostPriority.MEDIUM,
        server_default=text(f"'{PostPriority.MEDIUM.value}'"),
    )
    assigned_department: Mapped[str | None] = mapped_column(String(50), nullable=True)
    duplicate_of_id: Mapped[int | None] = mapped_column(
        ForeignKey("posts.id", ondelete="SET NULL"),
        nullable=True,
    )
    official_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_archived: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("FALSE"),
    )
    vote_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    comment_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
    search_tsv: Mapped[object] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english', coalesce(title, '') || ' ' || coalesce(description, '') || ' ' || coalesce(location, ''))",
            persisted=True,
        ),
    )

    author: Mapped[User] = relationship(back_populates="posts")
    duplicate_of: Mapped[Post | None] = relationship(
        remote_side=[id],
        foreign_keys=[duplicate_of_id],
    )
    attachment: Mapped[Attachment | None] = relationship(
        back_populates="post",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    votes: Mapped[list[Vote]] = relationship(
        back_populates="post",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    comments: Mapped[list[Comment]] = relationship(
        back_populates="post",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Attachment(Base):
    """Compressed photo attachment stored in PostgreSQL BYTEA."""

    __tablename__ = "attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    post_id: Mapped[int] = mapped_column(
        ForeignKey("posts.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    filename: Mapped[str] = mapped_column(String(160), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(50), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )

    post: Mapped[Post] = relationship(back_populates="attachment")


class Vote(Base):
    """Atomic 1-upvote-per-user record for a post."""

    __tablename__ = "votes"
    __table_args__ = (
        UniqueConstraint("post_id", "user_id", name="votes_post_id_user_id_key"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    post_id: Mapped[int] = mapped_column(
        ForeignKey("posts.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )

    post: Mapped[Post] = relationship(back_populates="votes")
    user: Mapped[User] = relationship(back_populates="votes")


class Comment(Base):
    """Student or university official comment on a post."""

    __tablename__ = "comments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    post_id: Mapped[int] = mapped_column(
        ForeignKey("posts.id", ondelete="CASCADE"),
        nullable=False,
    )
    author_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )

    post: Mapped[Post] = relationship(back_populates="comments")
    author: Mapped[User] = relationship(back_populates="comments")
