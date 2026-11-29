import os
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    department TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    department TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    priority INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    suggested_fix TEXT NOT NULL DEFAULT '',
    reassigned INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS complaints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    text TEXT NOT NULL,
    department TEXT NOT NULL,
    classified_by TEXT NOT NULL,
    urgency INTEGER NOT NULL,
    priority INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    suggested_fix TEXT NOT NULL DEFAULT '',
    triage_ms INTEGER NOT NULL DEFAULT 0,
    priority_reason TEXT NOT NULL DEFAULT ''
);
"""

# Columns added after the first release: ALTER TABLE ADD COLUMN when missing.
MIGRATIONS = {
    "users": [
        ("is_guest", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "incidents": [
        ("summary", "TEXT NOT NULL DEFAULT ''"),
        ("suggested_fix", "TEXT NOT NULL DEFAULT ''"),
        ("reassigned", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "complaints": [
        ("summary", "TEXT NOT NULL DEFAULT ''"),
        ("suggested_fix", "TEXT NOT NULL DEFAULT ''"),
        ("triage_ms", "INTEGER NOT NULL DEFAULT 0"),
        ("priority_reason", "TEXT NOT NULL DEFAULT ''"),
    ],
}


def db_path() -> str:
    return os.environ.get("DB_PATH", "./support.db")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    for table, cols in MIGRATIONS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, decl in cols:
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
    conn.commit()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
