"""SQLite setup and connection handling."""
import os
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    transaction_id TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    amount         REAL NOT NULL,
    timestamp      TEXT NOT NULL,
    location       TEXT NOT NULL,
    channel        TEXT NOT NULL,
    risk_score     INTEGER NOT NULL DEFAULT 0,
    risk_level     TEXT NOT NULL DEFAULT 'low',
    status         TEXT NOT NULL DEFAULT 'pending',
    reasons        TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_transactions_user ON transactions(user_id, timestamp);

CREATE TABLE IF NOT EXISTS user_history (
    user_id           TEXT PRIMARY KEY,
    transaction_count INTEGER NOT NULL,
    average_amount    REAL NOT NULL
);
"""


def db_path() -> str:
    # Read at call time so tests can point to a temporary file.
    return os.environ.get("FRAUDSHIELD_DB", "fraudshield.db")


# Columns added after the first milestone. Older database files get them
# via ALTER TABLE so nobody has to delete their fraudshield.db.
MIGRATIONS = {
    "risk_score": "INTEGER NOT NULL DEFAULT 0",
    "risk_level": "TEXT NOT NULL DEFAULT 'low'",
    "status": "TEXT NOT NULL DEFAULT 'pending'",
    "reasons": "TEXT NOT NULL DEFAULT '[]'",
}

INDEXES = """
CREATE INDEX IF NOT EXISTS idx_transactions_risk ON transactions(risk_level, status);
"""


def init_db() -> None:
    conn = sqlite3.connect(db_path())
    try:
        conn.executescript(SCHEMA)
        existing = {r[1] for r in conn.execute("PRAGMA table_info(transactions)")}
        for name, definition in MIGRATIONS.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE transactions ADD COLUMN {name} {definition}")
        conn.executescript(INDEXES)
        conn.commit()
    finally:
        conn.close()


def get_conn():
    """FastAPI dependency: one connection per request."""
    # FastAPI runs sync dependencies and sync endpoints on different worker
    # threads, so the connection must be usable across threads. It is still
    # one connection per request, never shared between requests.
    conn = sqlite3.connect(db_path(), check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()
