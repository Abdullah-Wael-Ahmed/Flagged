"""Phase 1 tests: foundation, PostgreSQL schema, advisory locks, config, and health."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import socket
import threading

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import get_db
import app.main as main_module
from app.models import Attachment, Comment, Post, PostCategory, User, UserRole, Vote
from scripts.init_db import init_db
from tests.conftest import create_test_attachment, create_test_post, create_test_user

EXPECTED_TABLES = {"users", "posts", "attachments", "votes", "comments"}
EXPECTED_INDEXES = {
    "idx_posts_search_tsv",
    "idx_posts_feed_sort",
    "idx_posts_department",
    "idx_posts_created_at",
    "idx_comments_post_id",
    "idx_votes_post_id",
}


def _public_tables(executable: Connection | Session) -> set[str]:
    return {
        row[0]
        for row in executable.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            )
        )
    }


def _assert_integrity_error(db_session: Session, record: object) -> None:
    db_session.add(record)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_init_db_idempotent(test_engine: Engine) -> None:
    """Running init_db twice sequentially succeeds cleanly."""
    init_db(test_engine)
    init_db(test_engine)


def test_init_db_concurrent_advisory_lock(test_engine: Engine) -> None:
    """Four synchronized threads booting against an empty DB serialize cleanly."""
    barrier = threading.Barrier(4)

    def boot_worker() -> None:
        barrier.wait()
        init_db(test_engine)

    with test_engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS comments, votes, attachments, posts, users CASCADE"))

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(boot_worker) for _ in range(4)]
            for future in futures:
                future.result()

        with test_engine.connect() as conn:
            assert EXPECTED_TABLES.issubset(_public_tables(conn))
    finally:
        # Ensure schema is always restored even if the test fails mid-way.
        init_db(test_engine)


def test_schema_tables_and_indexes_exist(db_session: Session) -> None:
    """All 5 tables and 6 indexes (including GIN on search_tsv) exist in PostgreSQL."""
    assert EXPECTED_TABLES.issubset(_public_tables(db_session))

    indexes = {
        row[0]: row[1]
        for row in db_session.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = 'public'"
            )
        )
    }
    assert EXPECTED_INDEXES.issubset(indexes.keys())
    search_index_def = indexes["idx_posts_search_tsv"].lower()
    assert "using gin" in search_index_def
    assert "search_tsv" in search_index_def


def test_check_and_unique_constraints(db_session: Session) -> None:
    """PostgreSQL enforces role/category/status/priority CHECKs and UNIQUE constraints."""
    _assert_integrity_error(
        db_session,
        User(
            full_name="Bad Role",
            email="badrole@campus.test",
            password_hash="hash",
            role="superadmin",
        ),
    )

    user = create_test_user(db_session, email="dup@campus.test")
    _assert_integrity_error(
        db_session,
        User(
            full_name="Duplicate",
            email="dup@campus.test",
            password_hash="hash",
            role=UserRole.STUDENT,
        ),
    )

    for field, invalid_value in (
        ("category", "invalid_category"),
        ("status", "invalid_status"),
        ("priority", "critical"),
    ):
        post_kwargs = {
            "author_id": user.id,
            "title": "Test Title",
            "description": "Test Description",
            "category": PostCategory.LABS,
            "location": "Lab 1",
        }
        post_kwargs[field] = invalid_value
        _assert_integrity_error(db_session, Post(**post_kwargs))

    post = create_test_post(db_session, author_id=user.id)

    db_session.add(Vote(post_id=post.id, user_id=user.id))
    db_session.commit()
    _assert_integrity_error(db_session, Vote(post_id=post.id, user_id=user.id))

    create_test_attachment(db_session, post_id=post.id, filename="photo1.webp")
    _assert_integrity_error(
        db_session,
        Attachment(
            post_id=post.id,
            filename="photo2.webp",
            mime_type="image/webp",
            size_bytes=4,
            width=100,
            height=100,
            data=b"RIFF",
        ),
    )


def test_foreign_key_cascades_and_set_null(db_session: Session) -> None:
    """Deleting a post cascades attachments/votes/comments and NULLs duplicate_of_id."""
    user = create_test_user(db_session)
    parent = create_test_post(db_session, author_id=user.id, title="Parent Issue")
    child = create_test_post(
        db_session,
        author_id=user.id,
        title="Child Duplicate",
        duplicate_of_id=parent.id,
    )

    create_test_attachment(db_session, post_id=parent.id, filename="pic.webp")
    db_session.add(Vote(post_id=parent.id, user_id=user.id))
    db_session.add(Comment(post_id=parent.id, author_id=user.id, body="Confirmed!"))
    db_session.commit()

    # Delete via SQL to verify DB-level ON DELETE CASCADE / SET NULL directly.
    db_session.execute(text("DELETE FROM posts WHERE id = :pid"), {"pid": parent.id})
    db_session.commit()
    db_session.expire_all()

    assert db_session.execute(text("SELECT COUNT(*) FROM attachments")).scalar_one() == 0
    assert db_session.execute(text("SELECT COUNT(*) FROM votes")).scalar_one() == 0
    assert db_session.execute(text("SELECT COUNT(*) FROM comments")).scalar_one() == 0

    refreshed_child = db_session.get(Post, child.id)
    assert refreshed_child is not None
    assert refreshed_child.duplicate_of_id is None


def test_generated_search_tsv_column(db_session: Session) -> None:
    """PostgreSQL automatically populates search_tsv across title, description, and location."""
    user = create_test_user(db_session)
    post = create_test_post(
        db_session,
        author_id=user.id,
        title="Projector flickering",
        description="HDMI adapter sparks intermittently during lectures.",
        location="Science Auditorium 204",
    )

    for query_term in ("projector", "sparks", "auditorium"):
        matched_id = db_session.execute(
            text(
                "SELECT id FROM posts "
                "WHERE search_tsv @@ plainto_tsquery('english', :term)"
            ),
            {"term": query_term},
        ).scalar_one_or_none()
        assert matched_id == post.id


def test_health_ok_and_served_by_header(client: TestClient) -> None:
    """GET /health checks PostgreSQL and returns 200 with X-Served-By header."""
    resp = client.get("/health")
    expected_host = socket.gethostname()

    assert resp.status_code == 200
    assert resp.headers.get("X-Served-By") == expected_host
    assert resp.json() == {
        "status": "ok",
        "db": "connected",
        "host": expected_host,
    }


def test_health_db_failure_returns_503(app, client: TestClient) -> None:
    """GET /health returns 503 and X-Served-By when PostgreSQL query fails."""

    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    def broken_get_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = broken_get_db
    try:
        resp = client.get("/health")
    finally:
        app.dependency_overrides.clear()

    expected_host = socket.gethostname()
    assert resp.status_code == 503
    assert resp.headers.get("X-Served-By") == expected_host
    assert resp.json() == {
        "status": "error",
        "db": "disconnected",
        "host": expected_host,
    }


def test_unhandled_500_includes_served_by_header(app) -> None:
    """Unhandled server exceptions still return HTTP 500 with X-Served-By header."""

    @app.get("/_test_boom")
    def boom() -> None:
        raise RuntimeError("simulated crash")

    with TestClient(app, raise_server_exceptions=False) as test_client:
        resp = test_client.get("/_test_boom")

    assert resp.status_code == 500
    assert resp.text == "Internal Server Error"
    assert resp.headers.get("X-Served-By") == socket.gethostname()


def test_config_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings.from_env reads all pool, crypto, upload, and feature flags from env vars."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/custom")
    monkeypatch.setenv("JWT_SECRET", "super-secret-value")
    monkeypatch.setenv("JWT_EXPIRE_MINUTES", "45")
    monkeypatch.setenv("DB_POOL_SIZE", "25")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "50")
    monkeypatch.setenv("BCRYPT_ROUNDS", "12")
    monkeypatch.setenv("MAX_UPLOAD_MB", "8")
    monkeypatch.setenv("APP_PORT", "9090")
    monkeypatch.setenv("AUTO_INIT_DB", "true")
    monkeypatch.setenv("SHOW_DEMO_CREDENTIALS", "false")

    cfg = Settings.from_env()
    assert cfg.database_url == "postgresql+psycopg://u:p@db:5432/custom"
    assert cfg.jwt_secret == "super-secret-value"
    assert cfg.jwt_expire_minutes == 45
    assert cfg.db_pool_size == 25
    assert cfg.db_max_overflow == 50
    assert cfg.bcrypt_rounds == 12
    assert cfg.max_upload_mb == 8
    assert cfg.app_port == 9090
    assert cfg.auto_init_db is True
    assert cfg.show_demo_credentials is False


@pytest.mark.parametrize(
    ("env_key", "bad_value"),
    [
        ("DATABASE_URL", None),
        ("DATABASE_URL", "   "),
        ("JWT_SECRET", None),
        ("JWT_SECRET", ""),
        ("DB_POOL_SIZE", "   "),
        ("APP_PORT", "0"),
        ("APP_PORT", "70000"),
        ("BCRYPT_ROUNDS", "3"),
        ("BCRYPT_ROUNDS", "32"),
        ("AUTO_INIT_DB", "maybe"),
    ],
)
def test_config_validation_rejects_invalid_values(
    monkeypatch: pytest.MonkeyPatch,
    env_key: str,
    bad_value: str | None,
) -> None:
    """Settings.from_env rejects missing secrets, blank values, and out-of-range ints."""
    if bad_value is None:
        monkeypatch.delenv(env_key, raising=False)
    else:
        monkeypatch.setenv(env_key, bad_value)
    with pytest.raises(ValueError):
        Settings.from_env()


def test_lifespan_auto_init_db(
    test_settings: Settings,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When AUTO_INIT_DB=true, FastAPI lifespan invokes init_db on startup."""
    called: list[Engine] = []
    monkeypatch.setattr(main_module, "init_db", lambda eng: called.append(eng))

    auto_settings = replace(test_settings, auto_init_db=True)
    test_app = main_module.create_app(app_settings=auto_settings, db_engine=test_engine)
    with TestClient(test_app) as test_client:
        resp = test_client.get("/health")
        assert resp.status_code == 200

    assert called == [test_engine]
