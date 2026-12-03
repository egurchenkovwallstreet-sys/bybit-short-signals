"""Закрытые сделки EMA6: на дашборде — только closed PnL с Bybit Demo API."""

from __future__ import annotations

import logging
import time
from typing import Any

import config
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.store import Em6BybitStore

log = logging.getLogger(__name__)

_closed_cache: dict[str, Any] = {"at": 0.0, "rows": []}


def invalidate_closed_cache() -> None:
    _closed_cache["at"] = 0.0
    _closed_cache["rows"] = []


def normalize_journal_closed(row: dict[str, Any]) -> dict[str, Any]:
    pnl = row.get("pnl_usd")
    roe = row.get("roe_pct")
    margin = float(row.get("margin") or 0)
    roe_f = float(roe) if roe is not None else 0.0
    max_roe = row.get("max_roe")
    min_roe = row.get("min_roe")
    if max_roe is not None:
        max_roe = max(float(max_roe), 0.0, roe_f if roe_f > 0 else 0.0)
    if min_roe is not None:
        min_roe = min(float(min_roe), roe_f, 0.0)
    return {
        "symbol": str(row.get("symbol") or ""),
        "side": str(row.get("side") or ""),
        "entry_price": float(row.get("entry_price") or 0),
        "exit_price": float(row.get("exit_price") or 0),
        "pnl_usd": round(float(pnl), 4) if pnl is not None else None,
        "roe_pct": round(float(roe), 2) if roe is not None else None,
        "margin": round(margin, 4) if margin > 0 else None,
        "max_roe": round(float(max_roe), 2) if max_roe is not None else None,
        "min_roe": round(float(min_roe), 2) if min_roe is not None else None,
        "closed_at": int(row.get("closed_at") or 0),
        "exit_reason": str(row.get("exit_reason") or "journal"),
        "source": "journal" if pnl is not None else "local",
    }


def journal_symbol_hints(*, limit: int = 500) -> list[str]:
    """Символы из журнала em6 (открытые и закрытые) — не вся история Demo."""
    try:
        store = Em6BybitStore()
        conn = store.open()
        try:
            rows = store.list_trades(conn, None, limit)
            return sorted(
                {str(r.get("symbol") or "") for r in rows if r.get("symbol")}
            )
        finally:
            conn.close()
    except Exception:
        log.exception("em6 bybit: journal symbols")
        return []


def journal_closed_rows(*, limit: int = 200) -> list[dict[str, Any]]:
    try:
        store = Em6BybitStore()
        conn = store.open()
        try:
            hours = config.em6_bybit_closed_retention_hours()
            since_ms = int(time.time() * 1000) - hours * 3_600_000
            raw = store.list_trades(
                conn, "closed", limit, closed_since_ms=since_ms
            )
            rows = [normalize_journal_closed(dict(r)) for r in raw]
            rows.sort(key=lambda r: int(r.get("closed_at") or 0), reverse=True)
            return rows
        finally:
            conn.close()
    except Exception:
        log.exception("em6 bybit: journal closed")
        return []


def _closed_key(row: dict[str, Any]) -> str:
    return (
        f"{row.get('symbol')}|{row.get('closed_at')}|"
        f"{row.get('entry_price')}|{row.get('pnl_usd')}"
    )


