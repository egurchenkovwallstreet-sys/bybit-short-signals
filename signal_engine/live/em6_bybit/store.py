"""Журнал live em6 Bybit Demo."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS em6_bybit_trades (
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
    exit_json TEXT,
    entry_json TEXT
);
CREATE INDEX IF NOT EXISTS em6_bybit_trades_status ON em6_bybit_trades(status);
CREATE INDEX IF NOT EXISTS em6_bybit_trades_symbol ON em6_bybit_trades(symbol);

CREATE TABLE IF NOT EXISTS em6_bybit_trade_stats (
    trade_id INTEGER PRIMARY KEY,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    opened_at INTEGER NOT NULL,
    closed_at INTEGER,
    entry_mode TEXT,
    signal_bar_ts INTEGER,
    nw_cross TEXT,
    entry_json TEXT,
    exit_json TEXT,
    pnl_usd REAL,
    roe_pct REAL,
    max_roe REAL,
    min_roe REAL,
    duration_ms INTEGER,
    FOREIGN KEY (trade_id) REFERENCES em6_bybit_trades(id)
);
CREATE INDEX IF NOT EXISTS em6_bybit_trade_stats_closed ON em6_bybit_trade_stats(closed_at);

CREATE TABLE IF NOT EXISTS em6_bybit_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS em6_bybit_entry_research (
    trade_id INTEGER PRIMARY KEY,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    opened_at INTEGER NOT NULL,
    captured_at INTEGER NOT NULL,
    entry_arrow_bar_ts INTEGER,
    entry_arrow_close_ms INTEGER,
    ms_after_arrow_close INTEGER,
    stoch_json TEXT NOT NULL,
    arrows_json TEXT NOT NULL,
    context_json TEXT,
    entry_json TEXT,
    FOREIGN KEY (trade_id) REFERENCES em6_bybit_trades(id)
);
CREATE INDEX IF NOT EXISTS em6_bybit_entry_research_opened
    ON em6_bybit_entry_research(opened_at);
"""


