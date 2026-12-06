#!/usr/bin/env python3
"""Удалить зависшие status=open в em6_bybit_trades (биржа пуста)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.store import Em6BybitStore


def main() -> int:
    broker = Em6BybitBroker()
    if broker.configured():
        try:
            positions = broker.linear_positions() or []
            live = [
                p
                for p in positions
                if float(p.get("size") or p.get("qty") or 0) > 0
            ]
            if live:
                syms = ", ".join(str(p.get("symbol")) for p in live)
                print("refuse: exchange still has positions:", syms)
                return 1
        except Exception as exc:
            print("warn: could not verify exchange:", exc)

    store = Em6BybitStore()
    conn = store.open()
    try:
        rows = conn.execute(
            """
            SELECT id, symbol, entry_order_id, opened_at
            FROM em6_bybit_trades WHERE status='open'
            ORDER BY id
            """
        ).fetchall()
        if not rows:
            print("no open journal rows")
            return 0
        for tid, sym, oid, opened in rows:
            store.delete_closed_trade(conn, int(tid))
            print("deleted", tid, sym, oid, opened)
        print("purged", len(rows), "open rows")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())