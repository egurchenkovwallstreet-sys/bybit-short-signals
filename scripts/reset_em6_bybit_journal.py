#!/usr/bin/env python3
"""Очистить журнал и статистику EMA6/NW Bybit Demo (только локальные таблицы)."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.history import invalidate_closed_cache
from signal_engine.live.em6_bybit.store import Em6BybitStore


def main() -> None:
    path = Path(config.PAPER_SQLITE_PATH)
    if not path.is_file():
        print("no db", path)
        return
    store = Em6BybitStore()
    conn = store.open()
    baseline: float | None = None
    try:
        broker = Em6BybitBroker()
        if broker.configured():
            w = broker.wallet_usdt()
            baseline = float(
                w.get("wallet_balance_usdt") or w.get("equity") or 0
            )
    except Exception:
        pass
    try:
        conn.execute("DELETE FROM em6_bybit_trade_stats")
        conn.execute("DELETE FROM em6_bybit_trades")
        since = store.record_stats_reset(
            conn, wallet_baseline_usd=baseline
        )
        print(
            "cleared em6_bybit_trades + stats; stats_reset_ms",
            since,
            "baseline",
            baseline,
        )
    finally:
        conn.close()
    invalidate_closed_cache()


if __name__ == "__main__":
    main()