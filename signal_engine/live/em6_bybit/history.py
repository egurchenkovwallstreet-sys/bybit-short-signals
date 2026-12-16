"""Закрытые сделки EM6/NW: журнал e6b- + PnL/время с Bybit после сброса статистики."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import config
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.store import Em6BybitStore

log = logging.getLogger(__name__)

_closed_cache: dict[str, Any] = {"at": 0.0, "rows": []}
_closed_sync_at: float = 0.0
_CLOSED_SYNC_SEC = 12.0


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
    ej = _parse_entry_json(row)
    opened_at = int(ej.get("entry_fill_ms") or row.get("opened_at") or 0)
    signal_bar_ts = int(ej.get("signal_bar_ts") or 0)
    entry_order_id = str(row.get("entry_order_id") or "")
    out: dict[str, Any] = {
        "trade_id": int(row["id"]) if row.get("id") is not None else None,
        "symbol": str(row.get("symbol") or ""),
        "side": str(row.get("side") or ""),
        "entry_price": float(row.get("entry_price") or 0),
        "exit_price": float(row.get("exit_price") or 0),
        "pnl_usd": round(float(pnl), 4) if pnl is not None else None,
        "roe_pct": round(float(roe), 2) if roe is not None else None,
        "margin": round(margin, 4) if margin > 0 else None,
        "max_roe": round(float(max_roe), 2) if max_roe is not None else None,
        "min_roe": round(float(min_roe), 2) if min_roe is not None else None,
        "opened_at": opened_at,
        "closed_at": int(row.get("closed_at") or 0),
        "exit_reason": str(row.get("exit_reason") or "journal"),
        "source": "journal" if pnl is not None else "local",
        "entry_order_id": entry_order_id,
    }
    if ej:
        out["entry_json"] = ej
    if signal_bar_ts > 0:
        out["signal_bar_ts"] = signal_bar_ts
    return out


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


def resolve_stats_since_ms() -> int:
    """Нижняя граница закрытых сделок (после обнуления статистики / meta)."""
    env = config.em6_bybit_stats_since_ms_env()
    if env > 0:
        return env
    try:
        store = Em6BybitStore()
        conn = store.open()
        try:
            return int(store.ensure_stats_since_ms(conn))
        finally:
            conn.close()
    except Exception:
        log.exception("em6 bybit: stats_since")
        return 0


def filter_nb1_closed_for_stats(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Закрытые NB1 для карточек, таблицы и perf (граница stats_since / reset)."""
    since = resolve_stats_since_ms()
    if since <= 0:
        return list(rows)
    return [r for r in rows if int(r.get("closed_at") or 0) >= since]


def closed_stats_source_from_rows(closed: list[dict[str, Any]]) -> str:
    if not closed:
        return "journal"
    if any(str(r.get("source") or "") == "bybit" for r in closed):
        return "journal_bybit"
    return "journal"


def resolve_wallet_baseline_usd() -> float | None:
    try:
        store = Em6BybitStore()
        conn = store.open()
        try:
            raw = store.get_meta(conn, "wallet_baseline_usdt")
            if raw:
                v = float(raw)
                return v if v > 0 else None
        finally:
            conn.close()
    except Exception:
        log.exception("em6 bybit: wallet baseline")
    return None


def _parse_entry_json(raw: dict[str, Any]) -> dict[str, Any]:
    ej = raw.get("entry_json")
    if isinstance(ej, dict):
        return ej
    if isinstance(ej, str) and ej.strip():
        try:
            return json.loads(ej) or {}
        except Exception:
            return {}
    return {}


_NW_ENTRY_MODES = frozenset(
    {"nw_smoother", "nw_smoothers", "nw_envelope", ""}
)


