"""Shared pytest fixtures and PostgreSQL test-database isolation."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import replace
import os

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Engine, make_url, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.database import create_db_engine, create_session_factory
from app.main import create_app
from app.models import Attachment, Post, PostCategory, PostPriority, PostStatus, User, UserRole
from scripts.init_db import init_db

load_dotenv(override=False)

DEFAULT_TEST_DB_URL = (
    "postgresql+psycopg://flagged_user:flagged_dev_pass@127.0.0.1:5432/flagged_test"
)
REQUIRED_TEST_DB_NAME = "flagged_test"


def get_test_database_url() -> str:
    """Resolve and validate that automated tests strictly target flagged_test."""
    url_str = os.getenv("TEST_DATABASE_URL", DEFAULT_TEST_DB_URL)
    parsed = make_url(url_str)
    if parsed.database != REQUIRED_TEST_DB_NAME:
        raise RuntimeError(
            f"Refusing to run tests against database {parsed.database!r}. "
            f"TEST_DATABASE_URL must target {REQUIRED_TEST_DB_NAME!r}."
        )
    return url_str


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    """Settings configured against the isolated test PostgreSQL database."""
    base = Settings.from_env()
    return replace(
        base,
        database_url=get_test_database_url(),
        bcrypt_rounds=4,
        auto_init_db=False,
    )


@pytest.fixture(scope="session")
def test_engine(test_settings: Settings) -> Generator[Engine, None, None]:
    """Session-wide SQLAlchemy engine with initialized schema."""
    db_engine = create_db_engine(test_settings)
    init_db(db_engine)
    try:
        yield db_engine
    finally:
        db_engine.dispose()


@pytest.fixture(scope="session")
def session_factory(test_engine: Engine) -> sessionmaker[Session]:
    """Session factory bound to the isolated test engine."""
    return create_session_factory(test_engine)


@pytest.fixture(autouse=True)
def clean_db(test_engine: Engine) -> Generator[None, None, None]:
    """Truncate all application tables before each test for isolation."""
    with test_engine.begin() as conn:
        conn.execute(
            text("TRUNCATE TABLE comments, votes, attachments, posts, users RESTART IDENTITY CASCADE")
        )
    yield


@pytest.fixture()
def db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Provide a clean SQLAlchemy session per test."""
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def app(test_settings: Settings, test_engine: Engine) -> FastAPI:
    """FastAPI application wired to the test settings and engine."""
    return create_app(app_settings=test_settings, db_engine=test_engine)


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    """FastAPI TestClient with lifespan hooks executed."""
    with TestClient(app) as test_client:
        yield test_client


def create_test_user(
    db: Session,
    *,
    full_name: str = "Test Student",
    email: str = "student1@campus.test",
    password_hash: str = "$2b$04$dummyhashvalueforunitesting00000000000000000000000000",
    role: UserRole = UserRole.STUDENT,
    department: str | None = None,
) -> User:
    """Insert and return a User row for test setup."""
    user = User(
        full_name=full_name,
        email=email,
        password_hash=password_hash,
        role=role,
        department=department,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def create_test_post(
    db: Session,
    *,
    author_id: int,
    title: str = "Broken Wi-Fi Router",
    description: str = "No internet connectivity near the central study desks.",
    category: PostCategory = PostCategory.WIFI_IT,
    location: str = "Building B - Lab 3",
    is_anonymous: bool = False,
    status: PostStatus = PostStatus.OPEN,
    priority: PostPriority = PostPriority.MEDIUM,
    assigned_department: str | None = None,
    duplicate_of_id: int | None = None,
    is_archived: bool = False,
) -> Post:
    """Insert and return a Post row for test setup."""
    post = Post(
        author_id=author_id,
        title=title,
        description=description,
        category=category,
        location=location,
        is_anonymous=is_anonymous,
        status=status,
        priority=priority,
        assigned_department=assigned_department,
        duplicate_of_id=duplicate_of_id,
        is_archived=is_archived,
    )
    db.add(post)
    db.commit()
    db.refresh(post)
    return post


def create_test_attachment(
    db: Session,
    *,
    post_id: int,
    filename: str = "photo.webp",
    mime_type: str = "image/webp",
    width: int = 100,
    height: int = 100,
    data: bytes = b"RIFFWEBP",
) -> Attachment:
    """Insert and return an Attachment row for test setup."""
    attachment = Attachment(
        post_id=post_id,
        filename=filename,
        mime_type=mime_type,
        size_bytes=len(data),
        width=width,
        height=height,
        data=data,
    )
    db.add(attachment)
    db.commit()
    db.refresh(attachment)
    return attachment
