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
    """Initialize SQLite tables, constraints, and seeded caller user."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    seed_phone = current_app.config.get("SEED_CALLER_PHONE", "+910000000001")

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

            CREATE INDEX IF NOT EXISTS idx_otp_codes_user_id
                ON otp_codes (user_id, id DESC);

            CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_id
                ON auth_sessions (user_id);
            """
        )
        conn.execute(
            "INSERT OR IGNORE INTO users (phone, role) VALUES (?, 'caller');",
            (seed_phone,),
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