def _journal_row_is_current_strategy(
    raw: dict[str, Any], stats_since_ms: int
) -> bool:
    opened = int(raw.get("opened_at") or 0)
    closed_at = int(raw.get("closed_at") or 0)
    if stats_since_ms > 0:
        if str(raw.get("status") or "").lower() == "closed":
            ts = closed_at or opened
            if ts < stats_since_ms:
                return False
        elif opened < stats_since_ms:
            return False
    oid = str(raw.get("entry_order_id") or "")
    if oid.startswith("e6b2-"):
        return False
    ej = _parse_entry_json(raw)
    ej_raw = str(raw.get("entry_json") or "")
    if oid.startswith("e6b-"):
        if config.em6_bybit_use_nw_smoother():
            mode = str(ej.get("entry_mode") or "").lower()
            if mode and mode not in _NW_ENTRY_MODES:
                return False
        return True
    if config.em6_bybit_use_nw_smoother():
        mode = str(ej.get("entry_mode") or "").lower()
        if mode in _NW_ENTRY_MODES:
            return True
        if "nw_smoother" in ej_raw or "nw_envelope" in ej_raw:
            return True
    return False


def _exchange_row_matches_strategy(row: dict[str, Any]) -> bool:
    lev = float(row.get("leverage") or config.em6_bybit_leverage())
    target_lev = float(config.em6_bybit_leverage())
    if lev > 0 and abs(lev - target_lev) > 1.5:
        return False
    stats_since = resolve_stats_since_ms()
    closed_at = int(row.get("closed_at") or 0)
    if stats_since > 0 and closed_at >= stats_since:
        # После сброса статистики: на demo только бот с нашим плечом; size/qty в closed PnL часто ≠ 50$.
        return True
    margin = float(row.get("margin") or 0)
    if margin <= 0:
        entry = float(row.get("entry_price") or 0)
        qty = float(row.get("qty") or 0)
        if entry > 0 and qty > 0 and lev > 0:
            margin = qty * entry / lev
    target_m = float(config.em6_bybit_margin_usd())
    if margin > 0 and target_m > 0:
        if abs(margin - target_m) / target_m > 0.55:
            return False
    return True


def journal_closed_rows(*, limit: int = 200) -> list[dict[str, Any]]:
    stats_since = resolve_stats_since_ms()
    try:
        store = Em6BybitStore()
        conn = store.open()
        try:
            raw = store.list_trades(conn, "closed", min(limit * 3, 1500))
            picked: list[dict[str, Any]] = []
            for row in raw:
                r = dict(row)
                if not _journal_row_is_current_strategy(r, stats_since):
                    continue
                picked.append(normalize_journal_closed(r))
            picked = sort_closed_trades_rows(picked)[:limit]
            return picked
        finally:
            conn.close()
    except Exception:
        log.exception("em6 bybit: journal closed")
        return []


def filter_exchange_closed_rows(
    rows: list[dict[str, Any]],
    stats_since_ms: int,
    *,
    symbol_hints: set[str] | None = None,
) -> list[dict[str, Any]]:
    hints = {str(s) for s in (symbol_hints or set()) if s}
    out: list[dict[str, Any]] = []
    for row in rows:
        if stats_since_ms > 0 and int(row.get("closed_at") or 0) < stats_since_ms:
            continue
        sym = str(row.get("symbol") or "")
        if sym and sym in hints:
            out.append(row)
            continue
        if not _exchange_row_matches_strategy(row):
            continue
        out.append(row)
    return out