def merge_closed_rows(
    exchange: list[dict[str, Any]], journal: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Дубликат по ключу: биржа перекрывает журнал (тесты / legacy)."""
    merged: dict[str, dict[str, Any]] = {}
    for row in journal:
        merged[_closed_key(row)] = row
    for row in exchange:
        merged[_closed_key(row)] = row
    out = list(merged.values())
    out.sort(key=lambda r: int(r.get("closed_at") or 0), reverse=True)
    return out


def _journal_matches_exchange(j: dict[str, Any], ex: dict[str, Any]) -> bool:
    if str(j.get("symbol")) != str(ex.get("symbol")):
        return False
    ent_j = float(j.get("entry_price") or 0)
    ent_e = float(ex.get("entry_price") or 0)
    if ent_e <= 0 or ent_j <= 0:
        return False
    if abs(ent_j - ent_e) / ent_e > 0.025:
        return False
    jc = int(j.get("closed_at") or 0)
    ec = int(ex.get("closed_at") or 0)
    if jc and ec and abs(jc - ec) > 900_000:
        return False
    return True


def enrich_exchange_with_journal(
    exchange: list[dict[str, Any]], journal: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """PnL/цены с биржи; exit_reason из журнала бота, если сопоставилось."""
    if not journal:
        return exchange
    used: set[int] = set()
    out: list[dict[str, Any]] = []
    for ex in exchange:
        row = dict(ex)
        for i, j in enumerate(journal):
            if i in used:
                continue
            if _journal_matches_exchange(j, ex):
                reason = str(j.get("exit_reason") or "").strip()
                if reason and reason not in ("journal", "exchange"):
                    row["exit_reason"] = reason
                for key in ("margin", "max_roe", "min_roe"):
                    if j.get(key) is not None and row.get(key) is None:
                        row[key] = j[key]
                used.add(i)
                break
        out.append(row)
    out.sort(key=lambda r: int(r.get("closed_at") or 0), reverse=True)
    return out


def _synced_closed_rows(closed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        r
        for r in closed
        if r.get("pnl_usd") is not None
        and not str(r.get("exit_reason") or "").endswith("_await_exchange")
    ]


def _moscow_period_starts_ms(now_ms: int) -> tuple[int, int, int]:
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Europe/Moscow")
    now = datetime.fromtimestamp(now_ms / 1000.0, tz=tz)
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week0 = day0
    while week0.weekday() != 0:
        week0 -= timedelta(days=1)
    month0 = day0.replace(day=1)
    return (
        int(day0.timestamp() * 1000),
        int(week0.timestamp() * 1000),
        int(month0.timestamp() * 1000),
    )


def _period_return_pct(pnl_usd: float, wallet_usdt: float, unrealized: float) -> float:
    base = wallet_usdt - pnl_usd - unrealized
    if base <= 1e-6:
        base = wallet_usdt if wallet_usdt > 0 else 1.0
    return round(100.0 * pnl_usd / base, 2)


def _profit_factor_stats(rows: list[dict[str, Any]]) -> tuple[float | None, bool]:
    gross_win = sum(float(r.get("pnl_usd") or 0) for r in rows if float(r.get("pnl_usd") or 0) > 0)
    gross_loss = sum(
        -float(r.get("pnl_usd") or 0) for r in rows if float(r.get("pnl_usd") or 0) < 0
    )
    if gross_loss <= 1e-9:
        return (None, gross_win > 0)
    return (round(gross_win / gross_loss, 2), False)


def _rows_closed_since(
    rows: list[dict[str, Any]], since_ms: int | None
) -> list[dict[str, Any]]:
    if since_ms is None:
        return rows
    return [r for r in rows if int(r.get("closed_at") or 0) >= since_ms]


def performance_periods(
    closed: list[dict[str, Any]],
    *,
    wallet_usdt: float,
    unrealized: float = 0.0,
    now_ms: int | None = None,
) -> dict[str, dict[str, float]]:
    """Доходность: закрытые за период + текущий uPnL во всех колонках."""
    now_ms = now_ms or int(time.time() * 1000)
    rows = _synced_closed_rows(closed)
    day0, week0, month0 = _moscow_period_starts_ms(now_ms)
    u = round(float(unrealized), 2)

    def pack_period(
        since_ms: int | None, pnl: float
    ) -> dict[str, float | int | bool | None]:
        subset = _rows_closed_since(rows, since_ms)
        pf, pf_inf = _profit_factor_stats(subset)
        wins = sum(1 for r in subset if float(r.get("pnl_usd") or 0) > 0)
        n = len(subset)
        pnl_show = round(float(pnl) + u, 2)
        return {
            "pnl_usd": pnl_show,
            "realized_pnl_usd": round(float(pnl), 2),
            "unrealised_pnl_usd": u,
            "return_pct": _period_return_pct(pnl_show, wallet_usdt, 0.0),
            "profit_factor": pf,
            "profit_factor_infinite": pf_inf,
            "closed_trades": n,
            "win_rate": round(100.0 * wins / n, 1) if n else 0.0,
        }

    pnl_day = round(sum(float(r.get("pnl_usd") or 0) for r in _rows_closed_since(rows, day0)), 2)
    pnl_week = round(sum(float(r.get("pnl_usd") or 0) for r in _rows_closed_since(rows, week0)), 2)
    pnl_month = round(sum(float(r.get("pnl_usd") or 0) for r in _rows_closed_since(rows, month0)), 2)
    pnl_all_closed = round(sum(float(r.get("pnl_usd") or 0) for r in rows), 2)
    return {
        "day": pack_period(day0, pnl_day),
        "week": pack_period(week0, pnl_week),
        "month": pack_period(month0, pnl_month),
        "total": pack_period(None, pnl_all_closed),
    }


def summary_from_closed(closed: list[dict[str, Any]]) -> dict[str, float | int]:
    synced = _synced_closed_rows(closed)
    n = len(synced)
    wins = sum(1 for r in synced if float(r.get("pnl_usd") or 0) > 0)
    pnl = sum(float(r.get("pnl_usd") or 0) for r in synced)
    pf, pf_inf = _profit_factor_stats(synced)
    out: dict[str, float | int | bool | None] = {
        "closed_trades": n,
        "win_rate": round(100.0 * wins / n, 1) if n else 0.0,
        "total_pnl_closed": round(pnl, 2),
        "profit_factor": pf,
        "profit_factor_infinite": pf_inf,
    }
    return out


def load_closed_for_dashboard(
    broker: Em6BybitBroker,
    *,
    symbol_hints: list[str] | None = None,
    limit: int = 200,
    start_days: int | None = None,
    for_stats: bool = False,
) -> list[dict[str, Any]]:
    """Закрытые сделки: Bybit closed PnL (время updatedTime); журнал — доп. поля / stats."""
    del symbol_hints
    lim = min(max(1, limit), 500)
    journal = journal_closed_rows(limit=lim)
    if for_stats and config.em6_bybit_stats_journal_only():
        return journal[:lim]
    if not broker.configured():
        return journal[:lim]

    cache_sec = float(config.EM6_BYBIT_CLOSED_CACHE_SEC)
    now = time.time()
    if (
        _closed_cache["rows"]
        and now - float(_closed_cache["at"]) < cache_sec
    ):
        return list(_closed_cache["rows"])[:lim]

    if start_days is not None:
        window_ms = start_days * 86400 * 1000
    else:
        hours = config.em6_bybit_closed_retention_hours()
        window_ms = max(hours, 24 * 7) * 3_600_000
    start_ms = int(time.time() * 1000) - window_ms
    exchange: list[dict[str, Any]] = []
    try:
        exchange = broker.list_recent_closed_pnl(
            start_ms=start_ms,
            limit=lim,
            symbols=None,
        )
    except Exception:
        log.exception("em6 bybit: exchange closed pnl")

    if exchange:
        closed = enrich_exchange_with_journal(exchange, journal)[:lim]
        _closed_cache["at"] = now
        _closed_cache["rows"] = closed
        return closed

    _closed_cache["at"] = now
    _closed_cache["rows"] = []
    return []
