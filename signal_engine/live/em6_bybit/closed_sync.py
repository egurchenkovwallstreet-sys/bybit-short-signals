"""Сопоставление закрытых сделок журнала с Bybit get_closed_pnl."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from typing import Any

import config
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.history import invalidate_closed_cache, resolve_stats_since_ms
from signal_engine.live.em6_bybit.nb2_store import Nb2Store
from signal_engine.live.em6_bybit.store import Em6BybitStore

log = logging.getLogger(__name__)

ENTRY_TOL = 0.08  # slippage / partial fills on demo


def _row_opened_ms(row: dict[str, Any]) -> int:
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


def _needs_exchange_sync(row: dict[str, Any]) -> bool:
    reason = str(row.get("exit_reason") or "")
    if reason.endswith("_await_exchange"):
        return True
    if row.get("pnl_usd") is None:
        return True
    return False


def _close_pnl_from_journal_prices(row: dict[str, Any]) -> dict[str, float] | None:
    """Оценка по стопу/экскурсии, если Bybit не отдаёт closed PnL и executions."""
    reason = str(row.get("exit_reason") or "").lower().replace("_await_exchange", "")
    if "stop" not in reason and reason not in ("trailing_stop", "initial_stop", "exchange"):
        return None
    entry = float(row.get("entry_price") or 0)
    if entry <= 0:
        return None
    side = str(row.get("side") or "").lower()
    exit_p = float(row.get("stop_price") or 0)
    if exit_p <= 0:
        ep = float(row.get("exit_price") or 0)
        if ep > 0 and abs(ep - entry) / entry > 1e-5:
            exit_p = ep
    if exit_p <= 0:
        exit_p = float(row.get("worst_price") or 0)
    if exit_p <= 0:
        return None
    qty = float(row.get("qty") or 0)
    margin = float(row.get("margin") or 0) or float(config.em6_bybit_margin_usd())
    lev = int(row.get("leverage") or 0) or int(config.em6_bybit_leverage())
    if qty <= 0 and margin > 0:
        qty = margin * lev / entry
    if qty <= 0:
        return None
    if side == "long":
        pnl = (exit_p - entry) * qty
    else:
        pnl = (entry - exit_p) * qty
    roe = (pnl / margin * 100.0) if margin > 0 else 0.0
    closed_at = int(row.get("closed_at") or 0)
    return {
        "exit_price": exit_p,
        "pnl_usd": round(pnl, 4),
        "closed_at_ms": closed_at,
        "roe_pct": round(roe, 2),
    }


def _match_journal_to_exchange(
    row: dict[str, Any],
    raw_rows: list[dict[str, Any]],
    used: set[str],
) -> dict[str, Any] | None:
    sym = str(row.get("symbol") or "")
    opened = _row_opened_ms(row)
    closed = int(row.get("closed_at") or 0)
    entry = float(row.get("entry_price") or 0)
    if not sym or opened <= 0:
        return None
    if entry <= 0:
        return _match_journal_by_close_time(row, raw_rows, used)
    side = str(row.get("side") or "").lower()
    best: tuple[float, dict[str, Any]] | None = None
    for raw in raw_rows:
        if str(raw.get("symbol") or "") != sym:
            continue
        key = Em6BybitBroker._closed_pnl_key(raw)
        if key in used:
            continue
        evt = Em6BybitBroker._closed_pnl_event_ms(raw)
        if evt <= 0:
            evt = int(raw.get("closed_at") or 0)
        if evt < opened - 180_000:
            continue
        avg_ent = float(raw.get("avgEntryPrice") or raw.get("entry_price") or 0)
        if avg_ent <= 0:
            continue
        if abs(avg_ent - entry) / avg_ent > ENTRY_TOL:
            continue
        ex_side = Em6BybitBroker._closed_pnl_exit_side(raw)
        if not ex_side:
            ex_side = str(raw.get("side") or "").lower()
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


def _match_journal_by_close_time(
    row: dict[str, Any],
    raw_rows: list[dict[str, Any]],
    used: set[str],
) -> dict[str, Any] | None:
    sym = str(row.get("symbol") or "")
    closed = int(row.get("closed_at") or 0)
    if not sym or closed <= 0:
        return None
    opened = _row_opened_ms(row)
    best: tuple[float, dict[str, Any]] | None = None
    for raw in raw_rows:
        if str(raw.get("symbol") or "") != sym:
            continue
        key = Em6BybitBroker._closed_pnl_key(raw)
        if key in used:
            continue
        evt = Em6BybitBroker._closed_pnl_event_ms(raw)
        if evt <= 0:
            evt = int(raw.get("closed_at") or 0)
        if evt < opened - 180_000:
            continue
        if abs(evt - closed) > 900_000:
            continue
        dist = abs(evt - closed)
        if best is None or dist < best[0]:
            best = (dist, raw)
    if best is None:
        return None
    used.add(Em6BybitBroker._closed_pnl_key(best[1]))
    return best[1]


def _write_exchange_close(
    store: Em6BybitStore | Nb2Store,
    conn: sqlite3.Connection,
    row: dict[str, Any],
    *,
    exit_p: float,
    pnl: float,
    closed_at: int,
    sync_src: str = "exchange_pnl",
) -> None:
    margin = float(row.get("margin") or 0) or float(config.em6_bybit_margin_usd())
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
            "exit_json": {"sync": sync_src, "bulk": True},
        },
    )


def sync_pending_closed_pnl(
    broker: Em6BybitBroker,
    store: Em6BybitStore,
    conn: sqlite3.Connection,
    *,
    limit: int = 500,
) -> int:
    if not broker.api_available():
        return 0
    fetch_lim = min(max(limit, 500), 2000)
    rows = store.list_trades(conn, "closed", fetch_lim)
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
    stats_since = resolve_stats_since_ms()
    for sym in by_sym:
        sym_start = min(_row_opened_ms(r) for r in by_sym[sym])
        if stats_since > 0:
            sym_start = max(sym_start, stats_since - 600_000)
        want_rows = min(400, 80 * max(1, len(by_sym[sym])))
        try:
            page = broker._fetch_closed_pnl_pages(
                start_ms=max(0, sym_start - 600_000),
                max_rows=want_rows,
                symbol=sym,
            )
            if not page:
                page = broker._fetch_closed_pnl_pages(
                    start_ms=None, max_rows=want_rows, symbol=sym
                )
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
        oldest = min(_row_opened_ms(r) for r in pending) - 600_000
        try:
            raw = broker._fetch_closed_pnl_pages(start_ms=max(0, oldest), max_rows=500)
        except Exception:
            log.exception("em6 bybit: bulk closed_pnl")
            raw = []
    used: set[str] = set()
    updated = 0
    for row in pending:
        opened = _row_opened_ms(row)
        sym = str(row.get("symbol") or "")
        entry = float(row.get("entry_price") or 0)
        closed = int(row.get("closed_at") or 0)
        work = {**row, "opened_at": opened}
        hit = None
        if entry <= 0 and raw:
            hit = _match_journal_by_close_time(work, raw, used)
        if not hit and raw:
            hit = _match_journal_to_exchange(work, raw, used)
        if hit:
            exit_p = float(hit.get("avgExitPrice") or 0)
            pnl = float(hit.get("closedPnl") or 0)
            closed_at = Em6BybitBroker._closed_pnl_event_ms(hit)
            _write_exchange_close(
                store,
                conn,
                row,
                exit_p=exit_p,
                pnl=pnl,
                closed_at=closed_at,
            )
            updated += 1
            continue
        pack = broker.match_closed_pnl(
            sym,
            opened,
            entry,
            closed_at_ms=closed or None,
            used_keys=used,
        )
        if pack:
            _write_exchange_close(
                store,
                conn,
                row,
                exit_p=float(pack["exit_price"]),
                pnl=float(pack["pnl_usd"]),
                closed_at=int(pack["closed_at_ms"]),
            )
            updated += 1
            continue
        hit2 = _match_journal_by_close_time(work, raw, used) if raw else None
        if hit2:
            _write_exchange_close(
                store,
                conn,
                row,
                exit_p=float(hit2.get("avgExitPrice") or 0),
                pnl=float(hit2.get("closedPnl") or 0),
                closed_at=Em6BybitBroker._closed_pnl_event_ms(hit2),
            )
            updated += 1
            continue
        margin = float(row.get("margin") or 0) or float(config.em6_bybit_margin_usd())
        qty = float(row.get("qty") or 0)
        if qty <= 0 and margin > 0 and entry > 0:
            qty = margin * float(config.em6_bybit_leverage()) / entry
        ex_est = broker.close_pnl_from_executions(
            sym,
            str(row.get("side") or ""),
            entry_price=entry,
            qty=qty,
            margin=margin,
            opened_ms=opened,
            closed_ms=closed or opened,
        )
        if ex_est:
            _write_exchange_close(
                store,
                conn,
                row,
                exit_p=float(ex_est["exit_price"]),
                pnl=float(ex_est["pnl_usd"]),
                closed_at=int(ex_est["closed_at_ms"]),
                sync_src="executions",
            )
            updated += 1
            continue
        j_est = _close_pnl_from_journal_prices(row)
        if not j_est:
            continue
        _write_exchange_close(
            store,
            conn,
            row,
            exit_p=float(j_est["exit_price"]),
            pnl=float(j_est["pnl_usd"]),
            closed_at=int(j_est["closed_at_ms"]),
            sync_src="journal_stop",
        )
        updated += 1
    if updated:
        invalidate_closed_cache()
        log.info("em6 bybit: PnL с биржи для %s/%s ожидавших строк", updated, len(pending))
    elif pending:
        sample = ", ".join(
            sorted({str(r.get("symbol") or "") for r in pending[:12]})
        )
        log.warning(
            "em6 bybit: не сопоставлено %s закрытых с Bybit (например %s)",
            len(pending),
            sample,
        )
    return updated


def _journal_has_matching_close(
    journal_rows: list[dict[str, Any]],
    raw: dict[str, Any],
) -> bool:
    used: set[str] = set()
    for row in journal_rows:
        if _match_journal_to_exchange(row, [raw], used):
            return True
    return False


def _exchange_pos_for_reopen(pos: dict[str, Any]) -> dict[str, Any]:
    return {
        "side": str(pos.get("side") or ""),
        "avg_price": float(pos.get("avg_price") or 0),
        "size": float(pos.get("size") or 0),
        "leverage": float(pos.get("leverage") or config.em6_bybit_leverage()),
    }


def _force_match_closed_rows_to_exchange(
    broker: Em6BybitBroker,
    store: Em6BybitStore,
    conn: sqlite3.Connection,
    rows: list[dict[str, Any]],
    raw_rows: list[dict[str, Any]],
) -> int:
    used: set[str] = set()
    fixed = 0
    for row in rows:
        opened = _row_opened_ms(row)
        work = {**row, "opened_at": opened}
        hit = _match_journal_to_exchange(work, raw_rows, used)
        if not hit:
            hit = _match_journal_by_close_time(work, raw_rows, used)
        if not hit:
            continue
        pnl = float(hit.get("closedPnl") or 0)
        cur = row.get("pnl_usd")
        if cur is not None and abs(float(cur) - pnl) <= 0.5:
            continue
        _write_exchange_close(
            store,
            conn,
            row,
            exit_p=float(hit.get("avgExitPrice") or 0),
            pnl=pnl,
            closed_at=Em6BybitBroker._closed_pnl_event_ms(hit),
            sync_src="reconcile_exchange",
        )
        fixed += 1
    return fixed


def _dedupe_closed_without_exchange_match(
    store: Em6BybitStore,
    conn: sqlite3.Connection,
    rows: list[dict[str, Any]],
    raw_rows: list[dict[str, Any]],
) -> int:
    """Один символ — одна закрытая строка, если на бирже одно закрытие."""
    by_sym: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_sym.setdefault(str(r["symbol"]), []).append(r)
    removed = 0
    for sym, group in by_sym.items():
        if len(group) < 2:
            continue
        sym_raw = [x for x in raw_rows if str(x.get("symbol") or "") == sym]
        if len(sym_raw) != 1:
            continue
        used: set[str] = set()
        best: dict[str, Any] | None = None
        for row in group:
            work = {**row, "opened_at": _row_opened_ms(row)}
            if _match_journal_to_exchange(work, sym_raw, used):
                best = row
                break
        if best is None:
            group.sort(key=lambda r: int(r.get("closed_at") or 0), reverse=True)
            best = group[0]
        for row in group:
            if int(row["id"]) == int(best["id"]):
                continue
            store.delete_closed_trade(conn, int(row["id"]))
            removed += 1
    return removed


def reconcile_journal_with_exchange(
    broker: Em6BybitBroker,
    store: Em6BybitStore,
    nb2_store: Nb2Store,
    conn: sqlite3.Connection,
) -> int:
    """После сброса: ложные closed → open; PnL закрытых с Bybit; дубликаты; сироты."""
    if not broker.api_available():
        return 0
    from signal_engine.live.em6_bybit.stops import hard_stop_price

    stats_since = resolve_stats_since_ms()
    ex_open = {p["symbol"]: p for p in broker.linear_positions()}
    try:
        raw_rows = broker._fetch_closed_pnl_pages(
            start_ms=max(0, stats_since) if stats_since > 0 else None,
            max_rows=500,
        )
    except Exception:
        log.exception("em6 bybit reconcile: closed_pnl")
        raw_rows = []

    closed = [
        dict(r)
        for r in store.list_trades(conn, "closed", 500)
        if stats_since <= 0 or int(r.get("closed_at") or 0) >= stats_since
    ]

    n = 0
    by_sym: dict[str, list[dict[str, Any]]] = {}
    for r in closed:
        by_sym.setdefault(str(r["symbol"]), []).append(r)

    for sym, pos in ex_open.items():
        group = by_sym.get(sym, [])
        if not group:
            continue
        if store.open_by_symbol(conn, sym):
            for r in group:
                store.delete_closed_trade(conn, int(r["id"]))
                n += 1
            continue
        group.sort(key=lambda r: int(r.get("closed_at") or 0), reverse=True)
        keep = group[0]
        bro_pos = _exchange_pos_for_reopen(pos)
        entry = float(bro_pos["avg_price"])
        qty = float(bro_pos["size"])
        lev = int(float(bro_pos["leverage"]))
        im = float(bro_pos.get("position_im") or 0)
        margin = im if im > 0 else (
            qty * entry / lev if lev else float(config.em6_bybit_margin_usd())
        )
        stop = hard_stop_price(
            bro_pos["side"],
            entry,
            margin,
            qty,
            stop_roe=config.em6_bybit_hard_stop_roe(),
            leverage=lev,
        )
        store.reopen_from_exchange(
            conn, int(keep["id"]), pos=bro_pos, stop_price=stop
        )
        n += 1
        log.warning(
            "em6 bybit reconcile: reopened %s (was false close id=%s)",
            sym,
            keep["id"],
        )
        for r in group[1:]:
            store.delete_closed_trade(conn, int(r["id"]))
            n += 1

    closed = [
        dict(r)
        for r in store.list_trades(conn, "closed", 500)
        if stats_since <= 0 or int(r.get("closed_at") or 0) >= stats_since
    ]
    n += _dedupe_closed_without_exchange_match(store, conn, closed, raw_rows)
    closed = [
        dict(r)
        for r in store.list_trades(conn, "closed", 500)
        if stats_since <= 0 or int(r.get("closed_at") or 0) >= stats_since
    ]
    n += _force_match_closed_rows_to_exchange(broker, store, conn, closed, raw_rows)
    n += sync_orphan_bot_closed_from_exchange(
        broker, store, nb2_store, conn, limit=300
    )
    if n:
        invalidate_closed_cache()
        log.info("em6 bybit reconcile journal: %s changes", n)
    return n


def sync_orphan_bot_closed_from_exchange(
    broker: Em6BybitBroker,
    store: Em6BybitStore,
    nb2_store: Nb2Store,
    conn: sqlite3.Connection,
    *,
    limit: int = 200,
) -> int:
    """Добавить в журнал закрытия с e6b-/e6b2-, если открытие не записалось (thread SQLite)."""
    if not broker.api_available():
        return 0
    stats_since = resolve_stats_since_ms()
    since = max(0, stats_since - 600_000) if stats_since > 0 else 0
    try:
        raw_rows = broker._fetch_closed_pnl_pages(
            start_ms=since or None,
            max_rows=min(limit, 500),
        )
    except Exception:
        log.exception("em6 bybit: orphan closed_pnl bulk")
        return 0
    if not raw_rows:
        return 0
    journal = store.list_trades(conn, "closed", min(limit * 3, 1500))
    if stats_since > 0:
        journal = [r for r in journal if int(r.get("closed_at") or r.get("opened_at") or 0) >= stats_since]
    inserted = 0
    for raw in raw_rows:
        evt = Em6BybitBroker._closed_pnl_event_ms(raw)
        if stats_since > 0 and evt < stats_since:
            continue
        if _journal_has_matching_close(journal, raw):
            continue
        sym = str(raw.get("symbol") or "")
        if not sym:
            continue
        parsed = broker._parse_closed_pnl_row(raw)
        link = broker.find_latest_e6b_entry_link(
            sym,
            center_ms=evt,
            window_ms=7 * 86_400_000,
        )
        if not link:
            continue
        now_ms = int(time.time() * 1000)
        lookback = min(7 * 86_400_000, max(300_000, now_ms - max(0, evt - 600_000)))
        fill_ms = broker.entry_fill_ms_for_link(sym, link, lookback_ms=lookback) or evt
        ent = float(parsed.get("entry_price") or 0)
        if ent <= 0:
            continue
        side = str(parsed.get("side") or "")
        ex_side = Em6BybitBroker._closed_pnl_exit_side(raw)
        if side and ex_side and ex_side != side:
            continue
        lev = int(float(parsed.get("leverage") or config.em6_bybit_leverage()))
        margin = float(parsed.get("margin") or 0) or config.em6_bybit_margin_usd()
        qty = float(parsed.get("qty") or 0)
        stub_ej: dict[str, Any] = {
            "entry_fill_ms": fill_ms,
            "entry_mode": "nb2_mtf_m3" if link.startswith("e6b2-") else "nw_smoother",
            "strategy_line": "nb2" if link.startswith("e6b2-") else "nb1",
            "recovered": True,
            "entry_order_id": link,
        }
        hydrated = store.entry_json_for_orphan_recovery(
            conn,
            symbol=sym,
            entry_order_id=link,
            opened_at_ms=fill_ms,
        )
        if hydrated:
            entry_json = {**hydrated, **stub_ej, "orphan_hydrated_from_journal": True}
        else:
            entry_json = dict(stub_ej)
            entry_json["snapshot_missing"] = True
            log.error(
                "em6 bybit: orphan %s %s закрыта без снимка входа (hydrate failed)",
                sym,
                link,
            )
        row_common = {
            "symbol": sym,
            "side": side,
            "opened_at": fill_ms,
            "closed_at": evt,
            "entry_price": ent,
            "exit_price": float(parsed.get("exit_price") or 0),
            "qty": qty,
            "margin": margin,
            "leverage": lev,
            "stop_price": ent,
            "best_price": ent,
            "worst_price": ent,
            "max_roe": None,
            "min_roe": None,
            "entry_order_id": link,
            "pnl_usd": float(parsed.get("pnl_usd") or 0),
            "roe_pct": parsed.get("roe_pct"),
            "exit_reason": "orphan_recovered",
            "entry_json": entry_json,
            "exit_json": {"sync": "orphan_recovered", "exchange_pnl": True},
        }
        if link.startswith("e6b2-"):
            tid = nb2_store.insert_recovered_closed(conn, row_common)
        else:
            tid = store.insert_recovered_closed(conn, row_common)
        if tid:
            inserted += 1
            journal.append({**row_common, "id": tid, "status": "closed"})
    if inserted:
        invalidate_closed_cache()
        log.info("em6 bybit: восстановлено %s закрытий без журнала открытия", inserted)
    return inserted