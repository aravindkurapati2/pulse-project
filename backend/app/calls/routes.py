"""Call lifecycle endpoints: start, heartbeat, and end."""

import sqlite3
import uuid

from flask import Blueprint, g, jsonify, request

from app.auth import require_auth
from app.auth.security import parse_utc, utc_now
from app.database import get_db

calls_bp = Blueprint("calls", __name__, url_prefix="/calls")


def _json_error(error_name, message, status_code):
    """Return a consistent JSON error response."""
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


def _elapsed_seconds(started_at_iso, reference_dt):
    """Calculate non-negative integer elapsed seconds from started_at."""
    delta = reference_dt - parse_utc(started_at_iso)
    return max(0, int(delta.total_seconds()))


def _get_call_or_error(db, call_id, caller_id):
    """Fetch a call by ID and verify it belongs to the authenticated caller."""
    call_row = db.execute(
        """
        SELECT
            id,
            caller_id,
            listener_id,
            status,
            started_at,
            last_heartbeat_at,
            ended_at
        FROM calls
        WHERE id = ?
        LIMIT 1;
        """,
        (call_id,),
    ).fetchone()

    if call_row is None:
        return None, _json_error("Not Found", "Call not found.", 404)

    if call_row["caller_id"] != caller_id:
        return None, _json_error(
            "Forbidden",
            "You do not have permission to access this call.",
            403,
        )

    return call_row, None


@calls_bp.post("")
@require_auth
def start_call():
    """Start and automatically accept a call with a seeded active listener."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _json_error("Bad Request", "Request body must be valid JSON.", 400)

    raw_listener_id = data.get("listener_id")
    if not isinstance(raw_listener_id, str) or not raw_listener_id.strip():
        return _json_error(
            "Bad Request",
            "listener_id is required and must be a non-empty string.",
            400,
        )
    listener_id = raw_listener_id.strip()

    db = get_db()
    listener = db.execute(
        """
        SELECT id, name
        FROM listeners
        WHERE id = ? AND is_active = 1
        LIMIT 1;
        """,
        (listener_id,),
    ).fetchone()
    if listener is None:
        return _json_error(
            "Not Found",
            "Listener not found or unavailable.",
            404,
        )

    caller_id = g.current_user["id"]
    existing_active = db.execute(
        """
        SELECT id
        FROM calls
        WHERE caller_id = ? AND status = 'active'
        LIMIT 1;
        """,
        (caller_id,),
    ).fetchone()
    if existing_active is not None:
        return _json_error(
            "Conflict",
            "Caller already has an active call.",
            409,
        )

    call_id = f"call_{uuid.uuid4().hex}"
    now_iso = utc_now().isoformat()

    try:
        db.execute(
            """
            INSERT INTO calls (
                id,
                caller_id,
                listener_id,
                status,
                started_at,
                last_heartbeat_at,
                ended_at,
                created_at
            )
            VALUES (?, ?, ?, 'active', ?, ?, NULL, ?);
            """,
            (call_id, caller_id, listener["id"], now_iso, now_iso, now_iso),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        return _json_error(
            "Conflict",
            "Caller already has an active call.",
            409,
        )

    return (
        jsonify(
            {
                "call_id": call_id,
                "status": "active",
                "listener": {
                    "id": listener["id"],
                    "name": listener["name"],
                },
                "started_at": now_iso,
                "last_heartbeat_at": now_iso,
            }
        ),
        201,
    )


@calls_bp.post("/<call_id>/heartbeat")
@require_auth
def heartbeat_call(call_id):
    """Record a heartbeat timestamp for an active call without billing."""
    db = get_db()
    caller_id = g.current_user["id"]
    call_row, error_response = _get_call_or_error(db, call_id, caller_id)
    if error_response is not None:
        return error_response

    if call_row["status"] != "active":
        return _json_error(
            "Conflict",
            "Cannot send heartbeat for an ended call.",
            409,
        )

    now = utc_now()
    now_iso = now.isoformat()
    cursor = db.execute(
        """
        UPDATE calls
        SET last_heartbeat_at = ?
        WHERE id = ? AND caller_id = ? AND status = 'active';
        """,
        (now_iso, call_id, caller_id),
    )
    if cursor.rowcount != 1:
        db.rollback()
        return _json_error(
            "Conflict",
            "Cannot send heartbeat for an ended call.",
            409,
        )
    db.commit()

    return (
        jsonify(
            {
                "call_id": call_row["id"],
                "status": "active",
                "started_at": call_row["started_at"],
                "last_heartbeat_at": now_iso,
                "elapsed_seconds": _elapsed_seconds(call_row["started_at"], now),
            }
        ),
        200,
    )


@calls_bp.post("/<call_id>/end")
@require_auth
def end_call(call_id):
    """End an active call safely; repeated end requests preserve original ended_at."""
    db = get_db()
    caller_id = g.current_user["id"]
    call_row, error_response = _get_call_or_error(db, call_id, caller_id)
    if error_response is not None:
        return error_response

    if call_row["status"] == "ended":
        ended_dt = parse_utc(call_row["ended_at"])
        return (
            jsonify(
                {
                    "call_id": call_row["id"],
                    "status": "ended",
                    "started_at": call_row["started_at"],
                    "last_heartbeat_at": call_row["last_heartbeat_at"],
                    "ended_at": call_row["ended_at"],
                    "elapsed_seconds": _elapsed_seconds(call_row["started_at"], ended_dt),
                    "already_ended": True,
                }
            ),
            200,
        )

    now = utc_now()
    now_iso = now.isoformat()
    cursor = db.execute(
        """
        UPDATE calls
        SET status = 'ended',
            ended_at = ?
        WHERE id = ? AND caller_id = ? AND status = 'active';
        """,
        (now_iso, call_id, caller_id),
    )
    if cursor.rowcount != 1:
        db.rollback()
        refreshed = db.execute(
            """
            SELECT id, status, started_at, last_heartbeat_at, ended_at
            FROM calls
            WHERE id = ?
            LIMIT 1;
            """,
            (call_id,),
        ).fetchone()
        if refreshed is not None and refreshed["status"] == "ended":
            ended_dt = parse_utc(refreshed["ended_at"])
            return (
                jsonify(
                    {
                        "call_id": refreshed["id"],
                        "status": "ended",
                        "started_at": refreshed["started_at"],
                        "last_heartbeat_at": refreshed["last_heartbeat_at"],
                        "ended_at": refreshed["ended_at"],
                        "elapsed_seconds": _elapsed_seconds(
                            refreshed["started_at"], ended_dt
                        ),
                        "already_ended": True,
                    }
                ),
                200,
            )
        return _json_error("Conflict", "Could not end call.", 409)

    db.commit()
    return (
        jsonify(
            {
                "call_id": call_row["id"],
                "status": "ended",
                "started_at": call_row["started_at"],
                "last_heartbeat_at": call_row["last_heartbeat_at"],
                "ended_at": now_iso,
                "elapsed_seconds": _elapsed_seconds(call_row["started_at"], now),
                "already_ended": False,
            }
        ),
        200,
    )
