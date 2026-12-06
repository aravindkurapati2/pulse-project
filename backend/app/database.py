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
    """Initialize the SQLite database file and verify it is writable."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("SELECT 1;")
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
