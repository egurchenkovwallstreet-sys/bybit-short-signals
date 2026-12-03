#!/usr/bin/env python3
"""Сводка closed PnL с Bybit Demo за окно (по умолчанию 25 ч)."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.history import (
    filter_exchange_closed_rows,
    resolve_stats_since_ms,
)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--hours", type=float, default=25.0)
    p.add_argument("--limit", type=int, default=500)
    args = p.parse_args()
    b = Em6BybitBroker()
    if not b.configured():
        print("broker not configured")
        return 1
    start = int(time.time() * 1000) - int(args.hours * 3600 * 1000)
    since = resolve_stats_since_ms()
    raw = b.list_recent_closed_pnl(start_ms=start, limit=args.limit)
    strat = filter_exchange_closed_rows(raw, max(since, start))
    all_flt = filter_exchange_closed_rows(raw, start)
    wins = sum(1 for r in strat if float(r.get("pnl_usd") or 0) > 0)
    pnl = sum(float(r.get("pnl_usd") or 0) for r in strat)
    print(f"window_hours={args.hours} start_ms={start}")
    print(f"stats_since_ms={since}")
    print(f"exchange_raw={len(raw)} strategy_filtered={len(strat)} win={wins}")
    print(f"realized_pnl_usd={round(pnl, 2)}")
    print("--- top 15 ---")
    for r in strat[:15]:
        print(
            r.get("symbol"),
            r.get("side"),
            r.get("pnl_usd"),
            r.get("closed_at"),
            r.get("margin"),
        )
    if len(all_flt) != len(strat):
        pnl2 = sum(float(r.get("pnl_usd") or 0) for r in all_flt)
        print(f"(since_window_only filtered={len(all_flt)} pnl={round(pnl2,2)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())