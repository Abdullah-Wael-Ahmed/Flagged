"""Phase 2 tests: registration, login, bcrypt hashing, JWT auth, and role guards."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import socket

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import create_access_token, hash_password, require_official, verify_password
from app.config import Settings
from app.models import User, UserRole
from tests.conftest import create_test_user


def test_register_happy_path(client: TestClient, db_session: Session, test_settings: Settings) -> None:
    """POST /api/auth/register creates a student with bcrypt hash and valid JWT."""
    resp = client.post(
        "/api/auth/register",
        json={
            "full_name": "  Ada Lovelace  ",
            "email": "Ada.Lovelace@Campus.Test",
            "password": "StrongPassword!1",
        },
    )
    assert resp.status_code == 201
    assert resp.headers.get("X-Served-By") == socket.gethostname()

    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["full_name"] == "Ada Lovelace"
    assert body["user"]["email"] == "ada.lovelace@campus.test"
    assert body["user"]["role"] == "student"
    assert body["user"]["department"] is None

    db_user = db_session.scalar(select(User).where(User.email == "ada.lovelace@campus.test"))
    assert db_user is not None
    assert db_user.password_hash.startswith("$2")
    assert db_user.password_hash != "StrongPassword!1"
    assert verify_password("StrongPassword!1", db_user.password_hash)

    decoded = jwt.decode(
        body["access_token"],
        test_settings.jwt_secret,
        algorithms=["HS256"],
    )
    assert decoded["sub"] == str(db_user.id)
    assert decoded["role"] == "student"


def test_register_privilege_escalation_ignored(client: TestClient, db_session: Session) -> None:
    """Supplying role='official' or department during registration still creates a student."""
    resp = client.post(
        "/api/auth/register",
        json={
            "full_name": "Sneaky Student",
            "email": "sneaky@campus.test",
            "password": "Password123!",
            "role": "official",
            "department": "IT",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["user"]["role"] == "student"
    assert resp.json()["user"]["department"] is None

    db_user = db_session.scalar(select(User).where(User.email == "sneaky@campus.test"))
    assert db_user is not None
    assert db_user.role == UserRole.STUDENT
    assert db_user.department is None


def test_register_duplicate_email_returns_409(client: TestClient) -> None:
    """Duplicate email (case-insensitive) fails with 409 Conflict."""
    payload = {
        "full_name": "First Student",
        "email": "dup@campus.test",
        "password": "Password123!",
    }
    first = client.post("/api/auth/register", json=payload)
    assert first.status_code == 201

    second = client.post(
        "/api/auth/register",
        json={**payload, "email": "DUP@campus.test"},
    )
    assert second.status_code == 409


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"full_name": "   ", "email": "a@campus.test", "password": "Password123!"},
        {"full_name": "Valid Name", "email": "not-an-email", "password": "Password123!"},
        {"full_name": "Valid Name", "email": "a@campus.test", "password": "123"},
        {"full_name": "Valid Name", "email": "a@campus.test", "password": "x" * 73},
    ],
)
def test_register_validation_rejects_invalid_inputs(
    client: TestClient,
    bad_payload: dict[str, str],
) -> None:
    """Blank name, invalid email, short password, and >72-byte password return 422."""
    resp = client.post("/api/auth/register", json=bad_payload)
    assert resp.status_code == 422


def test_login_valid_and_invalid(client: TestClient, db_session: Session) -> None:
    """POST /api/auth/login authenticates valid users and rejects bad credentials with 401."""
    official = create_test_user(
        db_session,
        full_name="IT Lead",
        email="official_it@campus.test",
        password_hash=hash_password("OfficialPass!2026", rounds=4),
        role=UserRole.OFFICIAL,
        department="IT",
    )

    ok_resp = client.post(
        "/api/auth/login",
        json={"email": "OFFICIAL_IT@campus.test", "password": "OfficialPass!2026"},
    )
    assert ok_resp.status_code == 200
    data = ok_resp.json()
    assert data["user"]["id"] == official.id
    assert data["user"]["role"] == "official"
    assert data["user"]["department"] == "IT"

    for email, password in (
        ("official_it@campus.test", "wrong-password"),
        ("official_it@campus.test", "x" * 80),
        ("nobody@campus.test", "OfficialPass!2026"),
    ):
        bad_resp = client.post("/api/auth/login", json={"email": email, "password": password})
        assert bad_resp.status_code == 401


def test_auth_me_valid_missing_malformed_and_expired(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """GET /api/auth/me handles valid, missing, malformed, tampered, expired, and orphaned tokens."""
    student = create_test_user(
        db_session,
        full_name="Me Student",
        email="me@campus.test",
        password_hash=hash_password("Pass1234!", rounds=4),
    )
    valid_token = create_access_token(student, test_settings)

    ok = client.get("/api/auth/me", headers={"Authorization": f"Bearer {valid_token}"})
    assert ok.status_code == 200
    assert ok.json()["email"] == "me@campus.test"
    assert ok.json()["role"] == "student"

    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Basic abc"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer not.a.jwt"}).status_code == 401

    wrong_secret_token = jwt.encode(
        {
            "sub": str(student.id),
            "role": "student",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        },
        "wrong-secret-key-at-least-32-bytes-long-0123456789abcdef",
        algorithm="HS256",
    )
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {wrong_secret_token}"}).status_code
        == 401
    )

    expired_token = jwt.encode(
        {
            "sub": str(student.id),
            "role": "student",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
        },
        test_settings.jwt_secret,
        algorithm="HS256",
    )
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_token}"}).status_code
        == 401
    )

    db_session.delete(student)
    db_session.commit()
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {valid_token}"}).status_code == 401


def test_require_official_dependency(
    app: FastAPI,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """require_official enforces 401 for guests, 403 for students, and 200 for officials."""

    @app.get("/_test_official_only")
    def official_probe(user: User = Depends(require_official)) -> dict[str, str]:
        return {"email": user.email}

    student = create_test_user(db_session, email="stu@campus.test", role=UserRole.STUDENT)
    official = create_test_user(
        db_session,
        email="off@campus.test",
        role=UserRole.OFFICIAL,
        department="Facilities",
    )
    stu_token = create_access_token(student, test_settings)
    off_token = create_access_token(official, test_settings)

    with TestClient(app) as test_client:
        assert test_client.get("/_test_official_only").status_code == 401
        assert (
            test_client.get(
                "/_test_official_only",
                headers={"Authorization": f"Bearer {stu_token}"},
            ).status_code
            == 403
        )
        ok = test_client.get(
            "/_test_official_only",
            headers={"Authorization": f"Bearer {off_token}"},
        )
        assert ok.status_code == 200
        assert ok.json() == {"email": "off@campus.test"}
