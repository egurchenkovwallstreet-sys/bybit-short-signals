"""Статистика закрытых NB2 для UI и отчётов."""

from __future__ import annotations

from typing import Any

import json
import time

import config
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.history import (
    enrich_journal_with_exchange,
    filter_exchange_closed_rows,
    resolve_stats_since_ms,
    summary_from_closed,
)
from signal_engine.live.em6_bybit.nb2_store import Nb2Store
from signal_engine.live.em6_bybit.trade_audit import enrich_trade_row


def _nb2_opened_ms(row: dict[str, Any]) -> int:
    ej = row.get("entry_json")
    if isinstance(ej, str) and ej.strip():
        try:
            ej = json.loads(ej)
        except json.JSONDecodeError:
            ej = {}
    if isinstance(ej, dict):
        o = int(ej.get("entry_fill_ms") or 0)
        if o > 0:
            return o
    return int(row.get("opened_at") or 0)


def nb2_closed_rows(*, limit: int = 200) -> list[dict[str, Any]]:
    try:
        store = Nb2Store()
        conn = store.open()
        try:
            raw = store.list_trades(conn, "closed", limit)
        finally:
            conn.close()
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for row in raw:
        pnl = row.get("pnl_usd")
        roe = row.get("roe_pct")
        margin = float(row.get("margin") or 0) or float(config.em6_bybit_margin_usd())
        out.append(
            enrich_trade_row(
                {
                    "trade_id": int(row["id"]),
                    "symbol": str(row.get("symbol") or ""),
                    "side": str(row.get("side") or ""),
                    "entry_price": float(row.get("entry_price") or 0),
                    "exit_price": float(row.get("exit_price") or 0),
                    "pnl_usd": round(float(pnl), 4) if pnl is not None else None,
                    "roe_pct": round(float(roe), 2) if roe is not None else None,
                    "margin": round(margin, 4) if margin > 0 else None,
                    "max_roe": row.get("max_roe"),
                    "min_roe": row.get("min_roe"),
                    "opened_at": _nb2_opened_ms(row),
                    "closed_at": int(row.get("closed_at") or 0),
                    "exit_reason": str(row.get("exit_reason") or "journal"),
                    "entry_order_id": str(row.get("entry_order_id") or ""),
                    "entry_json": row.get("entry_json"),
                    "entry_snapshot": row.get("entry_snapshot"),
                    "source": "nb2_journal",
                    "strategy_line": "nb2",
                }
            )
        )
    broker = Em6BybitBroker()
    if broker.api_available() and out and any(r.get("pnl_usd") is None for r in out):
        stats_since = resolve_stats_since_ms()
        window_ms = max(int(time.time() * 1000) - stats_since, 3_600_000)
        start_ms = int(time.time() * 1000) - window_ms
        if stats_since > start_ms:
            start_ms = stats_since
        try:
            raw_ex = broker.list_recent_closed_pnl(
                start_ms=start_ms,
                limit=500,
                symbols=None,
            )
            sym_hints = {
                str(r.get("symbol") or "") for r in out if r.get("symbol")
            }
            exchange = filter_exchange_closed_rows(
                raw_ex, stats_since, symbol_hints=sym_hints
            )
            out = enrich_journal_with_exchange(out, exchange)
            for r in out:
                if r.get("source") == "bybit":
                    r["strategy_line"] = "nb2"
        except Exception:
            pass
    out.sort(key=lambda r: int(r.get("closed_at") or 0), reverse=True)
    return out[:limit]


def nb2_summary_stats(closed: list[dict[str, Any]]) -> dict[str, Any]:
    s = summary_from_closed(closed)
    s["label"] = "NB2"
    return s