def sort_closed_trades_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Как Bybit UI: updatedTime закрытия ↓, при равенстве — symbol."""
    return sorted(
        rows,
        key=lambda r: (
            -int(r.get("closed_at") or 0),
            str(r.get("symbol") or ""),
            -float(r.get("entry_price") or 0),
            -float(r.get("pnl_usd") or 0),
            -int(r.get("trade_id") or 0),
        ),
    )


def _closed_key(row: dict[str, Any]) -> str:
    oid = str(row.get("entry_order_id") or "")
    if oid.startswith(("e6b-", "e6b2-", "e6b3-")):
        return f"oid:{oid}"
    tid = row.get("trade_id")
    if tid is not None and str(tid) not in ("", "None"):
        return f"tid:{tid}"
    return (
        f"{row.get('symbol')}|{row.get('closed_at')}|"
        f"{row.get('entry_price')}|{row.get('pnl_usd')}"
    )


def closed_cache_fresh(max_age_sec: float | None = None) -> bool:
    """True если кэш закрытых для dashboard ещё можно не пересчитывать."""
    age = max_age_sec
    if age is None:
        age = float(config.EM6_BYBIT_CLOSED_CACHE_SEC)
    at = float(_closed_cache.get("at") or 0)
    rows = _closed_cache.get("rows") or []
    return bool(rows) and (time.time() - at) < age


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


def normalize_closed_position_side(raw: str) -> str:
    s = str(raw or "").strip().lower()
    if s in ("long", "buy"):
        return "long"
    if s in ("short", "sell"):
        return "short"
    return ""


def _journal_matches_exchange(j: dict[str, Any], ex: dict[str, Any]) -> bool:
    if str(j.get("symbol")) != str(ex.get("symbol")):
        return False
    sj = normalize_closed_position_side(str(j.get("side") or ""))
    se = normalize_closed_position_side(str(ex.get("side") or ""))
    if sj and se and sj != se:
        return False
    ent_j = float(j.get("entry_price") or 0)
    ent_e = float(ex.get("entry_price") or 0)
    if ent_e <= 0 or ent_j <= 0:
        return False
    if abs(ent_j - ent_e) / ent_e > 0.025:
        return False
    jc = int(j.get("closed_at") or 0)
    ec = int(ex.get("closed_at") or 0)
    if jc and ec and abs(jc - ec) > 3_600_000:
        return False
    return True


def _exchange_match_distance(j: dict[str, Any], ex: dict[str, Any]) -> float:
    jc = int(j.get("closed_at") or 0)
    ec = int(ex.get("closed_at") or 0)
    je = float(j.get("entry_price") or 0)
    ee = float(ex.get("entry_price") or 0)
    tdist = float(abs(jc - ec)) if jc and ec else 0.0
    edist = abs(je - ee) / ee * 1_000_000.0 if ee > 0 else 0.0
    return tdist + edist


def _find_best_exchange_match(
    journal_row: dict[str, Any],
    exchange: list[dict[str, Any]],
    used_ex: set[int],
) -> int | None:
    best_i: int | None = None
    best_d: float | None = None
    for i, ex in enumerate(exchange):
        if i in used_ex:
            continue
        if not _journal_matches_exchange(journal_row, ex):
            continue
        dist = _exchange_match_distance(journal_row, ex)
        if best_d is None or dist < best_d:
            best_d = dist
            best_i = i
    return best_i


def _apply_exchange_closed_row(row: dict[str, Any], ex: dict[str, Any]) -> None:
    """PnL/цены/время/сторона — как в get_closed_pnl Bybit."""
    row["closed_at"] = int(ex.get("closed_at") or row.get("closed_at") or 0)
    for key in ("side", "entry_price", "exit_price", "qty", "leverage", "margin"):
        val = ex.get(key)
        if val is None or val == "":
            continue
        row[key] = val
    if ex.get("pnl_usd") is not None:
        row["pnl_usd"] = round(float(ex["pnl_usd"]), 4)
    if ex.get("roe_pct") is not None:
        row["roe_pct"] = ex["roe_pct"]
    row["source"] = "bybit"
    if ex.get("exit_reason"):
        row["exit_reason"] = ex["exit_reason"]


def enrich_exchange_with_journal(
    exchange: list[dict[str, Any]], journal: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Список с биржи, обогащённый exit_reason/max_roe из журнала (legacy)."""
    return enrich_journal_with_exchange(journal, exchange)


