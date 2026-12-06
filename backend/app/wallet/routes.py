"""Wallet balance, mock top-up, and transaction history endpoints."""

import sqlite3

from flask import Blueprint, current_app, g, jsonify, request

from app.auth import require_auth
from app.auth.security import utc_now
from app.database import get_db
from app.wallet.validators import paise_to_rupees, parse_rupees_to_paise

wallet_bp = Blueprint("wallet", __name__, url_prefix="/wallet")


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


def _get_user_wallet(db, user_id):
    """Fetch the wallet row belonging strictly to the authenticated user."""
    return db.execute(
        """
        SELECT id, user_id, balance_paise, created_at, updated_at
        FROM wallets
        WHERE user_id = ?
        LIMIT 1;
        """,
        (user_id,),
    ).fetchone()


@wallet_bp.get("")
@require_auth
def get_wallet():
    """Return the authenticated user's current wallet balance."""
    db = get_db()
    wallet = _get_user_wallet(db, g.current_user["id"])
    if wallet is None:
        return _json_error(
            "Not Found",
            "Wallet not found for the authenticated user.",
            404,
        )

    balance_paise = wallet["balance_paise"]
    return (
        jsonify(
            {
                "balance_paise": balance_paise,
                "balance_rupees": paise_to_rupees(balance_paise),
                "currency": "INR",
            }
        ),
        200,
    )


@wallet_bp.post("/topups")
@require_auth
def create_topup():
    """Credit a mock rupee top-up to the authenticated user's wallet atomically."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _json_error("Bad Request", "Request body must be valid JSON.", 400)

    max_paise = int(current_app.config.get("MAX_TOPUP_PAISE", 10_000_000))
    amount_paise, validation_error = parse_rupees_to_paise(
        data.get("amount"),
        max_paise=max_paise,
    )
    if validation_error:
        return _json_error("Bad Request", validation_error, 400)

    user_id = g.current_user["id"]
    db = get_db()
    wallet = _get_user_wallet(db, user_id)
    if wallet is None:
        return _json_error(
            "Not Found",
            "Wallet not found for the authenticated user.",
            404,
        )

    now_iso = utc_now().isoformat()
    description = "Mock wallet top-up"

    try:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE;")

        update_cursor = db.execute(
            """
            UPDATE wallets
            SET balance_paise = balance_paise + ?,
                updated_at = ?
            WHERE id = ? AND user_id = ?;
            """,
            (amount_paise, now_iso, wallet["id"], user_id),
        )
        if update_cursor.rowcount != 1:
            raise sqlite3.OperationalError("Wallet balance update affected 0 rows.")

        tx_cursor = db.execute(
            """
            INSERT INTO wallet_transactions (
                wallet_id, transaction_type, amount_paise, description, created_at
            )
            VALUES (?, 'credit', ?, ?, ?);
            """,
            (wallet["id"], amount_paise, description, now_iso),
        )
        new_tx_id = tx_cursor.lastrowid

        updated_wallet = db.execute(
            "SELECT balance_paise FROM wallets WHERE id = ? AND user_id = ?;",
            (wallet["id"], user_id),
        ).fetchone()
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Failed to process wallet top-up")
        return _json_error(
            "Internal Server Error",
            "Could not process wallet top-up due to a database error.",
            500,
        )

    new_balance_paise = updated_wallet["balance_paise"]
    return (
        jsonify(
            {
                "message": "Wallet topped up successfully.",
                "balance_paise": new_balance_paise,
                "balance_rupees": paise_to_rupees(new_balance_paise),
                "currency": "INR",
                "transaction": {
                    "id": new_tx_id,
                    "transaction_type": "credit",
                    "amount_paise": amount_paise,
                    "amount_rupees": paise_to_rupees(amount_paise),
                    "description": description,
                    "created_at": now_iso,
                },
            }
        ),
        201,
    )


@wallet_bp.get("/transactions")
@require_auth
def list_transactions():
    """Return the authenticated user's wallet transactions, newest first."""
    db = get_db()
    wallet = _get_user_wallet(db, g.current_user["id"])
    if wallet is None:
        return _json_error(
            "Not Found",
            "Wallet not found for the authenticated user.",
            404,
        )

    rows = db.execute(
        """
        SELECT id, transaction_type, amount_paise, description, created_at
        FROM wallet_transactions
        WHERE wallet_id = ?
        ORDER BY created_at DESC, id DESC;
        """,
        (wallet["id"],),
    ).fetchall()

    transactions = [
        {
            "id": row["id"],
            "transaction_type": row["transaction_type"],
            "amount_paise": row["amount_paise"],
            "amount_rupees": paise_to_rupees(row["amount_paise"]),
            "description": row["description"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]

    return (
        jsonify(
            {
                "currency": "INR",
                "transactions": transactions,
            }
        ),
        200,
    )
