"""SQLite database connection and initialization helpers."""

import sqlite3
from pathlib import Path

from flask import current_app, g


def get_db():
    """Return a request-scoped SQLite connection, opening one if needed."""
    if "db" not in g:
        db_path = Path(current_app.config["DATABASE_PATH"])
        db_path.parent.mkdir(parents=True, exist_ok=True)

        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        g.db = conn

    return g.db


def close_db(exception=None):
    """Close the request-scoped SQLite connection at the end of a request."""
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db():
    """Initialize SQLite tables, constraints, and seeded caller/listener rows."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    seed_phone = current_app.config.get("SEED_CALLER_PHONE", "+910000000001")
    seed_listener_id = current_app.config.get("SEED_LISTENER_ID", "listener_asha")
    seed_listener_name = current_app.config.get("SEED_LISTENER_NAME", "Asha")

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phone TEXT NOT NULL UNIQUE,
                role TEXT NOT NULL DEFAULT 'caller',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS otp_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                code_salt TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
                max_attempts INTEGER NOT NULL DEFAULT 5 CHECK (max_attempts > 0),
                expires_at TEXT NOT NULL,
                used_at TEXT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS auth_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                expires_at TEXT NULL,
                revoked_at TEXT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS wallets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL UNIQUE,
                balance_paise INTEGER NOT NULL DEFAULT 0 CHECK (balance_paise >= 0),
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS wallet_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                wallet_id INTEGER NOT NULL,
                transaction_type TEXT NOT NULL CHECK (transaction_type IN ('credit', 'debit')),
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                description TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (wallet_id) REFERENCES wallets (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS listeners (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS calls (
                id TEXT PRIMARY KEY,
                caller_id INTEGER NOT NULL,
                listener_id TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('active', 'ended')),
                started_at TEXT NOT NULL,
                last_heartbeat_at TEXT NOT NULL,
                ended_at TEXT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (caller_id) REFERENCES users (id) ON DELETE CASCADE,
                FOREIGN KEY (listener_id) REFERENCES listeners (id) ON DELETE RESTRICT
            );

            CREATE TABLE IF NOT EXISTS call_charges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                call_id TEXT NOT NULL,
                wallet_id INTEGER NOT NULL,
                wallet_transaction_id INTEGER NOT NULL UNIQUE,
                billable_minute INTEGER NOT NULL CHECK (billable_minute >= 1),
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                billed_at TEXT NOT NULL,
                FOREIGN KEY (call_id) REFERENCES calls (id) ON DELETE CASCADE,
                FOREIGN KEY (wallet_id) REFERENCES wallets (id) ON DELETE CASCADE,
                FOREIGN KEY (wallet_transaction_id) REFERENCES wallet_transactions (id) ON DELETE RESTRICT,
                UNIQUE (call_id, billable_minute)
            );

            CREATE INDEX IF NOT EXISTS idx_otp_codes_user_id
                ON otp_codes (user_id, id DESC);

            CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_id
                ON auth_sessions (user_id);

            CREATE INDEX IF NOT EXISTS idx_wallet_transactions_wallet_id_created
                ON wallet_transactions (wallet_id, created_at DESC, id DESC);

            CREATE INDEX IF NOT EXISTS idx_calls_caller_status
                ON calls (caller_id, status);

            CREATE UNIQUE INDEX IF NOT EXISTS idx_calls_one_active_per_caller
                ON calls (caller_id)
                WHERE status = 'active';

            CREATE INDEX IF NOT EXISTS idx_call_charges_call_id
                ON call_charges (call_id, billable_minute);
            """
        )
        conn.execute(
            "INSERT OR IGNORE INTO users (phone, role) VALUES (?, 'caller');",
            (seed_phone,),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO wallets (user_id, balance_paise)
            SELECT id, 0 FROM users WHERE phone = ?;
            """,
            (seed_phone,),
        )
        conn.execute(
            "INSERT OR IGNORE INTO listeners (id, name, is_active) VALUES (?, ?, 1);",
            (seed_listener_id, seed_listener_name),
        )
        conn.commit()
    finally:
        conn.close()


def check_db_health():
    """Verify the SQLite database responds to a lightweight query."""
    conn = get_db()
    conn.execute("SELECT 1;").fetchone()
    return True


def init_app(app):
    """Register database teardown hooks and initialize SQLite on startup."""
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()
