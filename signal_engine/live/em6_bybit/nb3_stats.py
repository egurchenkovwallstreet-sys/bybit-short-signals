"""Статистика закрытых nb3 для UI и отчётов."""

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
from signal_engine.live.em6_bybit.nb3_store import Nb3Store
from signal_engine.live.em6_bybit.store import Em6BybitStore

_nb3_STATS_META = "nb3_stats_since_ms"


def resolve_nb3_stats_since_ms() -> int:
    """Граница статистики nb3 (отдельно от NB1). Без meta — как глобальный stats_since."""
    try:
        store = Em6BybitStore()
        conn = store.open()
        try:
            raw = store.get_meta(conn, _nb3_STATS_META)
            if raw:
                return int(raw)
        finally:
            conn.close()
    except Exception:
        pass
    return resolve_stats_since_ms()


def record_nb3_stats_reset(conn, reset_ms: int) -> int:
    """Обнуление статистики nb3: в учёт только closed_at >= reset_ms."""
    t = int(reset_ms)
    store = Em6BybitStore()
    store.set_meta(conn, _nb3_STATS_META, str(t))
    conn.commit()
    return t


def purge_nb3_period_unreal_meta(conn) -> int:
    store = Em6BybitStore()
    rows = conn.execute(
        "SELECT key FROM em6_bybit_meta WHERE key LIKE 'wallet_unreal_msk_%_nb3:%'"
    ).fetchall()
    n = 0
    for (key,) in rows:
        conn.execute("DELETE FROM em6_bybit_meta WHERE key=?", (key,))
        n += 1
    if n:
        conn.commit()
    return n


def filter_nb3_closed_for_stats(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    since = resolve_nb3_stats_since_ms()
    if since <= 0:
        return list(rows)
    return [
        r for r in rows if int(r.get("closed_at") or 0) >= since
    ]


def last_nb3_closed_journal_row() -> dict[str, Any] | None:
    try:
        store = Nb3Store()
        conn = store.open()
        try:
            row = conn.execute(
                """
                SELECT * FROM nb3_trades
                WHERE status='closed' AND COALESCE(closed_at, 0) > 0
                ORDER BY closed_at DESC
                LIMIT 1
                """
            ).fetchone()
        finally:
            conn.close()
        if not row:
            return None
        return dict(row)
    except Exception:
        return None


def reset_nb3_stats_to_last_closed(*, now_ms: int | None = None) -> dict[str, Any]:
    """В статистике nb3 остаётся только последняя закрытая сделка журнала."""
    import time

    from signal_engine.live.em6_bybit.history import ensure_period_unreal_snapshots

    last = last_nb3_closed_journal_row()
    if not last:
        return {"ok": False, "error": "no_nb3_closed"}
    closed_at = int(last.get("closed_at") or 0)
    if closed_at <= 0:
        return {"ok": False, "error": "invalid_closed_at"}
    store = Em6BybitStore()
    conn = store.open()
    try:
        record_nb3_stats_reset(conn, closed_at)
        purge_nb3_period_unreal_meta(conn)
    finally:
        conn.close()
    now_ms = now_ms or int(time.time() * 1000)
    ensure_period_unreal_snapshots(0.0, now_ms=now_ms, scope="nb3")
    return {
        "ok": True,
        "nb3_stats_since_ms": closed_at,
        "symbol": str(last.get("symbol") or ""),
        "pnl_usd": last.get("pnl_usd"),
        "closed_at": closed_at,
    }


def _nb3_opened_ms(row: dict[str, Any]) -> int:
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


def nb3_closed_rows(*, limit: int = 200) -> list[dict[str, Any]]:
    try:
        store = Nb3Store()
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
                "opened_at": _nb3_opened_ms(row),
                "closed_at": int(row.get("closed_at") or 0),
                "exit_reason": str(row.get("exit_reason") or "journal"),
                "entry_order_id": str(row.get("entry_order_id") or ""),
                "entry_json": row.get("entry_json"),
                "source": "nb3_journal",
                "strategy_line": "nb3",
            }
        )
    broker = Em6BybitBroker()
    if broker.api_available() and out:
        stats_since = resolve_nb3_stats_since_ms()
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
                    r["strategy_line"] = "nb3"
        except Exception:
            pass
    out.sort(key=lambda r: int(r.get("closed_at") or 0), reverse=True)
    out = filter_nb3_closed_for_stats(out)
    return out[:limit]


def nb3_summary_stats(closed: list[dict[str, Any]]) -> dict[str, Any]:
    s = summary_from_closed(filter_nb3_closed_for_stats(closed))
    s["label"] = "nb3"
    return s
