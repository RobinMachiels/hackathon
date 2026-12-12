"""SQLite WAL database initialization and connection helpers."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id              TEXT PRIMARY KEY,
    username        TEXT NOT NULL UNIQUE,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('admin', 'operator')),
    is_active       INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS refresh_tokens (
    token_hash      TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at      TEXT NOT NULL,
    revoked_at      TEXT
);

CREATE TABLE IF NOT EXISTS rigs (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    token_hash      TEXT NOT NULL UNIQUE,
    ac_cars_dir     TEXT,
    writable_ok     INTEGER NOT NULL DEFAULT 0,
    last_seen_at    TEXT,
    status          TEXT NOT NULL DEFAULT 'offline' CHECK (status IN ('online', 'offline', 'error')),
    error_message   TEXT,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS liveries (
    id               TEXT PRIMARY KEY,
    car_id           TEXT NOT NULL,
    skin_folder_name TEXT NOT NULL,
    skin_name        TEXT NOT NULL,
    brand_name       TEXT NOT NULL,
    spec_json        TEXT NOT NULL,
    zip_sha256       TEXT NOT NULL,
    zip_size_bytes   INTEGER NOT NULL,
    created_by       TEXT NOT NULL REFERENCES users(id),
    created_at       TEXT NOT NULL,
    UNIQUE(car_id, skin_folder_name)
);

CREATE TABLE IF NOT EXISTS deploy_jobs (
    id               TEXT PRIMARY KEY,
    rig_id           TEXT NOT NULL REFERENCES rigs(id) ON DELETE CASCADE,
    livery_id        TEXT REFERENCES liveries(id) ON DELETE SET NULL,
    action           TEXT NOT NULL CHECK (action IN ('install', 'remove')),
    car_id           TEXT NOT NULL,
    skin_folder_name TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'queued'
                     CHECK (status IN ('queued', 'downloading', 'installed', 'removed', 'failed')),
    error_message    TEXT,
    requested_by     TEXT NOT NULL REFERENCES users(id),
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rig_installed_skins (
    rig_id           TEXT NOT NULL REFERENCES rigs(id) ON DELETE CASCADE,
    car_id           TEXT NOT NULL,
    skin_folder_name TEXT NOT NULL,
    livery_id        TEXT REFERENCES liveries(id) ON DELETE SET NULL,
    zip_sha256       TEXT,
    installed_at     TEXT NOT NULL,
    PRIMARY KEY (rig_id, car_id, skin_folder_name)
);

CREATE INDEX IF NOT EXISTS idx_deploy_jobs_rig_status ON deploy_jobs(rig_id, status, created_at);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_user ON refresh_tokens(user_id);
"""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now_utc().isoformat()


def parse_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def connect(db_path: Path) -> sqlite3.Connection:
    """Open a SQLite connection configured with WAL mode and foreign keys."""
    conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_db(db_path: Path) -> None:
    """Create database tables and indexes if they do not exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with connect(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()


@contextmanager
def get_conn(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Context manager yielding an open SQLite connection that commits/rolls back cleanly."""
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
