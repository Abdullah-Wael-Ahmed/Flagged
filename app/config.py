"""Environment-driven application settings."""

from __future__ import annotations

from dataclasses import dataclass
import os

from dotenv import load_dotenv

load_dotenv(override=False)


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Invalid boolean environment value: {value!r}")


def _parse_int(
    name: str,
    default: int,
    *,
    minimum: int = 1,
    maximum: int | None = None,
) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    if not raw.strip():
        raise ValueError(f"{name} must be an integer, got blank value")
    parsed = int(raw)
    if parsed < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {parsed}")
    if maximum is not None and parsed > maximum:
        raise ValueError(f"{name} must be <= {maximum}, got {parsed}")
    return parsed


def _parse_required_str(name: str) -> str:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        raise ValueError(f"{name} environment variable is required and must not be blank")
    return raw.strip()


@dataclass(frozen=True)
class Settings:
    """Runtime configuration loaded strictly from environment variables."""

    database_url: str
    jwt_secret: str
    jwt_expire_minutes: int
    db_pool_size: int
    db_max_overflow: int
    bcrypt_rounds: int
    max_upload_mb: int
    app_port: int
    auto_init_db: bool
    show_demo_credentials: bool

    @classmethod
    def from_env(cls) -> Settings:
        """Build a Settings instance from the current process environment."""
        return cls(
            database_url=_parse_required_str("DATABASE_URL"),
            jwt_secret=_parse_required_str("JWT_SECRET"),
            jwt_expire_minutes=_parse_int("JWT_EXPIRE_MINUTES", 120, minimum=1),
            db_pool_size=_parse_int("DB_POOL_SIZE", 10, minimum=1),
            db_max_overflow=_parse_int("DB_MAX_OVERFLOW", 20, minimum=0),
            bcrypt_rounds=_parse_int("BCRYPT_ROUNDS", 10, minimum=4, maximum=31),
            max_upload_mb=_parse_int("MAX_UPLOAD_MB", 5, minimum=1),
            app_port=_parse_int("APP_PORT", 8000, minimum=1, maximum=65535),
            auto_init_db=_parse_bool(os.getenv("AUTO_INIT_DB"), default=False),
            show_demo_credentials=_parse_bool(os.getenv("SHOW_DEMO_CREDENTIALS"), default=True),
        )


settings = Settings.from_env()
