"""SQLite research.db helpers."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from signal_engine.research.nv_config import DATA_DIR, DB_PATH, SCHEMA_PATH


def ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def connect() -> sqlite3.Connection:
    ensure_data_dir()
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_schema() -> None:
    ensure_data_dir()
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = connect()
    try:
        conn.executescript(sql)
        conn.commit()
    finally:
        conn.close()


def log_analysis(action: str, detail: str | None = None) -> None:
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO analysis_log (at_ms, action, detail) VALUES (?,?,?)",
            (int(time.time() * 1000), action, detail),
        )
        conn.commit()
    finally:
        conn.close()


def latest_snapshot_id() -> int | None:
    conn = connect()
    try:
        row = conn.execute(
            "SELECT id FROM universe_snapshot ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return int(row["id"]) if row else None
    finally:
        conn.close()