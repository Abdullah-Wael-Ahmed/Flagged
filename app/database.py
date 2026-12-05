"""SQLAlchemy 2.0 engine, session factory, and FastAPI DB dependency."""

from __future__ import annotations

from collections.abc import Generator

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import Settings, settings


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def create_db_engine(app_settings: Settings) -> Engine:
    """Create a pooled SQLAlchemy engine configured from runtime settings."""
    return create_engine(
        app_settings.database_url,
        pool_size=app_settings.db_pool_size,
        max_overflow=app_settings.db_max_overflow,
        pool_pre_ping=True,
        connect_args={"options": "-c timezone=UTC"},
        future=True,
    )


def create_session_factory(db_engine: Engine) -> sessionmaker[Session]:
    """Create a non-autocommitting SQLAlchemy session factory."""
    return sessionmaker(
        bind=db_engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )


engine = create_db_engine(settings)
SessionLocal = create_session_factory(engine)


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield a database session from app state (or default SessionLocal)."""
    session_factory = getattr(request.app.state, "session_factory", SessionLocal)
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
