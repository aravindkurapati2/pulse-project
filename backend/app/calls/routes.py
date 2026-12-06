"""Call lifecycle endpoints: start, heartbeat, and end with per-minute billing."""

import sqlite3
import uuid
from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify, request

from app.auth import require_auth
from app.auth.security import parse_utc, utc_now
from app.calls.billing import (
    calculate_billable_minute,
    charge_call_minute,
    get_call_billing_summary,
)
from app.database import get_db
from app.wallet.validators import paise_to_rupees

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
    """Start a call and atomically charge minute 1 (100 paise) upfront."""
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
    rate_paise = int(current_app.config.get("CALL_RATE_PAISE_PER_MINUTE", 100))
    call_id = f"call_{uuid.uuid4().hex}"
    now_iso = utc_now().isoformat()

    try:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE;")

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
            db.rollback()
            return _json_error(
                "Conflict",
                "Caller already has an active call.",
                409,
            )

        wallet = db.execute(
            "SELECT id, balance_paise FROM wallets WHERE user_id = ? LIMIT 1;",
            (caller_id,),
        ).fetchone()
        if wallet is None:
            db.rollback()
            return _json_error(
                "Not Found",
                "Wallet not found for the authenticated user.",
                404,
            )

        if wallet["balance_paise"] < rate_paise:
            db.rollback()
            return _json_error(
                "Payment Required",
                "Insufficient wallet balance. At least ₹1.00 is required to start a call.",
                402,
            )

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

        charged, _ = charge_call_minute(
            db,
            call_id=call_id,
            wallet_id=wallet["id"],
            billable_minute=1,
            rate_paise=rate_paise,
            billed_at_iso=now_iso,
        )
        if not charged:
            db.rollback()
            return _json_error(
                "Payment Required",
                "Insufficient wallet balance. At least ₹1.00 is required to start a call.",
                402,
            )

        billed_minutes, total_charged_paise, balance_paise = get_call_billing_summary(
            db, call_id, caller_id
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        return _json_error(
            "Conflict",
            "Caller already has an active call.",
            409,
        )
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Failed to start and bill call")
        return _json_error(
            "Internal Server Error",
            "Could not start call due to a database error.",
            500,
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
                "billed_minutes": billed_minutes,
                "total_charged_paise": total_charged_paise,
                "total_charged_rupees": paise_to_rupees(total_charged_paise),
                "balance_paise": balance_paise,
                "balance_rupees": paise_to_rupees(balance_paise),
                "currency": "INR",
            }
        ),
        201,
    )


