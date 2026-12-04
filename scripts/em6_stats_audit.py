#!/usr/bin/env python3
"""Сверка статистики после сброса: baseline, Bybit closed, журнал, UI merge."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.history import (
    _exchange_row_matches_strategy,
    filter_exchange_closed_rows,
    invalidate_closed_cache,
    journal_closed_rows,
    load_closed_for_dashboard,
    merge_dashboard_closed,
    resolve_stats_since_ms,
    resolve_wallet_baseline_usd,
    summary_from_closed,
)
from signal_engine.live.em6_bybit.nb2_stats import nb2_closed_rows, nb2_summary_stats


def _ms_fmt(ms: int) -> str:
    if ms <= 0:
        return "—"
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _sum_pnl(rows: list) -> float:
    return round(sum(float(r.get("pnl_usd") or 0) for r in rows if r.get("pnl_usd") is not None), 2)


def main() -> None:
    since = resolve_stats_since_ms()
    baseline = resolve_wallet_baseline_usd()
    broker = Em6BybitBroker()
    wallet = broker.wallet_usdt() if broker.api_available() else {}
    wb = float(wallet.get("wallet_balance_usdt") or 0)
    upnl = float(wallet.get("unrealised_pnl") or wallet.get("total_unrealised_pnl") or 0)
    equity = wb + upnl
    session = round(equity - float(baseline or 0), 2) if baseline else None

    print("=== RESET ===")
    print("stats_since_ms", since, _ms_fmt(since))
    print("wallet_baseline_usdt", baseline)
    print("wallet_balance", round(wb, 2), "uPnL_wallet", round(upnl, 2), "equity", round(equity, 2))
    print("session_pnl (equity - baseline)", session)

    raw = broker.list_recent_closed_pnl(start_ms=since, limit=500) if broker.api_available() else []
    print("\n=== BYBIT raw closed (since reset) ===")
    print("n", len(raw), "sum_pnl", _sum_pnl(raw))
    filtered = filter_exchange_closed_rows(raw, since, symbol_hints=None)
    filtered_set = {id(r) for r in filtered}
    rejected = [
        r
        for r in raw
        if id(r) not in filtered_set and int(r.get("closed_at") or 0) >= since
    ]
    print("after margin/leverage filter: n", len(filtered), "sum", _sum_pnl(filtered))
    print("rejected_by_filter: n", len(rejected), "sum", _sum_pnl(rejected))
    for r in rejected[:15]:
        lev = r.get("leverage")
        margin = r.get("margin")
        print(
            "  REJ",
            r.get("symbol"),
            "pnl",
            r.get("pnl_usd"),
            _ms_fmt(int(r.get("closed_at") or 0)),
            "lev",
            lev,
            "margin",
            margin,
            "match",
            _exchange_row_matches_strategy(r),
        )

    journal = journal_closed_rows(limit=500)
    nb2j = nb2_closed_rows(limit=500)
    nb2j = [r for r in nb2j if int(r.get("closed_at") or 0) >= since]
    print("\n=== JOURNAL ===")
    print("nb1_journal n", len(journal), "sum", _sum_pnl(journal))
    print("nb2_journal n", len(nb2j), "sum", _sum_pnl(nb2j))

    merged = merge_dashboard_closed(journal, filtered, broker=broker)
    merged_since = [r for r in merged if int(r.get("closed_at") or 0) >= since]
    print("\n=== merge_dashboard_closed (nb1 loader) ===")
    print("n", len(merged_since), "sum", _sum_pnl(merged_since))

    invalidate_closed_cache()
    dash = load_closed_for_dashboard(broker, limit=500)
    print("\n=== load_closed_for_dashboard (cached) ===")
    print("n", len(dash), "sum", _sum_pnl(dash), summary_from_closed(dash))

    def is_nb2(r: dict) -> bool:
        oid = str(r.get("entry_order_id") or "")
        if oid.startswith("e6b2-") or str(r.get("strategy_line") or "") == "nb2":
            return True
        if str(r.get("source") or "") == "nb2_journal":
            return True
        return False

    nb1 = [r for r in dash if not is_nb2(r)]
    nb2 = [r for r in dash if is_nb2(r)]
    s1 = summary_from_closed(nb1)
    s2 = nb2_summary_stats(nb2)
    print("split NB1", s1)
    print("split NB2", s2)
    print("nb1+nb2 pnl", round(float(s1["total_pnl_closed"]) + float(s2.get("total_pnl_closed") or 0), 2))

    in_raw_not_dash = []
    dash_keys = {
        (r.get("symbol"), int(r.get("closed_at") or 0), float(r.get("pnl_usd") or 0))
        for r in dash
    }
    for r in raw:
        if int(r.get("closed_at") or 0) < since:
            continue
        k = (r.get("symbol"), int(r.get("closed_at") or 0), float(r.get("pnl_usd") or 0))
        if k not in dash_keys:
            in_raw_not_dash.append(r)
    print("\n=== RAW on Bybit but NOT in dashboard ===")
    print("n", len(in_raw_not_dash), "sum", _sum_pnl(in_raw_not_dash))
    for r in in_raw_not_dash[:25]:
        print(
            "  MISS",
            r.get("symbol"),
            r.get("pnl_usd"),
            _ms_fmt(int(r.get("closed_at") or 0)),
            "lev",
            r.get("leverage"),
            "margin",
            r.get("margin"),
        )


if __name__ == "__main__":
    main()