"""Atomic server-side per-minute billing helpers for Pulse calls."""


def calculate_billable_minute(elapsed_seconds):
    """Return the 1-based billable minute index for elapsed call seconds."""
    safe_seconds = max(0, int(elapsed_seconds))
    return (safe_seconds // 60) + 1


def charge_call_minute(db, call_id, wallet_id, billable_minute, rate_paise, billed_at_iso):
    """Atomically debit wallet and record a unique charge for one call minute.

    Caller must manage the surrounding SQLite transaction (e.g. BEGIN IMMEDIATE)
    so the wallet debit, wallet_transactions row, and call_charges row commit
    or roll back together.

    Returns (True, wallet_transaction_id) on success or (False, None) if the
    wallet lacks sufficient balance.
    """
    debit_cursor = db.execute(
        """
        UPDATE wallets
        SET balance_paise = balance_paise - ?,
            updated_at = ?
        WHERE id = ? AND balance_paise >= ?;
        """,
        (rate_paise, billed_at_iso, wallet_id, rate_paise),
    )
    if debit_cursor.rowcount != 1:
        return False, None

    tx_cursor = db.execute(
        """
        INSERT INTO wallet_transactions (
            wallet_id, transaction_type, amount_paise, description, created_at
        )
        VALUES (?, 'debit', ?, ?, ?);
        """,
        (wallet_id, rate_paise, f"Pulse call minute {billable_minute}", billed_at_iso),
    )
    tx_id = tx_cursor.lastrowid

    db.execute(
        """
        INSERT INTO call_charges (
            call_id,
            wallet_id,
            wallet_transaction_id,
            billable_minute,
            amount_paise,
            billed_at
        )
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        (call_id, wallet_id, tx_id, billable_minute, rate_paise, billed_at_iso),
    )

    return True, tx_id


def get_call_billing_summary(db, call_id, caller_id):
    """Return (billed_minutes, total_charged_paise, balance_paise) for a call."""
    charge_row = db.execute(
        """
        SELECT
            COUNT(*) AS billed_minutes,
            COALESCE(SUM(amount_paise), 0) AS total_charged_paise
        FROM call_charges
        WHERE call_id = ?;
        """,
        (call_id,),
    ).fetchone()

    wallet_row = db.execute(
        "SELECT balance_paise FROM wallets WHERE user_id = ? LIMIT 1;",
        (caller_id,),
    ).fetchone()

    billed_minutes = int(charge_row["billed_minutes"]) if charge_row else 0
    total_charged_paise = int(charge_row["total_charged_paise"]) if charge_row else 0
    balance_paise = int(wallet_row["balance_paise"]) if wallet_row else 0
    return billed_minutes, total_charged_paise, balance_paise