class Em6BybitStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config.PAPER_SQLITE_PATH

    def open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(em6_bybit_trades)")}
        if "profit_lock_armed" not in cols:
            conn.execute(
                "ALTER TABLE em6_bybit_trades ADD COLUMN profit_lock_armed INTEGER NOT NULL DEFAULT 0"
            )
            conn.commit()
        cols = {r[1] for r in conn.execute("PRAGMA table_info(em6_bybit_trades)")}
        if "locked_stop_roe" not in cols:
            conn.execute(
                "ALTER TABLE em6_bybit_trades ADD COLUMN locked_stop_roe REAL NOT NULL DEFAULT -1000"
            )
            conn.commit()
        cols = {r[1] for r in conn.execute("PRAGMA table_info(em6_bybit_trades)")}
        if "trail_ladder_step" not in cols:
            conn.execute(
                "ALTER TABLE em6_bybit_trades ADD COLUMN trail_ladder_step INTEGER NOT NULL DEFAULT 0"
            )
            conn.commit()
        cols = {r[1] for r in conn.execute("PRAGMA table_info(em6_bybit_trades)")}
        if "entry_json" not in cols:
            conn.execute("ALTER TABLE em6_bybit_trades ADD COLUMN entry_json TEXT")
            conn.commit()
        from signal_engine.live.em6_bybit.nb2_store import ensure_nb2_tables
        from signal_engine.live.em6_bybit.nb3_store import ensure_nb3_tables

        ensure_nb2_tables(conn)
        ensure_nb3_tables(conn)
        er_cols = {
            r[1] for r in conn.execute("PRAGMA table_info(em6_bybit_entry_research)")
        }
        if er_cols and "context_json" not in er_cols:
            conn.execute(
                "ALTER TABLE em6_bybit_entry_research ADD COLUMN context_json TEXT"
            )
            conn.commit()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS em6_bybit_entry_research (
                trade_id INTEGER PRIMARY KEY,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                opened_at INTEGER NOT NULL,
                captured_at INTEGER NOT NULL,
                entry_arrow_bar_ts INTEGER,
                entry_arrow_close_ms INTEGER,
                ms_after_arrow_close INTEGER,
                stoch_json TEXT NOT NULL,
                arrows_json TEXT NOT NULL,
                context_json TEXT,
                entry_json TEXT
            );
            CREATE INDEX IF NOT EXISTS em6_bybit_entry_research_opened
                ON em6_bybit_entry_research(opened_at);
            CREATE TABLE IF NOT EXISTS em6_bybit_trade_stats (
                trade_id INTEGER PRIMARY KEY,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                opened_at INTEGER NOT NULL,
                closed_at INTEGER,
                entry_mode TEXT,
                signal_bar_ts INTEGER,
                nw_cross TEXT,
                entry_json TEXT,
                exit_json TEXT,
                pnl_usd REAL,
                roe_pct REAL,
                max_roe REAL,
                min_roe REAL,
                duration_ms INTEGER
            );
            CREATE INDEX IF NOT EXISTS em6_bybit_trade_stats_closed ON em6_bybit_trade_stats(closed_at);
            """
        )
        return conn

    def supersede_open_rows(
        self,
        conn: sqlite3.Connection,
        symbol: str,
        *,
        closed_at_ms: int,
        reason: str = "superseded",
    ) -> int:
        """Закрыть в журнале старые open по символу (одна открытая сделка)."""
        now = int(closed_at_ms)
        stale = conn.execute(
            """
            SELECT id, entry_price, opened_at FROM em6_bybit_trades
            WHERE status='open' AND symbol=?
            """,
            (symbol,),
        ).fetchall()
        n = 0
        for r in stale:
            tid = int(r[0])
            conn.execute(
                """
                UPDATE em6_bybit_trades SET
                    status='closed', closed_at=?, exit_price=?, exit_reason=?,
                    exit_json=?
                WHERE id=?
                """,
                (
                    now,
                    float(r[1] or 0),
                    reason,
                    json.dumps({"superseded": True}, ensure_ascii=False),
                    tid,
                ),
            )
            conn.execute(
                "UPDATE em6_bybit_trade_stats SET closed_at=? WHERE trade_id=?",
                (now, tid),
            )
            n += 1
        if n:
            conn.commit()
        return n

    def insert_open(self, conn: sqlite3.Connection, row: dict[str, Any]) -> int:
        self.supersede_open_rows(
            conn,
            str(row["symbol"]),
            closed_at_ms=int(row.get("opened_at") or 0),
        )
        cur = conn.execute(
            """
            INSERT INTO em6_bybit_trades(
                symbol, side, status, opened_at, entry_price, qty, margin, leverage,
                stop_price, best_price, worst_price, max_roe, min_roe, entry_order_id,
                last_exchange_stop, entry_json
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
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
                json.dumps(row.get("entry_json") or {}, ensure_ascii=False),
            ),
        )
        conn.commit()
        tid = int(cur.lastrowid)
        self._upsert_stats_open(conn, tid, row)
        return tid

    def entry_json_by_order_link(
        self, conn: sqlite3.Connection, entry_order_id: str
    ) -> dict[str, Any] | None:
        """Любой сохранённый entry_json по orderLinkId (журнал / research)."""
        from signal_engine.live.em6_bybit.entry_snapshot import (
            journal_has_required_nb1_snapshot,
            parse_entry_json_field,
        )

        oid = str(entry_order_id or "").strip()
        if not oid:
            return None
        row = conn.execute(
            """
            SELECT entry_json FROM em6_bybit_entry_research er
            INNER JOIN em6_bybit_trades t ON t.id = er.trade_id
            WHERE t.entry_order_id=? ORDER BY er.captured_at DESC LIMIT 1
            """,
            (oid,),
        ).fetchone()
        if row and row[0]:
            ej = parse_entry_json_field(row[0])
            if journal_has_required_nb1_snapshot(ej):
                return ej
        for row in conn.execute(
            """
            SELECT entry_json FROM em6_bybit_trades
            WHERE entry_order_id=? ORDER BY id DESC LIMIT 5
            """,
            (oid,),
        ).fetchall():
            ej = parse_entry_json_field(row[0])
            if journal_has_required_nb1_snapshot(ej):
                return ej
        return None

    def entry_json_for_orphan_recovery(
        self,
        conn: sqlite3.Connection,
        *,
        symbol: str,
        entry_order_id: str,
        opened_at_ms: int,
    ) -> dict[str, Any] | None:
        """Восстановить снимок входа для orphan_recovered из журнала / stats / research."""
        from signal_engine.live.em6_bybit.entry_snapshot import (
            has_nb1_entry_snapshot,
            journal_has_required_nb1_snapshot,
            parse_entry_json_field,
        )

        oid = str(entry_order_id or "").strip()
        if oid:
            by_link = self.entry_json_by_order_link(conn, oid)
            if by_link:
                return by_link
            for row in conn.execute(
                """
                SELECT entry_json FROM em6_bybit_trades
                WHERE entry_order_id=? ORDER BY id DESC LIMIT 3
                """,
                (oid,),
            ).fetchall():
                ej = parse_entry_json_field(row[0])
                if journal_has_required_nb1_snapshot(ej) or has_nb1_entry_snapshot(ej):
                    return ej
            row = conn.execute(
                """
                SELECT ts.entry_json FROM em6_bybit_trade_stats ts
                INNER JOIN em6_bybit_trades t ON t.id = ts.trade_id
                WHERE t.entry_order_id=? ORDER BY t.id DESC LIMIT 1
                """,
                (oid,),
            ).fetchone()
            if row:
                ej = parse_entry_json_field(row[0])
                if journal_has_required_nb1_snapshot(ej) or has_nb1_entry_snapshot(ej):
                    return ej

        sym = str(symbol or "").strip()
        oa = int(opened_at_ms or 0)
        if sym and oa > 0:
            row = conn.execute(
                """
                SELECT entry_json FROM em6_bybit_entry_research
                WHERE symbol=? AND ABS(opened_at - ?) <= 120000
                ORDER BY ABS(opened_at - ?) ASC LIMIT 1
                """,
                (sym, oa, oa),
            ).fetchone()
            if row:
                ej = parse_entry_json_field(row[0])
                if has_nb1_entry_snapshot(ej):
                    return ej
            row = conn.execute(
                """
                SELECT entry_json FROM em6_bybit_trades
                WHERE symbol=? AND ABS(opened_at - ?) <= 180000
                  AND entry_json LIKE '%stoch_d%'
                ORDER BY ABS(opened_at - ?) ASC LIMIT 1
                """,
                (sym, oa, oa),
            ).fetchone()
            if row:
                ej = parse_entry_json_field(row[0])
                if has_nb1_entry_snapshot(ej):
                    return ej
        return None

    def insert_recovered_closed(self, conn: sqlite3.Connection, row: dict[str, Any]) -> int | None:
        """Закрыта на бирже (e6b-), открытие не попало в журнал (SQLite в воркере)."""
        oid = str(row.get("entry_order_id") or "")
        if oid:
            existing = conn.execute(
                "SELECT id, status FROM em6_bybit_trades WHERE entry_order_id=? LIMIT 1",
                (oid,),
            ).fetchone()
            if existing:
                if str(existing["status"] or "") == "closed":
                    return int(existing["id"])
                return None
        exit_json = row.get("exit_json") or {"sync": "orphan_recovered"}
        cur = conn.execute(
            """
            INSERT INTO em6_bybit_trades(
                symbol, side, status, opened_at, closed_at, entry_price, exit_price,
                qty, margin, leverage, stop_price, best_price, worst_price,
                max_roe, min_roe, entry_order_id, pnl_usd, roe_pct, exit_reason,
                entry_json, exit_json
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
                row.get("stop_price"),
                row.get("best_price"),
                row.get("worst_price"),
                row.get("max_roe"),
                row.get("min_roe"),
                oid or None,
                row.get("pnl_usd"),
                row.get("roe_pct"),
                row.get("exit_reason") or "orphan_recovered",
                json.dumps(row.get("entry_json") or {}, ensure_ascii=False),
                json.dumps(exit_json, ensure_ascii=False),
            ),
        )
        conn.commit()
        tid = int(cur.lastrowid)
        self._upsert_stats_open(conn, tid, row)
        self._finalize_stats(
            conn,
            tid,
            {
                "closed_at": row.get("closed_at"),
                "exit_price": row.get("exit_price"),
                "exit_reason": row.get("exit_reason") or "orphan_recovered",
                "pnl_usd": row.get("pnl_usd"),
                "roe_pct": row.get("roe_pct"),
                "max_roe": row.get("max_roe"),
                "min_roe": row.get("min_roe"),
                "stop_price": row.get("stop_price"),
                "best_price": row.get("best_price"),
                "worst_price": row.get("worst_price"),
                "exit_json": exit_json,
            },
        )
        return tid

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
            "profit_lock_armed",
            "locked_stop_roe",
            "trail_ladder_step",
            "entry_json",
        }
        parts = []
        vals: list[Any] = []
        for k, v in fields.items():
            if k in allowed:
                parts.append(f"{k}=?")
                if k == "entry_json" and isinstance(v, dict):
                    vals.append(json.dumps(v, ensure_ascii=False))
                else:
                    vals.append(v)
        if not parts:
            return
        vals.append(trade_id)
        conn.execute(f"UPDATE em6_bybit_trades SET {', '.join(parts)} WHERE id=?", vals)
        conn.commit()

    def latest_phantom_close(
        self, conn: sqlite3.Connection, symbol: str
    ) -> dict[str, Any] | None:
        """Журнал закрыт ошибочно (позиция на бирже могла остаться)."""
        row = conn.execute(
            """
            SELECT * FROM em6_bybit_trades
            WHERE status='closed' AND symbol=?
              AND exit_reason LIKE 'orphan_recovered%'
            ORDER BY closed_at DESC
            LIMIT 1
            """,
            (symbol,),
        ).fetchone()
        return dict(row) if row else None

    def delete_closed_trade(self, conn: sqlite3.Connection, trade_id: int) -> None:
        conn.execute("DELETE FROM em6_bybit_trade_stats WHERE trade_id=?", (int(trade_id),))
        conn.execute("DELETE FROM em6_bybit_trades WHERE id=?", (int(trade_id),))
        conn.commit()

    def reopen_from_exchange(
        self,
        conn: sqlite3.Connection,
        trade_id: int,
        *,
        pos: dict[str, Any],
        stop_price: float,
    ) -> None:
        side = str(pos["side"])
        entry = float(pos["avg_price"])
        qty = float(pos["size"])
        lev = int(pos.get("leverage") or config.em6_bybit_leverage())
        margin = qty * entry / lev if lev else 0.0
        conn.execute(
            """
            UPDATE em6_bybit_trades SET
                status='open',
                closed_at=NULL,
                exit_price=NULL,
                exit_reason=NULL,
                exit_json=NULL,
                pnl_usd=NULL,
                roe_pct=NULL,
                side=?, entry_price=?, qty=?, margin=?, leverage=?,
                stop_price=?
            WHERE id=?
            """,
            (side, entry, qty, margin, lev, stop_price, trade_id),
        )
        conn.execute(
            """
            UPDATE em6_bybit_trade_stats SET
                closed_at=NULL, exit_json=NULL, pnl_usd=NULL, roe_pct=NULL,
                duration_ms=NULL
            WHERE trade_id=?
            """,
            (trade_id,),
        )
        conn.commit()

    def close_trade(self, conn: sqlite3.Connection, trade_id: int, fields: dict[str, Any]) -> None:
        conn.execute(
            """
            UPDATE em6_bybit_trades SET
                status='closed', closed_at=?, exit_price=?, exit_reason=?,
                pnl_usd=?, roe_pct=?, max_roe=?, min_roe=?, stop_price=?,
                best_price=?, worst_price=?, exit_json=?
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
                json.dumps(fields.get("exit_json") or {}, ensure_ascii=False),
                trade_id,
            ),
        )
        conn.commit()
        self._finalize_stats(conn, trade_id, fields)

    def _upsert_stats_open(self, conn: sqlite3.Connection, trade_id: int, row: dict[str, Any]) -> None:
        ej = row.get("entry_json") or {}
        if isinstance(ej, str):
            ej = json.loads(ej) if ej else {}
        mode = ej.get("entry_mode")
        if not mode:
            if config.em6_bybit_use_nw_smoother():
                mode = "nw_smoother"
            elif config.em6_bybit_use_nw_entry():
                mode = "nw_envelope"
        order_id = str(row.get("entry_order_id") or "")
        if order_id.startswith("e6b-") and not ej.get("entry_mode"):
            ej = {**ej, "entry_mode": mode or config.EM6_BYBIT_ENTRY_MODE}
        conn.execute(
            """
            INSERT INTO em6_bybit_trade_stats(
                trade_id, symbol, side, opened_at, entry_mode, signal_bar_ts,
                nw_cross, entry_json
            ) VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(trade_id) DO UPDATE SET
                entry_json=excluded.entry_json,
                entry_mode=excluded.entry_mode,
                signal_bar_ts=excluded.signal_bar_ts,
                nw_cross=excluded.nw_cross
            """,
            (
                trade_id,
                row["symbol"],
                row["side"],
                row["opened_at"],
                mode,
                ej.get("signal_bar_ts"),
                ej.get("cross"),
                json.dumps(ej, ensure_ascii=False),
            ),
        )
        conn.commit()

    def _finalize_stats(self, conn: sqlite3.Connection, trade_id: int, fields: dict[str, Any]) -> None:
        closed_at = fields.get("closed_at")
        duration = None
        row = conn.execute(
            "SELECT opened_at FROM em6_bybit_trade_stats WHERE trade_id=?", (trade_id,)
        ).fetchone()
        if row and closed_at:
            duration = int(closed_at) - int(row["opened_at"])
        conn.execute(
            """
            UPDATE em6_bybit_trade_stats SET
                closed_at=?, exit_json=?, pnl_usd=?, roe_pct=?, max_roe=?, min_roe=?, duration_ms=?
            WHERE trade_id=?
            """,
            (
                closed_at,
                json.dumps(fields.get("exit_json") or {}, ensure_ascii=False),
                fields.get("pnl_usd"),
                fields.get("roe_pct"),
                fields.get("max_roe"),
                fields.get("min_roe"),
                duration,
                trade_id,
            ),
        )
        conn.commit()

    def list_trades(
        self,
        conn: sqlite3.Connection,
        status: str | None,
        limit: int = 500,
        *,
        closed_since_ms: int | None = None,
    ) -> list[dict[str, Any]]:
        if status:
            order = (
                "closed_at DESC, opened_at DESC"
                if status == "closed"
                else "opened_at DESC"
            )
            if status == "closed" and closed_since_ms is not None:
                rows = conn.execute(
                    f"""
                    SELECT * FROM em6_bybit_trades
                    WHERE status=? AND COALESCE(closed_at, 0) >= ?
                    ORDER BY {order} LIMIT ?
                    """,
                    (status, int(closed_since_ms), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    f"""
                    SELECT * FROM em6_bybit_trades WHERE status=? ORDER BY {order} LIMIT ?
                    """,
                    (status, limit),
                ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM em6_bybit_trades ORDER BY opened_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def open_by_symbol(self, conn: sqlite3.Connection, symbol: str) -> dict[str, Any] | None:
        row = conn.execute(
            """
            SELECT * FROM em6_bybit_trades
            WHERE status='open' AND symbol=?
            ORDER BY opened_at DESC LIMIT 1
            """,
            (symbol,),
        ).fetchone()
        return dict(row) if row else None

    def all_open(self, conn: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM em6_bybit_trades WHERE status='open' ORDER BY opened_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def drop_collateral_open_rows(self, conn: sqlite3.Connection) -> int:
        """Удалить из журнала открытые, не открытые ботом (не e6b-)."""
        rows = conn.execute(
            """
            SELECT id FROM em6_bybit_trades
            WHERE status='open'
              AND COALESCE(entry_order_id, '') NOT LIKE 'e6b-%'
            """
        ).fetchall()
        n = 0
        for (tid,) in rows:
            conn.execute("DELETE FROM em6_bybit_trade_stats WHERE trade_id=?", (int(tid),))
            conn.execute("DELETE FROM em6_bybit_trades WHERE id=?", (int(tid),))
            n += 1
        if n:
            conn.commit()
        return n

    def record_stats_reset(
        self,
        conn: sqlite3.Connection,
        *,
        reset_ms: int | None = None,
        wallet_baseline_usd: float | None = None,
    ) -> int:
        """Зафиксировать момент обнуления статистики (деплой/reset скрипт)."""
        import time

        t = int(reset_ms if reset_ms is not None else time.time() * 1000)
        self.set_meta(conn, "stats_reset_ms", str(t))
        self.set_meta(conn, "stats_since_ms", str(t))
        if wallet_baseline_usd is not None and wallet_baseline_usd > 0:
            self.set_meta(
                conn, "wallet_baseline_usdt", f"{float(wallet_baseline_usd):.4f}"
            )
        conn.commit()
        return t

    def purge_closed_journal(
        self,
        conn: sqlite3.Connection,
        *,
        wallet_baseline_usd: float | None = None,
    ) -> tuple[int, int]:
        """Удалить закрытые сделки и статистику EM6 (demo журнал)."""
        n_stats = conn.execute("DELETE FROM em6_bybit_trade_stats").rowcount
        n_trades = conn.execute(
            "DELETE FROM em6_bybit_trades WHERE status='closed'"
        ).rowcount
        self.record_stats_reset(conn, wallet_baseline_usd=wallet_baseline_usd)
        return n_trades, n_stats

    def purge_all_journal(
        self,
        conn: sqlite3.Connection,
        *,
        wallet_baseline_usd: float | None = None,
    ) -> tuple[int, int]:
        """Удалить все сделки NB1 (open+closed) и stats. entry_research не трогаем."""
        n_stats = conn.execute("DELETE FROM em6_bybit_trade_stats").rowcount
        n_trades = conn.execute("DELETE FROM em6_bybit_trades").rowcount
        self.record_stats_reset(conn, wallet_baseline_usd=wallet_baseline_usd)
        return n_trades, n_stats

    def get_meta(self, conn: sqlite3.Connection, key: str) -> str | None:
        row = conn.execute(
            "SELECT value FROM em6_bybit_meta WHERE key=?", (key,)
        ).fetchone()
        return str(row[0]) if row else None

    def set_meta(self, conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute(
            """
            INSERT INTO em6_bybit_meta (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """,
            (key, value),
        )

    def ensure_stats_since_ms(self, conn: sqlite3.Connection) -> int:
        """Граница «новой» статистики: stats_reset_ms, meta, env или мин. open e6b-."""
        reset = self.get_meta(conn, "stats_reset_ms")
        if reset:
            return int(reset)
        if self.get_meta(conn, "stats_since_ms"):
            return int(self.get_meta(conn, "stats_since_ms") or 0)
        env = config.em6_bybit_stats_since_ms_env()
        if env > 0:
            self.set_meta(conn, "stats_since_ms", str(env))
            conn.commit()
            return env
        rows = conn.execute(
            """
            SELECT opened_at FROM em6_bybit_trades
            WHERE status='open'
              AND COALESCE(entry_order_id, '') LIKE 'e6b-%'
            ORDER BY opened_at ASC LIMIT 500
            """
        ).fetchall()
        if rows:
            since = int(rows[0][0]) - 60_000
            self.set_meta(conn, "stats_since_ms", str(since))
            conn.commit()
            return since
        import time

        # Не «сейчас» — иначе отрежет все закрытия с биржи после purge журнала.
        hours = max(25, config.em6_bybit_closed_retention_hours())
        since = int(time.time() * 1000) - hours * 3_600_000
        self.set_meta(conn, "stats_since_ms", str(since))
        conn.commit()
        return since

    def purge_closed_older_than(
        self, conn: sqlite3.Connection, before_ms: int
    ) -> tuple[int, int]:
        """Удалить закрытые сделки (и stats) с closed_at строго раньше before_ms."""
        cut = int(before_ms)
        ids = [
            int(r[0])
            for r in conn.execute(
                """
                SELECT id FROM em6_bybit_trades
                WHERE status='closed' AND COALESCE(closed_at, 0) > 0
                  AND closed_at < ?
                """,
                (cut,),
            ).fetchall()
        ]
        if not ids:
            conn.commit()
            return 0, 0
        ph = ",".join("?" * len(ids))
        n_stats = conn.execute(
            f"DELETE FROM em6_bybit_trade_stats WHERE trade_id IN ({ph})", ids
        ).rowcount
        n_trades = conn.execute(
            f"DELETE FROM em6_bybit_trades WHERE id IN ({ph})", ids
        ).rowcount
        conn.commit()
        return n_trades, n_stats

    def insert_entry_research(
        self, conn: sqlite3.Connection, trade_id: int, row: dict[str, Any]
    ) -> None:
        conn.execute(
            """
            INSERT INTO em6_bybit_entry_research(
                trade_id, symbol, side, opened_at, captured_at,
                entry_arrow_bar_ts, entry_arrow_close_ms, ms_after_arrow_close,
                stoch_json, arrows_json, context_json, entry_json
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(trade_id) DO UPDATE SET
                captured_at=excluded.captured_at,
                entry_arrow_bar_ts=excluded.entry_arrow_bar_ts,
                entry_arrow_close_ms=excluded.entry_arrow_close_ms,
                ms_after_arrow_close=excluded.ms_after_arrow_close,
                stoch_json=excluded.stoch_json,
                arrows_json=excluded.arrows_json,
                context_json=excluded.context_json,
                entry_json=excluded.entry_json
            """,
            (
                trade_id,
                row["symbol"],
                row["side"],
                row["opened_at"],
                row["captured_at"],
                row.get("entry_arrow_bar_ts"),
                row.get("entry_arrow_close_ms"),
                row.get("ms_after_arrow_close"),
                json.dumps(row.get("stoch_by_tf") or {}, ensure_ascii=False),
                json.dumps(row.get("arrows_by_tf") or {}, ensure_ascii=False),
                json.dumps(row.get("context_json") or {}, ensure_ascii=False),
                json.dumps(row.get("entry_json") or {}, ensure_ascii=False),
            ),
        )
        conn.commit()

    def list_entry_research(
        self, conn: sqlite3.Connection, *, limit: int = 5000
    ) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT * FROM em6_bybit_entry_research
            ORDER BY opened_at DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            for key in ("stoch_json", "arrows_json", "context_json", "entry_json"):
                raw = d.get(key)
                if isinstance(raw, str) and raw:
                    try:
                        d[key] = json.loads(raw)
                    except json.JSONDecodeError:
                        pass
            out.append(d)
        return out

    def list_stats(
        self, conn: sqlite3.Connection, *, limit: int = 5000
    ) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT * FROM em6_bybit_trade_stats
            ORDER BY COALESCE(closed_at, opened_at) DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
