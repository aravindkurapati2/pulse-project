"""Reusable Bearer token authentication helpers for protected routes."""

from functools import wraps

from flask import g, jsonify, request

from app.auth.security import hash_auth_token, parse_utc, utc_now
from app.database import get_db


def _unauthorized(message):
    """Return a consistent 401 Unauthorized JSON error response."""
    return (
        jsonify(
            {
                "error": "Unauthorized",
                "message": message,
                "status_code": 401,
            }
        ),
        401,
    )


def extract_bearer_token():
    """Extract the raw token from an Authorization: Bearer <token> header."""
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        return None, "Missing Authorization header."

    parts = auth_header.strip().split()
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        return None, "Invalid Authorization header format. Expected Bearer <token>."

    return parts[1], None


def authenticate_request():
    """Validate the request's Bearer token against active SQLite sessions."""
    raw_token, error_message = extract_bearer_token()
    if error_message:
        return None, None, error_message

    token_hash = hash_auth_token(raw_token)
    db = get_db()
    row = db.execute(
        """
        SELECT
            auth_sessions.id AS session_id,
            auth_sessions.expires_at AS expires_at,
            auth_sessions.revoked_at AS revoked_at,
            users.id AS user_id,
            users.phone AS phone,
            users.role AS role
        FROM auth_sessions
        INNER JOIN users ON users.id = auth_sessions.user_id
        WHERE auth_sessions.token_hash = ?
        LIMIT 1;
        """,
        (token_hash,),
    ).fetchone()

    if row is None or row["revoked_at"] is not None:
        return None, None, "Invalid or revoked authentication token."

    if row["expires_at"] is not None and parse_utc(row["expires_at"]) <= utc_now():
        return None, None, "Authentication token has expired."

    user = {
        "id": row["user_id"],
        "phone": row["phone"],
        "role": row["role"],
    }
    return user, row["session_id"], None


def require_auth(view_func):
    """Decorator that enforces valid Bearer token authentication on a route."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        user, session_id, error_message = authenticate_request()
        if error_message:
            return _unauthorized(error_message)

        g.current_user = user
        g.auth_session_id = session_id
        return view_func(*args, **kwargs)

    return wrapped
