#!/usr/bin/env python3
"""Обнулить статистику NB1 на UI: stats_reset_ms + baseline, журнал в SQLite не удаляем."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.history import (
    filter_nb1_closed_for_stats,
    invalidate_closed_cache,
    journal_closed_rows,
    resolve_stats_since_ms,
)
from signal_engine.live.em6_bybit.nb2_stats import record_nb2_stats_reset
from signal_engine.live.em6_bybit.nb3_stats import record_nb3_stats_reset
from signal_engine.live.em6_bybit.store import Em6BybitStore


def main() -> int:
    reset_ms = int(time.time() * 1000)
    baseline: float | None = None
    try:
        broker = Em6BybitBroker()
        if broker.configured():
            w = broker.wallet_usdt()
            baseline = float(
                w.get("wallet_balance_usdt") or w.get("equity") or 0
            )
            if baseline <= 0:
                baseline = None
    except Exception:
        pass

    store = Em6BybitStore()
    conn = store.open()
    try:
        n_closed_db = conn.execute(
            "SELECT COUNT(*) FROM em6_bybit_trades WHERE status='closed'"
        ).fetchone()[0]
        n_open_db = conn.execute(
            "SELECT COUNT(*) FROM em6_bybit_trades WHERE status='open'"
        ).fetchone()[0]
        since = store.record_stats_reset(
            conn, reset_ms=reset_ms, wallet_baseline_usd=baseline
        )
        record_nb2_stats_reset(conn, since)
        record_nb3_stats_reset(conn, since)
    finally:
        conn.close()

    invalidate_closed_cache()
    visible = filter_nb1_closed_for_stats(journal_closed_rows(limit=500))
    since_after = resolve_stats_since_ms()

    print(
        "stats_reset_ok",
        f"stats_reset_ms={since_after}",
        f"baseline_usd={baseline}",
        f"closed_in_db={n_closed_db}",
        f"open_in_db={n_open_db}",
        f"closed_visible_ui={len(visible)}",
        sep="\n",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())