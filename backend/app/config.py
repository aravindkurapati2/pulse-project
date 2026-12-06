"""Application configuration loaded from environment variables."""

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent

# Load local .env file if present; environment variables still take precedence.
load_dotenv(BACKEND_DIR / ".env")


def _parse_bool(value, default=False):
    """Parse common boolean string values from environment variables."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_port(value, default=5000):
    """Parse TCP port from environment variable with validation."""
    if value is None or not value.strip():
        return default
    try:
        port = int(value)
    except ValueError as exc:
        raise ValueError(f"Invalid PORT value: {value!r}. Expected an integer.") from exc
    if not (1 <= port <= 65535):
        raise ValueError(f"Invalid PORT value: {port}. Must be between 1 and 65535.")
    return port


def _resolve_database_path(raw_path):
    """Resolve SQLite database path relative to the backend directory."""
    path = Path(raw_path)
    if not path.is_absolute():
        path = BACKEND_DIR / path
    return str(path.resolve())


class Config:
    """Base configuration for the Pulse Flask backend."""

    APP_ENV = os.getenv("FLASK_ENV", "development").strip().lower()
    IS_PRODUCTION = APP_ENV == "production"
    DEBUG = _parse_bool(os.getenv("FLASK_DEBUG"), default=False)
    EXPOSE_DEV_OTP = not IS_PRODUCTION

    HOST = os.getenv("HOST", "127.0.0.1")
    PORT = _parse_port(os.getenv("PORT"), default=5000)

    # Generate an ephemeral fallback key in memory if SECRET_KEY is unset so no
    # hardcoded secret is ever stored in source code.
    SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)

    DATABASE_PATH = _resolve_database_path(
        os.getenv("DATABASE_PATH", "instance/pulse.db")
    )

    OTP_EXPIRY_MINUTES = 5
    OTP_MAX_ATTEMPTS = 5
    AUTH_TOKEN_TTL_HOURS = 168
    SEED_CALLER_PHONE = "+910000000001"
    SEED_LISTENER_ID = "listener_asha"
    SEED_LISTENER_NAME = "Asha"
    CALL_RATE_PAISE_PER_MINUTE = 100  # Rs. 1.00 per started minute
    MAX_TOPUP_PAISE = 10_000_000  # Rs. 1,00,000.00 per mock top-up