@calls_bp.post("/<call_id>/heartbeat")
@require_auth
def heartbeat_call(call_id):
    """Process unpaid started minutes atomically; auto-end if wallet runs out."""
    db = get_db()
    caller_id = g.current_user["id"]
    rate_paise = int(current_app.config.get("CALL_RATE_PAISE_PER_MINUTE", 100))

    try:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE;")

        call_row, error_response = _get_call_or_error(db, call_id, caller_id)
        if error_response is not None:
            db.rollback()
            return error_response

        if call_row["status"] != "active":
            db.rollback()
            return _json_error(
                "Conflict",
                "Cannot send heartbeat for an ended call.",
                409,
            )

        wallet = db.execute(
            "SELECT id, balance_paise FROM wallets WHERE user_id = ? LIMIT 1;",
            (caller_id,),
        ).fetchone()
        if wallet is None:
            db.rollback()
            return _json_error(
                "Not Found",
                "Wallet not found for the authenticated user.",
                404,
            )

        now = utc_now()
        now_iso = now.isoformat()
        started_dt = parse_utc(call_row["started_at"])
        elapsed_seconds = _elapsed_seconds(call_row["started_at"], now)
        target_minute = calculate_billable_minute(elapsed_seconds)

        existing_rows = db.execute(
            """
            SELECT billable_minute
            FROM call_charges
            WHERE call_id = ?
            ORDER BY billable_minute ASC;
            """,
            (call_id,),
        ).fetchall()
        billed_minutes_set = {int(row["billable_minute"]) for row in existing_rows}

        newly_billed_minutes = []
        auto_ended = False
        ended_at_iso = None
        end_reason = None

        for minute in range(1, target_minute + 1):
            if minute in billed_minutes_set:
                continue

            charged, _ = charge_call_minute(
                db,
                call_id=call_id,
                wallet_id=wallet["id"],
                billable_minute=minute,
                rate_paise=rate_paise,
                billed_at_iso=now_iso,
            )
            if charged:
                billed_minutes_set.add(minute)
                newly_billed_minutes.append(minute)
            else:
                # Auto-end at the exact start boundary of the first unpaid minute.
                boundary_dt = started_dt + timedelta(seconds=60 * (minute - 1))
                ended_at_iso = boundary_dt.isoformat()
                elapsed_seconds = _elapsed_seconds(call_row["started_at"], boundary_dt)
                auto_ended = True
                end_reason = "insufficient_balance"

                db.execute(
                    """
                    UPDATE calls
                    SET status = 'ended',
                        ended_at = ?,
                        last_heartbeat_at = ?
                    WHERE id = ? AND caller_id = ? AND status = 'active';
                    """,
                    (ended_at_iso, now_iso, call_id, caller_id),
                )
                break

        if not auto_ended:
            db.execute(
                """
                UPDATE calls
                SET last_heartbeat_at = ?
                WHERE id = ? AND caller_id = ? AND status = 'active';
                """,
                (now_iso, call_id, caller_id),
            )

        billed_minutes, total_charged_paise, balance_paise = get_call_billing_summary(
            db, call_id, caller_id
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Failed to process call heartbeat")
        return _json_error(
            "Internal Server Error",
            "Could not process call heartbeat due to a database error.",
            500,
        )

    response_payload = {
        "call_id": call_row["id"],
        "status": "ended" if auto_ended else "active",
        "auto_ended": auto_ended,
        "started_at": call_row["started_at"],
        "last_heartbeat_at": now_iso,
        "elapsed_seconds": elapsed_seconds,
        "billed_minutes": billed_minutes,
        "total_charged_paise": total_charged_paise,
        "total_charged_rupees": paise_to_rupees(total_charged_paise),
        "balance_paise": balance_paise,
        "balance_rupees": paise_to_rupees(balance_paise),
        "currency": "INR",
        "billing": {
            "rate_paise_per_minute": rate_paise,
            "current_billable_minute": target_minute,
            "newly_billed_minutes": newly_billed_minutes,
            "billed_minutes": billed_minutes,
            "total_charged_paise": total_charged_paise,
        },
    }
    if auto_ended:
        response_payload["ended_at"] = ended_at_iso
        response_payload["end_reason"] = end_reason

    return jsonify(response_payload), 200


def _build_ended_call_response(
    db,
    call_id,
    caller_id,
    started_at,
    last_heartbeat_at,
    ended_at_iso,
    reference_dt,
    already_ended,
):
    """Build a consistent JSON payload for ended calls with billing summary."""
    billed_minutes, total_charged_paise, balance_paise = get_call_billing_summary(
        db, call_id, caller_id
    )
    return (
        jsonify(
            {
                "call_id": call_id,
                "status": "ended",
                "started_at": started_at,
                "last_heartbeat_at": last_heartbeat_at,
                "ended_at": ended_at_iso,
                "elapsed_seconds": _elapsed_seconds(started_at, reference_dt),
                "already_ended": already_ended,
                "billed_minutes": billed_minutes,
                "total_charged_paise": total_charged_paise,
                "total_charged_rupees": paise_to_rupees(total_charged_paise),
                "balance_paise": balance_paise,
                "balance_rupees": paise_to_rupees(balance_paise),
                "currency": "INR",
            }
        ),
        200,
    )


@calls_bp.post("/<call_id>/end")
@require_auth
def end_call(call_id):
    """End an active call safely without adding extra charges; idempotent on repeats."""
    db = get_db()
    caller_id = g.current_user["id"]
    call_row, error_response = _get_call_or_error(db, call_id, caller_id)
    if error_response is not None:
        return error_response

    if call_row["status"] == "ended":
        return _build_ended_call_response(
            db,
            call_id=call_row["id"],
            caller_id=caller_id,
            started_at=call_row["started_at"],
            last_heartbeat_at=call_row["last_heartbeat_at"],
            ended_at_iso=call_row["ended_at"],
            reference_dt=parse_utc(call_row["ended_at"]),
            already_ended=True,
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
            return _build_ended_call_response(
                db,
                call_id=refreshed["id"],
                caller_id=caller_id,
                started_at=refreshed["started_at"],
                last_heartbeat_at=refreshed["last_heartbeat_at"],
                ended_at_iso=refreshed["ended_at"],
                reference_dt=parse_utc(refreshed["ended_at"]),
                already_ended=True,
            )
        return _json_error("Conflict", "Could not end call.", 409)

    db.commit()
    return _build_ended_call_response(
        db,
        call_id=call_row["id"],
        caller_id=caller_id,
        started_at=call_row["started_at"],
        last_heartbeat_at=call_row["last_heartbeat_at"],
        ended_at_iso=now_iso,
        reference_dt=now,
        already_ended=False,
    )
