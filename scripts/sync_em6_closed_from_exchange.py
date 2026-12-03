#!/usr/bin/env python3
"""Один раз: подтянуть PnL с Bybit для строк журнала с trailing_stop_await_exchange."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.closed_sync import _needs_exchange_sync, sync_pending_closed_pnl
from signal_engine.live.em6_bybit.store import Em6BybitStore


def main() -> None:
    store = Em6BybitStore()
    conn = store.open()
    try:
        before = sum(
            1
            for r in store.list_trades(conn, "closed", 500)
            if _needs_exchange_sync(r)
        )
        n = sync_pending_closed_pnl(Em6BybitBroker(), store, conn, limit=500)
        after = sum(
            1
            for r in store.list_trades(conn, "closed", 500)
            if _needs_exchange_sync(r)
        )
        print("pending_before", before, "updated", n, "pending_after", after)
    finally:
        conn.close()


if __name__ == "__main__":
    main()