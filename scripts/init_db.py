"""Idempotent database schema initializer with PostgreSQL advisory locking."""

from __future__ import annotations

from pathlib import Path
import sys

from sqlalchemy import Engine, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
SCHEMA_INIT_LOCK_ID = 322001


def init_db(engine: Engine) -> None:
    """Apply schema.sql idempotently under a transaction-scoped advisory lock."""
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with engine.begin() as conn:
        # Transaction-scoped lock serializes concurrent Pod boots without leak risk.
        conn.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": SCHEMA_INIT_LOCK_ID})
        conn.exec_driver_sql(schema_sql)


def main() -> None:
    """CLI entrypoint to initialize the configured PostgreSQL database."""
    from app.config import Settings
    from app.database import create_db_engine

    settings = Settings.from_env()
    engine = create_db_engine(settings)
    try:
        init_db(engine)
        print("Database schema initialized successfully.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