def enrich_journal_with_exchange(
    journal: list[dict[str, Any]], exchange: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Сделки бота; PnL и время закрытия — с Bybit при совпадении."""
    if not journal:
        return []
    out: list[dict[str, Any]] = []
    used_ex: set[int] = set()
    for j in journal:
        row = dict(j)
        match_i = _find_best_exchange_match(j, exchange, used_ex)
        if match_i is not None:
            ex = exchange[match_i]
            used_ex.add(match_i)
            _apply_exchange_closed_row(row, ex)
        for key in ("margin", "max_roe", "min_roe", "exit_reason"):
            if j.get(key) is not None and (row.get(key) in (None, "", 0)):
                row[key] = j[key]
        out.append(row)
    if exchange:
        used_ex2: set[int] = set()
        for row in out:
            if row.get("pnl_usd") is not None:
                continue
            match_i = _find_best_exchange_match(row, exchange, used_ex2)
            if match_i is None:
                continue
            used_ex2.add(match_i)
            _apply_exchange_closed_row(row, exchange[match_i])
    return sort_closed_trades_rows(out)


def merge_journal_and_exchange(
    journal: list[dict[str, Any]], exchange: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Legacy: журнал + обогащение с биржи (без сирот с биржи)."""
    return enrich_journal_with_exchange(journal, exchange)


def infer_strategy_line(
    row: dict[str, Any], broker: Em6BybitBroker | None = None
) -> str:
    if str(row.get("strategy_line") or "") == "nb2":
        return "nb2"
    if str(row.get("source") or "") == "nb2_journal":
        return "nb2"
    oid = str(row.get("entry_order_id") or "")
    if oid.startswith("e6b2-"):
        return "nb2"
    if oid.startswith("e6b-"):
        return "nb1"
    ej = row.get("entry_json")
    if isinstance(ej, str) and ej.strip():
        try:
            ej = json.loads(ej) or {}
        except json.JSONDecodeError:
            ej = {}
    if isinstance(ej, dict) and str(ej.get("strategy_line") or "") == "nb2":
        return "nb2"
    if broker and broker.api_available():
        sym = str(row.get("symbol") or "")
        closed_ms = int(row.get("closed_at") or 0)
        opened_ms = int(row.get("opened_at") or 0)
        center = closed_ms if closed_ms > 0 else opened_ms
        if sym and center > 0:
            link = broker.find_latest_e6b_entry_link(
                sym, center_ms=center, window_ms=7 * 86_400_000
            )
            if link.startswith("e6b2-"):
                return "nb2"
            if link.startswith("e6b-"):
                return "nb1"
    return "nb1"


def _apply_journal_meta_to_closed(
    row: dict[str, Any], journal_row: dict[str, Any]
) -> None:
    if journal_row.get("exit_reason"):
        row["exit_reason"] = journal_row["exit_reason"]
    for k in ("max_roe", "min_roe", "entry_order_id", "entry_json", "trade_id"):
        if journal_row.get(k) not in (None, "", 0):
            row[k] = journal_row[k]
    if journal_row.get("opened_at"):
        row["opened_at"] = journal_row["opened_at"]


def _merge_dashboard_exchange_first(
    journal: list[dict[str, Any]],
    exchange: list[dict[str, Any]],
    *,
    stats_since_ms: int,
    broker: Em6BybitBroker | None = None,
) -> list[dict[str, Any]]:
    """После сброса: PnL только с Bybit; журнал — метаданные без дублей."""
    used_j: set[int] = set()
    out: list[dict[str, Any]] = []
    for ex in exchange:
        if stats_since_ms > 0 and int(ex.get("closed_at") or 0) < stats_since_ms:
            continue
        row = dict(ex)
        row["source"] = "bybit"
        best_j: int | None = None
        best_d: float | None = None
        for i, j in enumerate(journal):
            if i in used_j:
                continue
            if not _journal_matches_exchange(j, ex):
                continue
            dist = _exchange_match_distance(j, ex)
            if best_d is None or dist < best_d:
                best_d = dist
                best_j = i
        if best_j is not None:
            used_j.add(best_j)
            _apply_journal_meta_to_closed(row, journal[best_j])
        row["strategy_line"] = infer_strategy_line(row, broker)
        out.append(row)
    for i, j in enumerate(journal):
        if i in used_j:
            continue
        if stats_since_ms > 0 and int(j.get("closed_at") or 0) < stats_since_ms:
            continue
        oid = str(j.get("entry_order_id") or "")
        if not (oid.startswith("e6b-") or oid.startswith("e6b2-")):
            continue
        if j.get("pnl_usd") is None:
            continue
        row = dict(j)
        row.setdefault("source", "local")
        row["strategy_line"] = infer_strategy_line(row, broker)
        out.append(row)
    return sort_closed_trades_rows(out)


def merge_dashboard_closed(
    journal: list[dict[str, Any]],
    exchange: list[dict[str, Any]],
    *,
    broker: Em6BybitBroker | None = None,
) -> list[dict[str, Any]]:
    """Закрытые для UI/статистики: PnL с Bybit + мета журнала; все сделки бота с Demo."""
    stats_since = resolve_stats_since_ms()
    if stats_since > 0 and exchange:
        return _merge_dashboard_exchange_first(
            journal, exchange, stats_since_ms=stats_since, broker=broker
        )
    enriched = enrich_journal_with_exchange(journal, exchange)
    seen: set[str] = set()
    for r in enriched:
        if r.get("pnl_usd") is not None:
            seen.add(_closed_key(r))

    out: list[dict[str, Any]] = list(enriched)
    for ex in exchange:
        key = _closed_key(ex)
        if key in seen:
            continue
        row = dict(ex)
        row["source"] = "bybit"
        matched: dict[str, Any] | None = None
        for j in journal:
            if _journal_matches_exchange(j, ex):
                matched = j
                break
        if matched:
            _apply_journal_meta_to_closed(row, matched)
        line = infer_strategy_line(row, broker)
        row["strategy_line"] = line
        if line == "nb2":
            row.setdefault("source", "bybit")
        out.append(row)
        seen.add(key)

    for row in out:
        row["strategy_line"] = infer_strategy_line(row, broker)

    return sort_closed_trades_rows(out)


def closed_row_awaiting_exchange(row: dict[str, Any]) -> bool:
    return row.get("pnl_usd") is None or str(
        row.get("exit_reason") or ""
    ).endswith("_await_exchange")


def closed_rows_breakdown(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Сколько закрытых уже в статистике vs ждут PnL с биржи."""
    pending = 0
    synced = 0
    for r in rows:
        if closed_row_awaiting_exchange(r):
            pending += 1
        else:
            synced += 1
    return {
        "closed_trades_synced": synced,
        "closed_trades_pending": pending,
        "closed_trades_listed": len(rows),
    }


def _synced_closed_rows(closed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in closed if not closed_row_awaiting_exchange(r)]


def moscow_week_open_key(now_ms: int) -> str:
    _, week0, _ = _moscow_period_starts_ms(now_ms)
    return moscow_date_key(week0)


def moscow_month_open_key(now_ms: int) -> str:
    return moscow_date_key(now_ms)[:7]


def ensure_period_equity_snapshots(
    equity: float,
    *,
    now_ms: int | None = None,
    scope: str = "",
) -> dict[str, float]:
    """Equity на старте дня/недели/месяца (МСК); не пересчитывается каждый merge."""
    eq = round(float(equity), 2)
    if eq <= 0:
        return {"day": 0.0, "week": 0.0, "month": 0.0}
    now_ms = now_ms or int(time.time() * 1000)
    scope_mid = f"_{scope}" if scope else ""
    keys = {
        "day": f"wallet_equity_msk_day_open{scope_mid}:{moscow_date_key(now_ms)}",
        "week": f"wallet_equity_msk_week_open{scope_mid}:{moscow_week_open_key(now_ms)}",
        "month": f"wallet_equity_msk_month_open{scope_mid}:{moscow_month_open_key(now_ms)}",
    }
    store = Em6BybitStore()
    conn = store.open()
    out: dict[str, float] = {}
    try:
        for name, key in keys.items():
            raw = store.get_meta(conn, key)
            if raw is None:
                store.set_meta(conn, key, f"{eq:.2f}")
                conn.commit()
                out[name] = eq
            else:
                try:
                    out[name] = round(float(raw), 2)
                except (TypeError, ValueError):
                    store.set_meta(conn, key, f"{eq:.2f}")
                    conn.commit()
                    out[name] = eq
        return out
    finally:
        conn.close()


def ensure_period_unreal_snapshots(
    unreal: float,
    *,
    now_ms: int | None = None,
    scope: str = "",
) -> dict[str, float]:
    """uPnL на старте дня/недели/месяца (МСК) для живой доходности периода."""
    u = round(float(unreal), 2)
    now_ms = now_ms or int(time.time() * 1000)
    scope_mid = f"_{scope}" if scope else ""
    keys = {
        "day": f"wallet_unreal_msk_day_open{scope_mid}:{moscow_date_key(now_ms)}",
        "week": f"wallet_unreal_msk_week_open{scope_mid}:{moscow_week_open_key(now_ms)}",
        "month": f"wallet_unreal_msk_month_open{scope_mid}:{moscow_month_open_key(now_ms)}",
    }
    store = Em6BybitStore()
    conn = store.open()
    out: dict[str, float] = {}
    try:
        for name, key in keys.items():
            raw = store.get_meta(conn, key)
            if raw is None:
                store.set_meta(conn, key, f"{u:.2f}")
                out[name] = u
            else:
                try:
                    out[name] = round(float(raw), 2)
                except (TypeError, ValueError):
                    store.set_meta(conn, key, f"{u:.2f}")
                    out[name] = u
        return out
    finally:
        conn.close()


def moscow_date_key(now_ms: int) -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Europe/Moscow")
    now = datetime.fromtimestamp(now_ms / 1000.0, tz=tz)
    return now.strftime("%Y-%m-%d")


def _day_realized_pnl_usd(summary: dict[str, Any]) -> float:
    day = (summary.get("performance") or {}).get("day") or {}
    if day.get("realized_pnl_usd") is not None:
        return float(day.get("realized_pnl_usd") or 0)
    return float(day.get("pnl_usd") or 0)


def attach_wallet_equity_period_baselines(
    summary: dict[str, Any],
    equity: float,
    *,
    now_ms: int | None = None,
) -> None:
    """Зафиксированный equity на старте периода (meta), не «eq − realized» каждый тик."""
    eq = round(float(equity), 2)
    if eq <= 0:
        return
    now_ms = now_ms or int(time.time() * 1000)
    period_eq = ensure_period_equity_snapshots(eq, now_ms=now_ms)
    for name in ("day", "week", "month"):
        summary[f"wallet_equity_{name}_baseline"] = period_eq.get(name, eq)
    day_base = float(summary.get("wallet_equity_day_baseline") or eq)
    summary["wallet_equity_day_delta"] = round(eq - day_base, 2)


# alias для старых импортов
attach_wallet_equity_day_baseline = attach_wallet_equity_period_baselines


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
    stats_epoch_ms: int = 0,
    wallet_baseline_usd: float | None = None,
    wallet_equity_usd: float | None = None,
    period_unreal_open: dict[str, float] | None = None,
) -> dict[str, dict[str, float]]:
    """Доходность: день/нед/мес — реализ. + текущий uPnL; всего — equity − baseline."""
    now_ms = now_ms or int(time.time() * 1000)
    rows = _synced_closed_rows(closed)
    if stats_epoch_ms > 0:
        rows = [
            r
            for r in rows
            if int(r.get("closed_at") or 0) >= stats_epoch_ms
        ]
    day0, week0, month0 = _moscow_period_starts_ms(now_ms)
    u = round(float(unrealized), 2)
    epoch = max(int(stats_epoch_ms), 0)
    if epoch > 0:
        day0 = max(day0, epoch)
        week0 = max(week0, epoch)
        month0 = max(month0, epoch)

    def pack_period(
        since_ms: int | None,
        pnl: float,
        *,
        session_total: bool = False,
        period_name: str | None = None,
    ) -> dict[str, float | int | bool | None]:
        subset = _rows_closed_since(rows, since_ms)
        pf, pf_inf = _profit_factor_stats(subset)
        wins = sum(1 for r in subset if float(r.get("pnl_usd") or 0) > 0)
        n = len(subset)
        realized = round(float(pnl), 2)
        session_pnl: float | None = None
        u_delta = 0.0
        u0 = 0.0
        if session_total and wallet_baseline_usd and wallet_equity_usd:
            session_pnl = round(float(wallet_equity_usd) - float(wallet_baseline_usd), 2)
            pnl_show = session_pnl
            base = float(wallet_baseline_usd)
            ret = round(100.0 * pnl_show / base, 2) if base > 0 else 0.0
        elif (
            period_name
            and period_unreal_open is not None
            and wallet_equity_usd is not None
        ):
            u0 = round(float(period_unreal_open.get(period_name, u)), 2)
            u_delta = round(u, 2)
            pnl_show = round(realized + u_delta, 2)
            base = round(float(wallet_equity_usd) - pnl_show, 2)
            if base <= 1e-6:
                base = float(wallet_baseline_usd or wallet_usdt or 1.0)
            ret = round(100.0 * pnl_show / base, 2) if base > 0 else 0.0
        else:
            pnl_show = realized
            ret = _period_return_pct(
                pnl_show, wallet_baseline_usd or wallet_usdt, 0.0
            )
        out: dict[str, float | int | bool | None] = {
            "pnl_usd": pnl_show,
            "realized_pnl_usd": realized,
            "unrealised_pnl_usd": u_delta if period_name else (u if session_total else 0.0),
            "return_pct": ret,
            "profit_factor": pf,
            "profit_factor_infinite": pf_inf,
            "closed_trades": n,
            "win_rate": round(100.0 * wins / n, 1) if n else 0.0,
        }
        if period_name and period_unreal_open is not None:
            out["unreal_open_usd"] = u0
        if session_pnl is not None:
            out["session_pnl_usd"] = session_pnl
        return out

    pnl_day = round(sum(float(r.get("pnl_usd") or 0) for r in _rows_closed_since(rows, day0)), 2)
    pnl_week = round(sum(float(r.get("pnl_usd") or 0) for r in _rows_closed_since(rows, week0)), 2)
    pnl_month = round(sum(float(r.get("pnl_usd") or 0) for r in _rows_closed_since(rows, month0)), 2)
    pnl_epoch = round(sum(float(r.get("pnl_usd") or 0) for r in rows), 2)
    return {
        "day": pack_period(day0, pnl_day, period_name="day"),
        "week": pack_period(week0, pnl_week, period_name="week"),
        "month": pack_period(month0, pnl_month, period_name="month"),
        "total": pack_period(None, pnl_epoch, session_total=True),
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


def sync_closed_journal_from_exchange(broker: Em6BybitBroker, *, force: bool = False) -> int:
    """Журнал NB1+NB2: PnL/время закрытия с Bybit (без новых входов)."""
    global _closed_sync_at
    if not broker.api_available():
        return 0
    now = time.time()
    if not force and now - _closed_sync_at < _CLOSED_SYNC_SEC:
        return 0
    _closed_sync_at = now
    from signal_engine.live.em6_bybit.closed_sync import (
        reconcile_journal_with_exchange,
        sync_orphan_bot_closed_from_exchange,
        sync_pending_closed_pnl,
    )
    from signal_engine.live.em6_bybit.nb2_store import Nb2Store

    updated = 0
    try:
        store = Em6BybitStore()
        nb2_store = Nb2Store()
        conn = store.open()
        try:
            updated += reconcile_journal_with_exchange(
                broker, store, nb2_store, conn
            )
            updated += sync_pending_closed_pnl(broker, store, conn, limit=500)
            updated += sync_pending_closed_pnl(broker, nb2_store, conn, limit=500)
            updated += sync_orphan_bot_closed_from_exchange(
                broker, store, nb2_store, conn, limit=300
            )
        finally:
            conn.close()
    except Exception:
        log.exception("em6 bybit: sync closed from exchange")
    if updated:
        invalidate_closed_cache()
    return updated


def load_closed_for_dashboard(
    broker: Em6BybitBroker,
    *,
    symbol_hints: list[str] | None = None,
    limit: int = 200,
    start_days: int | None = None,
    for_stats: bool = False,
    sync_journal: bool = True,
) -> list[dict[str, Any]]:
    """Закрытые NW: Bybit closed PnL ≥ stats_since + ~50$×10, плюс журнал e6b-."""
    del for_stats
    lim = min(max(1, limit), 500)
    stats_since = resolve_stats_since_ms()
    cache_sec = float(config.EM6_BYBIT_CLOSED_CACHE_SEC)
    now = time.time()
    if (
        _closed_cache["rows"]
        and now - float(_closed_cache["at"]) < cache_sec
    ):
        return list(_closed_cache["rows"])[:lim]

    if sync_journal:
        sync_closed_journal_from_exchange(broker)
    journal = journal_closed_rows(limit=min(lim * 3, 1500))

    exchange: list[dict[str, Any]] = []
    if broker.api_available():
        if start_days is not None:
            window_ms = start_days * 86400 * 1000
        else:
            window_ms = max(
                int(time.time() * 1000) - stats_since, 3_600_000
            )
        start_ms = int(time.time() * 1000) - window_ms
        if stats_since > start_ms:
            start_ms = stats_since
        try:
            raw_ex = broker.list_recent_closed_pnl(
                start_ms=start_ms,
                limit=max(lim, 500),
                symbols=None,
            )
            exchange = filter_exchange_closed_rows(
                raw_ex, stats_since, symbol_hints=None
            )
            for row in exchange:
                if row.get("margin") is None and float(row.get("entry_price") or 0) > 0:
                    lev = float(row.get("leverage") or config.em6_bybit_leverage())
                    qty = float(row.get("qty") or 0)
                    if lev > 0 and qty > 0:
                        m = qty * float(row["entry_price"]) / lev
                        row["margin"] = round(m, 4)
        except Exception:
            log.exception("em6 bybit: exchange closed pnl")

    closed = merge_dashboard_closed(journal, exchange, broker=broker)
    closed = _merge_nb2_closed_into_dashboard(closed, stats_since)
    closed = closed[:lim]
    _closed_cache["at"] = now
    _closed_cache["rows"] = closed
    return closed


def _merge_nb2_closed_into_dashboard(
    closed: list[dict[str, Any]], stats_since_ms: int
) -> list[dict[str, Any]]:
    """Закрытые NB2 из отдельного журнала — в общую статистику UI."""
    if not config.em6_nb2_enabled():
        return closed
    from signal_engine.live.em6_bybit.nb2_stats import nb2_closed_rows

    try:
        nb2_rows = nb2_closed_rows(limit=500)
    except Exception:
        log.exception("em6 bybit: nb2 closed for dashboard")
        return closed
    from signal_engine.live.em6_bybit.nb2_stats import resolve_nb2_stats_since_ms

    nb2_since = resolve_nb2_stats_since_ms()
    if nb2_since > 0:
        nb2_rows = [
            r for r in nb2_rows if int(r.get("closed_at") or 0) >= nb2_since
        ]
    if not nb2_rows:
        return closed
    out = [dict(r) for r in closed]
    if stats_since_ms > 0:
        used_out: set[int] = set()
        matched_nb2: set[int] = set()
        for j_idx, row in enumerate(nb2_rows):
            best_i: int | None = None
            best_d: float | None = None
            for i, cur in enumerate(out):
                if i in used_out:
                    continue
                if not _journal_matches_exchange(row, cur):
                    continue
                dist = _exchange_match_distance(row, cur)
                if best_d is None or dist < best_d:
                    best_d = dist
                    best_i = i
            if best_i is None:
                continue
            used_out.add(best_i)
            matched_nb2.add(j_idx)
            cur = out[best_i]
            cur["strategy_line"] = "nb2"
            cur["source"] = "bybit"
            if row.get("entry_order_id"):
                cur["entry_order_id"] = row["entry_order_id"]
            if row.get("entry_json"):
                cur["entry_json"] = row["entry_json"]
            if row.get("trade_id") is not None:
                cur["trade_id"] = row["trade_id"]
            for meta in ("max_roe", "min_roe"):
                if row.get(meta) is not None:
                    cur[meta] = row[meta]
        for j_idx, row in enumerate(nb2_rows):
            if j_idx in matched_nb2:
                continue
            if str(row.get("source") or "") != "bybit":
                continue
            extra = dict(row)
            extra["strategy_line"] = "nb2"
            out.append(extra)
        return sort_closed_trades_rows(out)
    by_key: dict[str, dict[str, Any]] = {_closed_key(r): dict(r) for r in closed}
    for row in nb2_rows:
        key = _closed_key(row)
        if key in by_key:
            cur = by_key[key]
            if cur.get("pnl_usd") is None and row.get("pnl_usd") is not None:
                cur["pnl_usd"] = row["pnl_usd"]
            cur.setdefault("strategy_line", "nb2")
            if row.get("entry_order_id") and not cur.get("entry_order_id"):
                cur["entry_order_id"] = row["entry_order_id"]
            continue
        dup = False
        for cur in by_key.values():
            if _journal_matches_exchange(cur, row) or _journal_matches_exchange(row, cur):
                if cur.get("pnl_usd") is None and row.get("pnl_usd") is not None:
                    cur["pnl_usd"] = row["pnl_usd"]
                cur.setdefault("strategy_line", "nb2")
                dup = True
                break
        if not dup:
            r = dict(row)
            r["strategy_line"] = "nb2"
            by_key[key] = r
    return sort_closed_trades_rows(list(by_key.values()))
