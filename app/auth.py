"""Stateless authentication, bcrypt password hashing, and JWT dependencies."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from sqlalchemy.orm import Session

from app.config import Settings, settings as default_settings
from app.database import get_db
from app.models import User, UserRole

JWT_ALGORITHM = "HS256"
MAX_BCRYPT_BYTES = 72

bearer_scheme = HTTPBearer(auto_error=False)


def get_settings(request: Request) -> Settings:
    """Return runtime Settings from app state (or fallback to global settings)."""
    return getattr(request.app.state, "settings", default_settings)


def is_official(user: User | None) -> bool:
    """Return True when the user holds the university official role."""
    return user is not None and user.role == UserRole.OFFICIAL


def hash_password(password: str, rounds: int | None = None) -> str:
    """Hash a plaintext password using bcrypt."""
    encoded = password.encode("utf-8")
    if len(encoded) > MAX_BCRYPT_BYTES:
        raise ValueError(f"Password must not exceed {MAX_BCRYPT_BYTES} bytes")
    resolved_rounds = rounds if rounds is not None else default_settings.bcrypt_rounds
    return bcrypt.hashpw(encoded, bcrypt.gensalt(rounds=resolved_rounds)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    encoded = password.encode("utf-8")
    if len(encoded) > MAX_BCRYPT_BYTES:
        return False
    try:
        return bcrypt.checkpw(encoded, password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user: User, app_settings: Settings | None = None) -> str:
    """Mint a signed HS256 JWT access token for the given user."""
    cfg = app_settings or default_settings
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "role": str(user.role),
        "email": user.email,
        "iat": now,
        "exp": now + timedelta(minutes=cfg.jwt_expire_minutes),
    }
    return jwt.encode(payload, cfg.jwt_secret, algorithm=JWT_ALGORITHM)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def decode_access_token(token: str, app_settings: Settings | None = None) -> dict[str, Any]:
    """Decode and validate an HS256 JWT access token."""
    cfg = app_settings or default_settings
    try:
        payload = jwt.decode(
            token,
            cfg.jwt_secret,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
    except jwt.PyJWTError as exc:
        raise _unauthorized("Invalid or expired authentication token") from exc

    if not isinstance(payload, dict) or "sub" not in payload:
        raise _unauthorized("Invalid authentication token payload")
    return payload


def verify_bearer_token_stateless(
    credentials: HTTPAuthorizationCredentials | None,
    app_settings: Settings,
) -> dict[str, Any]:
    """Validate Bearer header presence and JWT signature/expiry without touching the DB."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized("Authentication required")
    return decode_access_token(credentials.credentials, app_settings)


def _resolve_user_from_credentials(
    credentials: HTTPAuthorizationCredentials | None,
    db: Session,
    app_settings: Settings,
) -> User:
    payload = verify_bearer_token_stateless(credentials, app_settings)
    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise _unauthorized("Invalid authentication token subject") from exc

    user = db.get(User, user_id)
    if user is None:
        raise _unauthorized("User account not found")
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> User:
    """Require a valid Bearer JWT and return the authenticated User."""
    return _resolve_user_from_credentials(credentials, db, app_settings)


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> User | None:
    """Return the authenticated User when a valid Bearer JWT is supplied, else None."""
    if credentials is None or not credentials.credentials:
        return None
    try:
        return _resolve_user_from_credentials(credentials, db, app_settings)
    except HTTPException:
        return None


def require_official(current_user: User = Depends(get_current_user)) -> User:
    """Require the authenticated user to hold the university official role."""
    if not is_official(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="University official privileges required",
        )
    return current_user
