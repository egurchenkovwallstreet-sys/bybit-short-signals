"""Журнал сделок NB2 (3TF/4TF стох, вход NW на EM6_NB2_ENTRY_ARROW_INTERVAL), SQLite НВ."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import config

_NB2_SCHEMA = """
CREATE TABLE IF NOT EXISTS nb2_trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    status TEXT NOT NULL,
    opened_at INTEGER NOT NULL,
    closed_at INTEGER,
    entry_price REAL NOT NULL,
    exit_price REAL,
    qty REAL NOT NULL,
    margin REAL,
    leverage INTEGER NOT NULL,
    stop_price REAL NOT NULL,
    best_price REAL NOT NULL,
    worst_price REAL NOT NULL,
    max_roe REAL,
    min_roe REAL,
    exit_reason TEXT,
    pnl_usd REAL,
    roe_pct REAL,
    entry_order_id TEXT,
    last_exchange_stop REAL,
    entry_json TEXT,
    entry_snapshot TEXT
);
CREATE INDEX IF NOT EXISTS nb2_trades_status ON nb2_trades(status);
CREATE INDEX IF NOT EXISTS nb2_trades_symbol ON nb2_trades(symbol);
CREATE INDEX IF NOT EXISTS nb2_trades_closed ON nb2_trades(closed_at);
"""


def ensure_nb2_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(_NB2_SCHEMA)


class Nb2Store:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config.PAPER_SQLITE_PATH

    def open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.executescript(_NB2_SCHEMA)
        return conn

    @staticmethod
    def _json(v: Any) -> str:
        return json.dumps(v or {}, ensure_ascii=False)

    def purge_all(self, conn: sqlite3.Connection) -> int:
        n = conn.execute("DELETE FROM nb2_trades").rowcount
        conn.commit()
        return n

    def insert_open(self, conn: sqlite3.Connection, row: dict[str, Any]) -> int:
        cur = conn.execute(
            """
            INSERT INTO nb2_trades(
                symbol, side, status, opened_at, entry_price, qty, margin, leverage,
                stop_price, best_price, worst_price, max_roe, min_roe, entry_order_id,
                last_exchange_stop, entry_json, entry_snapshot
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                row["symbol"],
                row["side"],
                "open",
                row["opened_at"],
                row["entry_price"],
                row["qty"],
                row.get("margin"),
                row["leverage"],
                row["stop_price"],
                row["best_price"],
                row["worst_price"],
                row.get("max_roe", 0.0),
                row.get("min_roe", 0.0),
                row.get("entry_order_id"),
                row.get("last_exchange_stop"),
                self._json(row.get("entry_json")),
                self._json(row.get("entry_snapshot")),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)

    def insert_recovered_closed(self, conn: sqlite3.Connection, row: dict[str, Any]) -> int | None:
        oid = str(row.get("entry_order_id") or "")
        if oid:
            existing = conn.execute(
                "SELECT id, status FROM nb2_trades WHERE entry_order_id=? LIMIT 1",
                (oid,),
            ).fetchone()
            if existing:
                if str(existing["status"] or "") == "closed":
                    return int(existing["id"])
                return None
        stop = float(row.get("stop_price") or row.get("entry_price") or 0)
        cur = conn.execute(
            """
            INSERT INTO nb2_trades(
                symbol, side, status, opened_at, closed_at, entry_price, exit_price,
                qty, margin, leverage, stop_price, best_price, worst_price,
                max_roe, min_roe, entry_order_id, pnl_usd, roe_pct, exit_reason,
                entry_json, entry_snapshot
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                row["symbol"],
                row["side"],
                "closed",
                row["opened_at"],
                row.get("closed_at"),
                row["entry_price"],
                row.get("exit_price"),
                row.get("qty"),
                row.get("margin"),
                row.get("leverage", config.em6_bybit_leverage()),
                stop,
                row.get("best_price") or row["entry_price"],
                row.get("worst_price") or row["entry_price"],
                row.get("max_roe"),
                row.get("min_roe"),
                oid or None,
                row.get("pnl_usd"),
                row.get("roe_pct"),
                row.get("exit_reason") or "orphan_recovered",
                self._json(row.get("entry_json")),
                self._json(row.get("entry_snapshot") or {}),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)

    def update_open(self, conn: sqlite3.Connection, trade_id: int, fields: dict[str, Any]) -> None:
        allowed = {
            "stop_price",
            "best_price",
            "worst_price",
            "max_roe",
            "min_roe",
            "last_exchange_stop",
            "margin",
            "entry_price",
            "qty",
            "opened_at",
            "entry_json",
            "entry_snapshot",
        }
        parts: list[str] = []
        vals: list[Any] = []
        for k, v in fields.items():
            if k not in allowed:
                continue
            parts.append(f"{k}=?")
            if k in ("entry_json", "entry_snapshot") and isinstance(v, dict):
                vals.append(self._json(v))
            else:
                vals.append(v)
        if not parts:
            return
        vals.append(trade_id)
        conn.execute(f"UPDATE nb2_trades SET {', '.join(parts)} WHERE id=?", vals)
        conn.commit()

    def close_trade(self, conn: sqlite3.Connection, trade_id: int, fields: dict[str, Any]) -> None:
        conn.execute(
            """
            UPDATE nb2_trades SET
                status='closed', closed_at=?, exit_price=?, exit_reason=?,
                pnl_usd=?, roe_pct=?, max_roe=?, min_roe=?, stop_price=?,
                best_price=?, worst_price=?
            WHERE id=?
            """,
            (
                fields.get("closed_at"),
                fields.get("exit_price"),
                fields.get("exit_reason"),
                fields.get("pnl_usd"),
                fields.get("roe_pct"),
                fields.get("max_roe"),
                fields.get("min_roe"),
                fields.get("stop_price"),
                fields.get("best_price"),
                fields.get("worst_price"),
                trade_id,
            ),
        )
        conn.commit()

    def all_open(self, conn: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM nb2_trades WHERE status='open' ORDER BY opened_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def open_by_symbol(self, conn: sqlite3.Connection, symbol: str) -> dict[str, Any] | None:
        row = conn.execute(
            "SELECT * FROM nb2_trades WHERE status='open' AND symbol=? ORDER BY id DESC LIMIT 1",
            (symbol,),
        ).fetchone()
        return dict(row) if row else None

    def list_trades(
        self, conn: sqlite3.Connection, status: str | None, limit: int
    ) -> list[dict[str, Any]]:
        if status:
            rows = conn.execute(
                f"SELECT * FROM nb2_trades WHERE status=? ORDER BY opened_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM nb2_trades ORDER BY opened_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]