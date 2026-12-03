#!/usr/bin/env python3
"""Статистика по последним N закрытым (журнал NW + Bybit)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.live.em6_bybit.broker import Em6BybitBroker
import sqlite3

import config
from signal_engine.live.em6_bybit.history import (
    invalidate_closed_cache,
    load_closed_for_dashboard,
    resolve_stats_since_ms,
    resolve_wallet_baseline_usd,
    summary_from_closed,
    _journal_row_is_current_strategy,
    normalize_journal_closed,
)
from signal_engine.live.em6_bybit.store import Em6BybitStore


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("-n", type=int, default=112)
    p.add_argument(
        "--all-journal",
        action="store_true",
        help="последние N из журнала без фильтра stats_since",
    )
    args = p.parse_args()
    invalidate_closed_cache()
    br = Em6BybitBroker()
    if args.all_journal:
        since = resolve_stats_since_ms()
        store = Em6BybitStore()
        conn = store.open()
        raw = store.list_trades(conn, "closed", 500)
        conn.close()
        rows = []
        for r in raw:
            d = dict(r)
            if not _journal_row_is_current_strategy(d, 0 if args.all_journal else since):
                if not args.all_journal:
                    continue
                ej = str(d.get("entry_json") or "")
                if "nw_smoother" not in ej and not str(
                    d.get("entry_order_id") or ""
                ).startswith("e6b-"):
                    continue
            rows.append(normalize_journal_closed(d))
        rows.sort(key=lambda x: int(x.get("closed_at") or 0), reverse=True)
        rows = rows[: args.n]
    else:
        rows = load_closed_for_dashboard(br, limit=max(args.n, 500))
        rows = rows[: args.n]
    s = summary_from_closed(rows)
    wins = sum(1 for r in rows if float(r.get("pnl_usd") or 0) > 0)
    losses = sum(1 for r in rows if float(r.get("pnl_usd") or 0) < 0)
    gross_win = sum(float(r["pnl_usd"]) for r in rows if float(r.get("pnl_usd") or 0) > 0)
    gross_loss = sum(-float(r["pnl_usd"]) for r in rows if float(r.get("pnl_usd") or 0) < 0)
    baseline = resolve_wallet_baseline_usd()
    since = resolve_stats_since_ms()
    eq = 0.0
    if br.configured():
        w = br.wallet_usdt()
        eq = float(w.get("equity") or 0)
    print("n", len(rows), "stats_since_ms", since, "baseline", baseline)
    print("closed", s["closed_trades"], "wins", wins, "losses", losses)
    print("win_rate", s["win_rate"], "total_pnl", s["total_pnl_closed"])
    print("profit_factor", s["profit_factor"], "pf_inf", s.get("profit_factor_infinite"))
    print("gross_win", round(gross_win, 2), "gross_loss", round(gross_loss, 2))
    if baseline and eq > 0:
        print("equity", round(eq, 2), "session_pnl", round(eq - baseline, 2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())