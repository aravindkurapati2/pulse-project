"""OTP request, OTP verification, and authenticated user routes."""

from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify, request

from app.auth.helpers import require_auth
from app.auth.security import (
    generate_auth_token,
    generate_otp_code,
    hash_auth_token,
    hash_otp_code,
    parse_utc,
    utc_now,
    validate_otp_code,
    validate_phone,
    verify_otp_hash,
)
from app.database import get_db

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def _json_error(error_name, message, status_code):
    """Return a consistent JSON error payload."""
    return (
        jsonify(
            {
                "error": error_name,
                "message": message,
                "status_code": status_code,
            }
        ),
        status_code,
    )


def _get_json_object():
    """Parse request JSON and verify it is a JSON object."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None
    return data


def _get_or_create_caller(db, phone):
    """Fetch existing user by phone or insert a new caller and wallet row."""
    user = db.execute(
        "SELECT id, phone, role FROM users WHERE phone = ? LIMIT 1;",
        (phone,),
    ).fetchone()
    if user is not None:
        return user

    db.execute(
        "INSERT OR IGNORE INTO users (phone, role) VALUES (?, 'caller');",
        (phone,),
    )
    user = db.execute(
        "SELECT id, phone, role FROM users WHERE phone = ? LIMIT 1;",
        (phone,),
    ).fetchone()
    db.execute(
        "INSERT OR IGNORE INTO wallets (user_id, balance_paise) VALUES (?, 0);",
        (user["id"],),
    )
    return user


@auth_bp.post("/otp/request")
def request_otp():
    """Generate and store a hashed 6-digit OTP valid for 5 minutes."""
    data = _get_json_object()
    if data is None:
        return _json_error(
            "Bad Request",
            "Request body must be valid JSON.",
            400,
        )

    phone = validate_phone(data.get("phone"))
    if phone is None:
        return _json_error(
            "Bad Request",
            "Invalid phone number. Use E.164 format (for example, +910000000001).",
            400,
        )

    db = get_db()
    user = _get_or_create_caller(db, phone)

    now = utc_now()
    now_iso = now.isoformat()
    expiry_minutes = int(current_app.config.get("OTP_EXPIRY_MINUTES", 5))
    max_attempts = int(current_app.config.get("OTP_MAX_ATTEMPTS", 5))
    expires_at_iso = (now + timedelta(minutes=expiry_minutes)).isoformat()

    # Invalidate any earlier unused OTPs for this user so only the latest works.
    db.execute(
        "UPDATE otp_codes SET used_at = ? WHERE user_id = ? AND used_at IS NULL;",
        (now_iso, user["id"]),
    )

    otp_code = generate_otp_code()
    salt, code_hash = hash_otp_code(otp_code)

    db.execute(
        """
        INSERT INTO otp_codes (
            user_id, code_salt, code_hash, attempts, max_attempts, expires_at, created_at
        )
        VALUES (?, ?, ?, 0, ?, ?, ?);
        """,
        (user["id"], salt, code_hash, max_attempts, expires_at_iso, now_iso),
    )
    db.commit()

    response_body = {
        "message": "OTP generated successfully.",
        "phone": phone,
        "expires_in_seconds": expiry_minutes * 60,
    }

    is_production = bool(current_app.config.get("IS_PRODUCTION", False))
    expose_dev_otp = bool(current_app.config.get("EXPOSE_DEV_OTP", False))
    if expose_dev_otp and not is_production:
        current_app.logger.info("Development OTP for %s: %s", phone, otp_code)
        response_body["dev_otp"] = otp_code

    return jsonify(response_body), 200


@auth_bp.post("/otp/verify")
def verify_otp():
    """Verify a submitted 6-digit OTP and issue a Bearer authentication token."""
    data = _get_json_object()
    if data is None:
        return _json_error(
            "Bad Request",
            "Request body must be valid JSON.",
            400,
        )

    phone = validate_phone(data.get("phone"))
    if phone is None:
        return _json_error(
            "Bad Request",
            "Invalid phone number. Use E.164 format (for example, +910000000001).",
            400,
        )

    code = validate_otp_code(data.get("code"))
    if code is None:
        return _json_error(
            "Bad Request",
            "Invalid OTP format. Expected a 6-digit code.",
            400,
        )

    db = get_db()
    user = db.execute(
        "SELECT id, phone, role FROM users WHERE phone = ? LIMIT 1;",
        (phone,),
    ).fetchone()
    if user is None:
        return _json_error(
            "Unauthorized",
            "No active OTP found for this phone number.",
            401,
        )

    otp_row = db.execute(
        """
        SELECT id, code_salt, code_hash, attempts, max_attempts, expires_at, used_at
        FROM otp_codes
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT 1;
        """,
        (user["id"],),
    ).fetchone()

    if otp_row is None:
        return _json_error(
            "Unauthorized",
            "No active OTP found. Please request a new OTP.",
            401,
        )

    if otp_row["used_at"] is not None:
        return _json_error(
            "Unauthorized",
            "OTP has already been used. Please request a new OTP.",
            401,
        )

    if otp_row["attempts"] >= otp_row["max_attempts"]:
        return _json_error(
            "Too Many Requests",
            "Maximum verification attempts exceeded. Please request a new OTP.",
            429,
        )

    now = utc_now()
    if parse_utc(otp_row["expires_at"]) <= now:
        return _json_error(
            "Unauthorized",
            "OTP has expired. Please request a new OTP.",
            401,
        )

    if not verify_otp_hash(code, otp_row["code_salt"], otp_row["code_hash"]):
        new_attempts = otp_row["attempts"] + 1
        db.execute(
            "UPDATE otp_codes SET attempts = ? WHERE id = ?;",
            (new_attempts, otp_row["id"]),
        )
        db.commit()

        if new_attempts >= otp_row["max_attempts"]:
            return _json_error(
                "Too Many Requests",
                "Invalid OTP. Maximum verification attempts reached. Please request a new OTP.",
                429,
            )

        remaining = otp_row["max_attempts"] - new_attempts
        return _json_error(
            "Unauthorized",
            f"Invalid OTP. {remaining} attempt(s) remaining.",
            401,
        )

    now_iso = now.isoformat()
    cursor = db.execute(
        """
        UPDATE otp_codes
        SET used_at = ?, attempts = attempts + 1
        WHERE id = ? AND used_at IS NULL AND attempts < max_attempts;
        """,
        (now_iso, otp_row["id"]),
    )
    if cursor.rowcount != 1:
        db.rollback()
        return _json_error(
            "Unauthorized",
            "OTP is no longer valid. Please request a new OTP.",
            401,
        )

    raw_token = generate_auth_token()
    token_hash = hash_auth_token(raw_token)
    ttl_hours = int(current_app.config.get("AUTH_TOKEN_TTL_HOURS", 168))
    token_expires_at = (now + timedelta(hours=ttl_hours)).isoformat()

    db.execute(
        """
        INSERT INTO auth_sessions (user_id, token_hash, expires_at, created_at)
        VALUES (?, ?, ?, ?);
        """,
        (user["id"], token_hash, token_expires_at, now_iso),
    )
    db.commit()

    return (
        jsonify(
            {
                "message": "OTP verified successfully.",
                "token": raw_token,
                "token_type": "Bearer",
                "expires_at": token_expires_at,
                "user": {
                    "id": user["id"],
                    "phone": user["phone"],
                    "role": user["role"],
                },
            }
        ),
        200,
    )


@auth_bp.get("/me")
@require_auth
def get_authenticated_user():
    """Return the currently authenticated user for Bearer token verification."""
    return jsonify({"user": g.current_user}), 200
