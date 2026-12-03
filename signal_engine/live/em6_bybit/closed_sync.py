"""Сопоставление закрытых сделок журнала с Bybit get_closed_pnl."""

from __future__ import annotations

import logging
import sqlite3
import time
from typing import Any

import config
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.history import invalidate_closed_cache
from signal_engine.live.em6_bybit.store import Em6BybitStore

log = logging.getLogger(__name__)

ENTRY_TOL = 0.045  # slippage / partial fills on demo


def _needs_exchange_sync(row: dict[str, Any]) -> bool:
    reason = str(row.get("exit_reason") or "")
    if reason.endswith("_await_exchange"):
        return True
    if row.get("pnl_usd") is None:
        return True
    return False


def _match_journal_to_exchange(
    row: dict[str, Any],
    raw_rows: list[dict[str, Any]],
    used: set[str],
) -> dict[str, Any] | None:
    sym = str(row.get("symbol") or "")
    opened = int(row.get("opened_at") or 0)
    closed = int(row.get("closed_at") or 0)
    entry = float(row.get("entry_price") or 0)
    if not sym or opened <= 0 or entry <= 0:
        return None
    side = str(row.get("side") or "").lower()
    best: tuple[float, dict[str, Any]] | None = None
    for raw in raw_rows:
        if str(raw.get("symbol") or "") != sym:
            continue
        key = Em6BybitBroker._closed_pnl_key(raw)
        if key in used:
            continue
        evt = Em6BybitBroker._closed_pnl_event_ms(raw)
        if evt < opened - 180_000:
            continue
        avg_ent = float(raw.get("avgEntryPrice") or 0)
        if avg_ent <= 0:
            continue
        if abs(avg_ent - entry) / avg_ent > ENTRY_TOL:
            continue
        ex_side = Em6BybitBroker._closed_pnl_exit_side(raw)
        if side and ex_side and ex_side != side:
            continue
        target = closed if closed else opened
        dist = abs(evt - target)
        if best is None or dist < best[0]:
            best = (dist, raw)
    if best is None:
        return None
    used.add(Em6BybitBroker._closed_pnl_key(best[1]))
    return best[1]


def sync_pending_closed_pnl(
    broker: Em6BybitBroker,
    store: Em6BybitStore,
    conn: sqlite3.Connection,
    *,
    limit: int = 500,
) -> int:
    if not broker.configured():
        return 0
    rows = store.list_trades(conn, "closed", limit)
    pending = [r for r in rows if _needs_exchange_sync(r)]
    if not pending:
        return 0
    raw: list[dict[str, Any]] = []
    seen_raw: set[str] = set()
    by_sym: dict[str, list[dict[str, Any]]] = {}
    for r in pending:
        sym = str(r.get("symbol") or "")
        if sym:
            by_sym.setdefault(sym, []).append(r)
    for sym, grp in list(by_sym.items())[:80]:
        try:
            page = broker._fetch_closed_pnl_pages(start_ms=None, max_rows=200, symbol=sym)
        except Exception:
            log.exception("em6 bybit: closed_pnl %s", sym)
            continue
        for row in page:
            key = Em6BybitBroker._closed_pnl_key(row)
            if key in seen_raw:
                continue
            seen_raw.add(key)
            raw.append(row)
    if not raw:
        oldest = min(int(r["opened_at"]) for r in pending) - 600_000
        try:
            raw = broker._fetch_closed_pnl_pages(start_ms=oldest, max_rows=500)
        except Exception:
            log.exception("em6 bybit: bulk closed_pnl")
            return 0
    if not raw:
        return 0
    used: set[str] = set()
    updated = 0
    for row in pending:
        hit = _match_journal_to_exchange(row, raw, used)
        if not hit:
            continue
        exit_p = float(hit.get("avgExitPrice") or 0)
        pnl = float(hit.get("closedPnl") or 0)
        closed_at = Em6BybitBroker._closed_pnl_event_ms(hit)
        margin = float(row.get("margin") or 0)
        roe = (pnl / margin * 100.0) if margin > 0 else None
        reason = str(row.get("exit_reason") or "trailing_stop").replace(
            "_await_exchange", ""
        )
        store.close_trade(
            conn,
            int(row["id"]),
            {
                "closed_at": closed_at or int(row.get("closed_at") or time.time() * 1000),
                "exit_price": exit_p,
                "exit_reason": reason or "exchange",
                "pnl_usd": pnl,
                "roe_pct": roe,
                "max_roe": row.get("max_roe"),
                "min_roe": row.get("min_roe"),
                "stop_price": row.get("stop_price"),
                "best_price": row.get("best_price"),
                "worst_price": row.get("worst_price"),
                "exit_json": {"sync": "exchange_pnl", "bulk": True},
            },
        )
        updated += 1
    if updated:
        invalidate_closed_cache()
        log.info("em6 bybit: PnL с биржи для %s/%s ожидавших строк", updated, len(pending))
    return updated