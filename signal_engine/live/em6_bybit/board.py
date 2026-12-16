"""Снимок вкладки NW Bybit: биржа + претенденты только из движка (без EMA60)."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import config
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.history import (
    attach_wallet_equity_day_baseline,
    closed_stats_source_from_rows,
    ensure_period_unreal_snapshots,
    load_closed_for_dashboard,
    performance_periods,
    resolve_stats_since_ms,
    resolve_wallet_baseline_usd,
    summary_from_closed,
)
from signal_engine.live.em6_bybit.stops import (
    chart_stop_line_price,
    em6_bybit_display_trail_fields,
    em6_bybit_initial_trail_roe_pct,
    em6_bybit_ladder_trail_gap_candidate,
    em6_bybit_stop_rule_text,
    trail_roe_pct_from_trailing_distance,
)
from signal_engine.live.em6_bybit.entry_time import display_entry_ms_for_open
from signal_engine.live.em6_bybit.store import Em6BybitStore

log = logging.getLogger(__name__)


def wallet_equity_usdt(
    wallet_bal: float,
    unrealized: float,
    wallet: dict[str, float] | None = None,
) -> float:
    computed = round(float(wallet_bal) + float(unrealized), 2)
    if wallet:
        api = float(
            wallet.get("equity_usdt") or wallet.get("equity") or 0
        )
        if api > 0:
            base = max(abs(computed), abs(float(wallet_bal)), 1.0)
            if abs(api - computed) / base <= 0.2:
                return round(api, 2)
    return computed


def _attach_wallet_and_performance(
    summary: dict[str, Any],
    closed: list[dict[str, Any]],
    *,
    wallet: dict[str, float] | None = None,
) -> None:
    unreal = float(summary.get("total_unrealised_pnl") or 0)
    wallet_bal = float(summary.get("wallet_usdt") or 0)
    if wallet:
        wallet_bal = round(
            float(
                wallet.get("wallet_balance_usdt")
                or wallet.get("available")
                or wallet_bal
                or 0
            ),
            2,
        )
        summary["wallet_usdt"] = wallet_bal
        summary["wallet_available"] = round(float(wallet.get("available") or 0), 2)
    if wallet_bal <= 0:
        wallet_bal = float(summary.get("wallet_available") or 0)
        if wallet_bal > 0:
            summary["wallet_usdt"] = round(wallet_bal, 2)
            wallet_bal = float(summary["wallet_usdt"])
    summary["wallet_equity"] = wallet_equity_usdt(wallet_bal, unreal, wallet)
    equity = float(summary["wallet_equity"] or wallet_bal + unreal)
    baseline = resolve_wallet_baseline_usd()
    epoch = resolve_stats_since_ms()
    if baseline is not None and baseline > 0:
        summary["wallet_baseline_usdt"] = round(float(baseline), 2)
    try:
        period_u0 = ensure_period_unreal_snapshots(unreal)
        summary["period_unreal_open"] = period_u0
        summary["performance"] = performance_periods(
            closed,
            wallet_usdt=wallet_bal,
            unrealized=unreal,
            stats_epoch_ms=epoch,
            wallet_baseline_usd=baseline,
            wallet_equity_usd=equity,
            period_unreal_open=period_u0,
        )
        if baseline is not None and baseline > 0:
            summary["session_pnl_usd"] = round(equity - float(baseline), 2)
        else:
            total_perf = summary["performance"].get("total") or {}
            summary["session_pnl_usd"] = float(total_perf.get("session_pnl_usd") or 0) or None
    except Exception:
        log.exception("em6 bybit: performance periods")
    try:
        attach_wallet_equity_day_baseline(summary, equity)
    except Exception:
        log.exception("em6 bybit: equity day baseline")


def _entry_json_dict(row: dict[str, Any]) -> dict[str, Any]:
    ej = row.get("entry_json")
    if isinstance(ej, str):
        try:
            return json.loads(ej) or {}
        except Exception:
            return {}
    return ej if isinstance(ej, dict) else {}


def row_is_nb3_trade(row: dict[str, Any]) -> bool:
    line = str(row.get("strategy_line") or "")
    if line == "nb3":
        return True
    if str(row.get("source") or "") == "nb3_journal":
        return True
    oid = str(row.get("entry_order_id") or "")
    if oid.startswith("e6b3-"):
        return True
    ej = _entry_json_dict(row)
    return str(ej.get("strategy_line") or "") == "nb3"


def _nb2_journal_legs_for_ui() -> list[dict[str, Any]]:
    if not config.em6_nb2_enabled():
        return []
    try:
        from signal_engine.live.em6_bybit.nb2_store import Nb2Store

        store = Nb2Store()
        conn = store.open()
        try:
            legs: list[dict[str, Any]] = []
            for status in ("open", "closed"):
                for row in store.list_trades(conn, status, 80):
                    r = dict(row)
                    ej = _entry_json_dict(r)
                    opened = int(ej.get("entry_fill_ms") or r.get("opened_at") or 0)
                    legs.append(
                        {
                            "symbol": str(r.get("symbol") or ""),
                            "side": str(r.get("side") or ""),
                            "entry_price": float(r.get("entry_price") or 0),
                            "opened_at": opened,
                            "status": status,
                            "trade_id": int(r["id"]),
                        }
                    )
            return legs
        finally:
            conn.close()
    except Exception:
        log.exception("em6 bybit: nb2 journal legs for ui")
        return []


def _same_physical_leg(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if str(a.get("symbol") or "") != str(b.get("symbol") or ""):
        return False
    if str(a.get("side") or "") != str(b.get("side") or ""):
        return False
    ea = float(a.get("entry_price") or 0)
    eb = float(b.get("entry_price") or 0)
    if ea > 0 and eb > 0 and abs(ea - eb) / ea > _OPEN_ENTRY_ALIGN_REL:
        return False
    ta = int(a.get("opened_at") or 0)
    tb = int(b.get("opened_at") or 0)
    if ta > 0 and tb > 0 and abs(ta - tb) > 3 * 60_000:
        return False
    return True


def row_is_nb2_trade(
    row: dict[str, Any], *, nb2_legs: list[dict[str, Any]] | None = None
) -> bool:
    if row_is_nb3_trade(row):
        return False
    ej = _entry_json_dict(row)
    legs = nb2_legs if nb2_legs is not None else _nb2_journal_legs_for_ui()
    probe = {
        "symbol": str(row.get("symbol") or ""),
        "side": str(row.get("side") or ""),
        "entry_price": float(row.get("entry_price") or 0),
        "opened_at": int(
            ej.get("entry_fill_ms") or row.get("opened_at") or row.get("closed_at") or 0
        ),
    }
    for leg in legs:
        if _same_physical_leg(probe, leg):
            return True
    line = str(row.get("strategy_line") or "")
    if line == "nb2":
        return True
    if line == "nb1":
        return False
    if str(row.get("source") or "") == "nb2_journal":
        return True
    oid = str(row.get("entry_order_id") or "")
    if oid.startswith("e6b2-"):
        return True
    if str(ej.get("strategy_line") or "") == "nb2":
        return True
    logic = str(ej.get("entry_logic") or "")
    if logic.startswith("nv2_"):
        return True
    return False


def _linear_positions_with_retry(broker: Em6BybitBroker, *, attempts: int = 3) -> list[dict[str, Any]]:
    last: list[dict[str, Any]] = []
    for i in range(max(1, attempts)):
        try:
            last = broker.linear_positions()
            if last:
                return last
        except Exception:
            log.exception("em6 bybit linear_positions attempt %s", i + 1)
        if i + 1 < attempts:
            time.sleep(0.2)
    return last


def _dedupe_open_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_sym: dict[str, dict[str, Any]] = {}
    for r in rows:
        sym = str(r.get("symbol") or "")
        if sym:
            by_sym[sym] = r
    return list(by_sym.values())


def filter_open_rows_superseded_by_closed(
    open_rows: list[dict[str, Any]],
    closed_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Убрать «зависшие» open, если та же монета уже в closed (другая сделка — opened_at позже)."""
    latest_close_ms: dict[str, int] = {}
    for r in closed_rows or []:
        sym = str(r.get("symbol") or "")
        if not sym:
            continue
        reason = str(r.get("exit_reason") or "")
        if r.get("pnl_usd") is None and reason.endswith("_await_exchange"):
            continue
        ca = int(r.get("closed_at") or 0)
        if ca > latest_close_ms.get(sym, 0):
            latest_close_ms[sym] = ca
    if not latest_close_ms:
        return list(open_rows or [])
    kept: list[dict[str, Any]] = []
    for r in open_rows or []:
        sym = str(r.get("symbol") or "")
        oa = int(r.get("opened_at") or 0)
        lc = latest_close_ms.get(sym, 0)
        if lc > 0 and oa > 0 and oa <= lc:
            continue
        kept.append(r)
    return kept


def _split_snapshot_trades(data: dict[str, Any]) -> None:
    """NB1/NB2 таблицы для UI: не смешивать линии после merge с биржей."""
    from signal_engine.live.em6_bybit.history import _closed_key
    from signal_engine.live.em6_bybit.nb2_stats import nb2_summary_stats

    closed_for_filter = list(data.get("closed_trades") or []) + list(
        data.get("nb2_closed_trades") or []
    )
    all_open = _dedupe_open_rows(
        filter_open_rows_superseded_by_closed(
            list(data.get("open_trades") or [])
            + list(data.get("nb2_open_trades") or []),
            closed_for_filter,
        )
    )
    nb1_open: list[dict[str, Any]] = []
    nb2_open: list[dict[str, Any]] = []
    nb2_live = config.em6_nb2_enabled()
    nb2_legs = _nb2_journal_legs_for_ui() if nb2_live else []
    for r in all_open:
        if row_is_nb3_trade(r):
            continue
        if row_is_nb2_trade(r, nb2_legs=nb2_legs):
            if nb2_live:
                r = dict(r)
                r.setdefault("strategy_line", "nb2")
                nb2_open.append(r)
            continue
        nb1_open.append(r)
    data["open_trades"] = nb1_open
    data["nb2_open_trades"] = nb2_open if nb2_live else []

    nb1_closed_map: dict[str, dict[str, Any]] = {}
    nb2_closed_map: dict[str, dict[str, Any]] = {}
    for r in list(data.get("closed_trades") or []) + list(
        data.get("nb2_closed_trades") or []
    ) + list(data.get("nb3_closed_trades") or []):
        if row_is_nb3_trade(r):
            continue
        key = _closed_key(r)
        if row_is_nb2_trade(r, nb2_legs=nb2_legs):
            if nb2_live:
                rc = dict(r)
                rc.setdefault("strategy_line", "nb2")
                nb2_closed_map[key] = rc
            continue
        nb1_closed_map[key] = r
    nb1_closed: list[dict[str, Any]] = list(nb1_closed_map.values())
    nb2_closed: list[dict[str, Any]] = list(nb2_closed_map.values())
    nb1_closed.sort(
        key=lambda r: (
            -(int(r.get("closed_at") or 0)),
            str(r.get("symbol") or ""),
        )
    )
    nb2_closed.sort(
        key=lambda r: (
            -(int(r.get("closed_at") or 0)),
            str(r.get("symbol") or ""),
        )
    )
    from signal_engine.live.em6_bybit.history import filter_nb1_closed_for_stats
    from signal_engine.live.em6_bybit.nb2_stats import (
        filter_nb2_closed_for_stats,
        resolve_nb2_stats_since_ms,
    )

    nb1_for_stats = filter_nb1_closed_for_stats(nb1_closed)
    nb2_for_stats = filter_nb2_closed_for_stats(nb2_closed) if nb2_live else []
    data["closed_trades"] = nb1_for_stats[:200]
    data["nb2_closed_trades"] = nb2_for_stats[:200] if nb2_live else []
    if not nb2_live:
        data["nb2_candidates"] = []
        data["nb2_columns"] = []
    data["nb3_candidates"] = []
    data["nb3_candidate_columns"] = []
    data["nb3_open_trades"] = []
    data["nb3_closed_trades"] = []
    nb3_live = False

    summ = data.setdefault("summary", {})
    summ["nb2_enabled"] = nb2_live
    summ["nb3_enabled"] = config.em6_nb3_enabled()
    summ["nb1_open_trades"] = len(nb1_open)
    summ["nb2_open_trades"] = len(nb2_open) if nb2_live else 0
    from signal_engine.live.em6_bybit.history import closed_rows_breakdown

    nb1_stats = summary_from_closed(nb1_for_stats)
    nb2_stats = nb2_summary_stats(nb2_for_stats) if nb2_live else {}
    nb1_brk = closed_rows_breakdown(nb1_for_stats)
    nb2_brk = closed_rows_breakdown(nb2_for_stats) if nb2_live else {}
    summ["nb1_closed_trades"] = nb1_stats.get("closed_trades")
    summ["nb1_closed_trades_pending"] = nb1_brk["closed_trades_pending"]
    summ["nb2_closed_trades"] = nb2_stats.get("closed_trades")
    summ["nb2_closed_trades_pending"] = nb2_brk.get("closed_trades_pending", 0)
    summ["nb1_pnl_closed"] = nb1_stats.get("total_pnl_closed")
    summ["nb2_pnl_closed"] = nb2_stats.get("total_pnl_closed")
    summ["nb1_unrealised_pnl"] = round(
        sum(float(r.get("unrealised_pnl") or 0) for r in nb1_open), 2
    )
    summ["nb2_unrealised_pnl"] = round(
        sum(float(r.get("unrealised_pnl") or 0) for r in nb2_open), 2
    )
    wallet_bal = float(summ.get("wallet_usdt") or 0)
    u_nb1 = float(summ.get("nb1_unrealised_pnl") or 0)
    u_nb2 = float(summ.get("nb2_unrealised_pnl") or 0)
    equity = float(summ.get("wallet_equity") or 0)
    if equity <= 0:
        equity = round(wallet_bal + u_nb1 + u_nb2, 2)
    p0_nb1 = ensure_period_unreal_snapshots(u_nb1, scope="nb1")
    summ["nb1_period_unreal_open"] = p0_nb1
    summ["nb1_performance"] = performance_periods(
        nb1_for_stats,
        wallet_usdt=wallet_bal,
        unrealized=u_nb1,
        stats_epoch_ms=resolve_stats_since_ms(),
        wallet_equity_usd=equity,
        period_unreal_open=p0_nb1,
    )
    if nb2_live:
        p0_nb2 = ensure_period_unreal_snapshots(u_nb2, scope="nb2")
        summ["nb2_period_unreal_open"] = p0_nb2
        summ["nb2_performance"] = performance_periods(
            nb2_for_stats,
            wallet_usdt=wallet_bal,
            unrealized=u_nb2,
            stats_epoch_ms=resolve_nb2_stats_since_ms(),
            wallet_equity_usd=equity,
            period_unreal_open=p0_nb2,
        )
    else:
        summ.pop("nb2_performance", None)
        summ["nb2_open_trades"] = 0
        summ["nb2_closed_trades"] = 0
        summ["nb2_pnl_closed"] = 0
        summ["nb2_unrealised_pnl"] = 0
    summ.update(summary_from_closed(nb1_for_stats))
    summ["closed_trades"] = int(nb1_stats.get("closed_trades") or 0)
    summ["closed_trades_pending"] = int(nb1_brk.get("closed_trades_pending") or 0)
    summ["total_pnl_closed"] = round(float(summ.get("nb1_pnl_closed") or 0), 2)
    summ["open_trades"] = len(nb1_open)
    summ["total_unrealised_pnl"] = round(float(summ.get("nb1_unrealised_pnl") or 0), 2)
    perf_nb1 = summ.get("nb1_performance") or {}
    if perf_nb1:
        summ["performance"] = perf_nb1
    p0 = summ.get("nb1_period_unreal_open")
    if p0:
        summ["period_unreal_open"] = p0


def _apply_stop_rule_label(row: dict[str, Any]) -> None:
    ej = _entry_json_dict(row)
    max_roe = float(row.get("max_roe") or 0)
    trail_dist = float(row.get("trailing_stop") or 0)
    trail_pack = em6_bybit_display_trail_fields(row, max_roe=max_roe)
    row["stop_hint"] = em6_bybit_stop_rule_text(
        gap_roe=float(trail_pack["gap_roe"]),
        max_roe=max_roe,
        trailing_active=trail_dist > 0,
        be_armed=bool(ej.get("be_plus_armed")),
        stoch_trail_armed=bool(ej.get("stoch_trail_armed")),
    )


def _summary_label() -> str:
    if config.em6_bybit_use_nw_smoother():
        return "NW Smoothers · Bybit Demo · 1h"
    if config.em6_bybit_use_nw_entry():
        return "NW · Bybit Demo · 1h"
    return "Bybit Demo"


def _open_rows_from_positions(positions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pos in positions:
        entry = float(pos["avg_price"])
        mark = float(pos["mark_price"])
        qty = float(pos["size"])
        lev = float(pos.get("leverage") or config.em6_bybit_leverage())
        im = float(pos.get("position_im") or 0)
        margin = im if im > 0 else (qty * entry / lev if lev else 0.0)
        pv = float(pos.get("position_value") or 0)
        notional = pv if pv > 0 else qty * mark
        upnl = float(pos.get("unrealised_pnl") or 0)
        roe = (upnl / margin * 100.0) if margin > 0 else 0.0
        mark_px = mark if mark > 0 else entry
        if pos["side"] == "long":
            best_p, worst_p = max(entry, mark_px), min(entry, mark_px)
        else:
            best_p, worst_p = min(entry, mark_px), max(entry, mark_px)
        from signal_engine.live.em6_bybit.stops import excursion_roe_for_display

        max_roe, min_roe_ex = excursion_roe_for_display(
            side=pos["side"],
            entry=entry,
            best=best_p,
            worst=worst_p,
            leverage=int(lev),
            current_roe=roe,
        )
        trail_dist = float(pos.get("trailing_stop") or 0)
        sl = float(pos.get("stop_loss") or 0)
        trail_pack = em6_bybit_display_trail_fields(pos, max_roe=max_roe)
        gap = float(trail_pack["gap_roe"])
        trail_armed = trail_dist > 0
        exchange_trail = float(trail_pack["trail_roe_exchange"])
        target = float(trail_pack["trail_roe_target"])
        stop_hint = em6_bybit_stop_rule_text(
            gap_roe=gap,
            max_roe=max_roe,
            trailing_active=trail_dist > 0,
        )
        if config.em6_bybit_use_nw_smoother():
            chart_trail = chart_stop_line_price(
                pos["side"],
                entry=entry,
                mark=mark,
                margin=margin,
                qty=qty,
                gap_roe=gap,
                max_roe=max_roe,
                ref_best=mark,
                stop_loss=sl,
                trailing_active_exchange=trail_dist > 0,
            )
        else:
            chart_trail = sl if sl > 0 else 0.0
        rows.append(
            {
                "symbol": pos["symbol"],
                "side": pos["side"],
                "entry_price": entry,
                "mark_price": mark,
                "qty": qty,
                "margin": round(margin, 4),
                "leverage": int(lev),
                "notional_usd": round(notional, 2),
                "unrealised_pnl": round(upnl, 4),
                "roe_pct": round(roe, 2),
                "stop_loss": sl,
                "trailing_stop": trail_dist,
                "max_roe": max_roe,
                "min_roe": min_roe_ex,
                "opened_at": int(pos.get("open_time_ms") or 0),
                "trail_roe_target": trail_pack["trail_roe_target"],
                "trail_roe_exchange": trail_pack["trail_roe_exchange"],
                "trail_roe_pct": trail_pack["trail_roe_pct"],
                "trail_armed": trail_armed,
                "stop_hint": stop_hint,
                "chart_trail_price": round(chart_trail, 8) if chart_trail > 0 else 0.0,
                "source": "bybit",
            }
        )
    return rows


def snapshot_from_exchange(*, closed_limit: int = 200) -> dict[str, Any]:
    """Только биржа/журнал. Претендентов EMA60 REST больше нет."""
    broker = Em6BybitBroker()
    wallet = {"equity": 0.0, "available": 0.0}
    positions: list[dict[str, Any]] = []
    closed: list[dict[str, Any]] = []
    if broker.api_available():
        try:
            wallet = broker.wallet_usdt()
        except Exception:
            pass
        positions = _linear_positions_with_retry(broker)
    open_rows = _open_rows_from_positions(positions)
    journal_opens = _open_rows_from_journal_db() + _open_rows_from_nb2_journal_db()
    open_rows = _merge_open_with_engine(open_rows, journal_opens)
    syms = [p["symbol"] for p in positions]
    closed_all = load_closed_for_dashboard(
        broker, symbol_hints=syms, limit=min(max(closed_limit, 500), 500)
    )
    closed = closed_all
    unrealized = sum(float(r.get("unrealised_pnl") or 0) for r in open_rows)
    if config.em6_bybit_stats_journal_only() and broker.configured():
        closed_stats = summary_from_closed(
            load_closed_for_dashboard(broker, limit=500, for_stats=True)
        )
    else:
        closed_stats = summary_from_closed(closed)
    avail = round(float(wallet.get("available") or 0), 2)
    wallet_bal = round(float(wallet.get("wallet_balance_usdt") or 0), 2)
    equity_bal = wallet_equity_usdt(wallet_bal, unrealized, wallet if broker.configured() else None)
    summary = {
            "label": _summary_label(),
            "entry_mode": config.EM6_BYBIT_ENTRY_MODE,
            "wallet_usdt": wallet_bal,
            "wallet_equity": equity_bal,
            "wallet_available": avail,
            "margin_usd": config.em6_bybit_margin_usd(),
            "leverage": config.em6_bybit_leverage(),
            "notional_usd": round(
                config.em6_bybit_margin_usd() * config.em6_bybit_leverage(), 2
            ),
            "open_trades": len(open_rows),
            "closed_trades": int(closed_stats["closed_trades"]),
            "win_rate": closed_stats["win_rate"],
            "total_pnl_closed": closed_stats["total_pnl_closed"],
            "total_unrealised_pnl": round(unrealized, 2),
            "watch_count": 0,
            "max_open_trades": config.em6_bybit_max_open_trades(),
            "nw_universe_top": config.em6_bybit_nw_universe_top(),
            "nw_bandwidth": config.em6_bybit_nw_bandwidth(),
            "data_source": "bybit" if broker.configured() else "local",
            "closed_stats_source": closed_stats_source_from_rows(closed_all),
    }
    _attach_wallet_and_performance(summary, closed, wallet=wallet if broker.configured() else None)
    payload = {
        "summary": summary,
        "candidates": [],
        "candidate_columns": [],
        "triple_stoch_candidates": [],
        "triple_stoch_columns": [],
        "quad_stoch_candidates": [],
        "quad_stoch_columns": [],
        "open_trades": open_rows,
        "closed_trades": closed[:200],
        "nb2_open_trades": [],
        "nb2_closed_trades": [],
    }
    _split_snapshot_trades(payload)
    return payload


def _parse_open_entry_json(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            v = json.loads(raw)
            return dict(v) if isinstance(v, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


# Сигнал NW не старше 20 мин до createdTime позиции на бирже.
_OPEN_SIGNAL_MAX_LAG_MS = 20 * 60 * 1000

# Средняя с биржи vs журнал: выше — не тащим max/min ROE (другая нога).
from signal_engine.live.em6_bybit.entry_leg import LEG_ENTRY_ALIGN_REL as _OPEN_ENTRY_ALIGN_REL


def _open_entry_prices_aligned(ex_entry: float, eng_entry: float) -> bool:
    """Без явной средней журнала/движка экскурсию с биржи не смешиваем."""
    if ex_entry <= 0 or eng_entry <= 0:
        return False
    return abs(ex_entry - eng_entry) / ex_entry <= _OPEN_ENTRY_ALIGN_REL


def _journal_excursion_sources() -> frozenset[str]:
    return frozenset({"journal", "nb2_journal", "nb3_journal"})


def _should_merge_engine_excursion(
    eng: dict[str, Any], ex_entry: float, eng_entry: float
) -> bool:
    if not _open_entry_prices_aligned(ex_entry, eng_entry):
        return False
    src = str(eng.get("source") or "")
    if src in _journal_excursion_sources():
        return True
    oid = str(eng.get("entry_order_id") or "")
    if float(eng.get("max_roe") or 0) > 0 and (
        oid.startswith("e6b-") or oid.startswith("e6b2-")
    ):
        return True
    return False


def _merge_engine_excursion_into_row(
    row: dict[str, Any], eng: dict[str, Any], *, ex_entry: float, eng_entry: float
) -> None:
    if not _should_merge_engine_excursion(eng, ex_entry, eng_entry):
        return
    row["max_roe"] = max(
        float(eng.get("max_roe") or 0),
        float(row.get("max_roe") or 0),
        float(row.get("roe_pct") or 0),
        0.0,
    )
    row["min_roe"] = min(
        float(eng.get("min_roe") or 0),
        float(row.get("min_roe") or 0),
        float(row.get("roe_pct") or 0),
    )


def _recompute_open_excursion_from_exchange_row(row: dict[str, Any]) -> None:
    """max/min только от текущей биржевой средней и mark (без журнала)."""
    from signal_engine.live.em6_bybit.stops import excursion_roe_for_display

    entry = float(row.get("entry_price") or 0)
    mark = float(row.get("mark_price") or 0)
    if entry <= 0:
        return
    mark_px = mark if mark > 0 else entry
    side = str(row.get("side") or "long")
    lev = int(row.get("leverage") or config.em6_bybit_leverage())
    if side == "long":
        best_p, worst_p = max(entry, mark_px), min(entry, mark_px)
    else:
        best_p, worst_p = min(entry, mark_px), max(entry, mark_px)
    cur = float(row.get("roe_pct")) if row.get("roe_pct") is not None else None
    peak, trough = excursion_roe_for_display(
        side=side,
        entry=entry,
        best=best_p,
        worst=worst_p,
        leverage=lev,
        current_roe=cur,
    )
    row["max_roe"] = peak
    row["min_roe"] = trough


def _strip_stale_open_meta(row: dict[str, Any], entry_ms: int) -> None:
    """Не тащить в живую позицию старый signal_bar / журнал из прошлых сделок."""
    ref = int(entry_ms or row.get("opened_at") or 0)
    if ref <= 0:
        return
    sb = int(row.get("signal_bar_ts") or 0)
    ej = _parse_open_entry_json(row.get("entry_json"))
    sb_ej = int(ej.get("signal_bar_ts") or 0)
    if sb_ej > 0:
        sb = sb_ej
    min_sb = ref - _OPEN_SIGNAL_MAX_LAG_MS
    if sb > 0 and sb < min_sb:
        row.pop("signal_bar_ts", None)
        ej.pop("signal_bar_ts", None)
        ej.pop("exchange_opened_ms", None)
        ej.pop("journal_synced_ms", None)
    if ej:
        row["entry_json"] = ej
    elif "entry_json" in row:
        row["entry_json"] = {}


def _open_rows_from_journal_db() -> list[dict[str, Any]]:
    """Открытые в SQLite — время входа бота для каждой сделки."""
    try:
        store = Em6BybitStore()
        conn = store.open()
        try:
            raw = store.list_trades(conn, "open", 50)
        finally:
            conn.close()
    except Exception:
        log.exception("em6 bybit journal open rows")
        return []
    rows: list[dict[str, Any]] = []
    for row in raw:
        r = dict(row)
        ej = _parse_open_entry_json(r.get("entry_json"))
        opened = int(ej.get("entry_fill_ms") or r.get("opened_at") or 0)
        if opened > 0:
            ej["entry_fill_ms"] = int(ej.get("entry_fill_ms") or opened)
        rows.append(
            {
                "symbol": str(r.get("symbol") or ""),
                "side": str(r.get("side") or ""),
                "opened_at": opened,
                "entry_order_id": str(r.get("entry_order_id") or ""),
                "entry_json": ej,
                "entry_price": float(r.get("entry_price") or 0),
                "max_roe": float(r.get("max_roe") or 0),
                "min_roe": float(r.get("min_roe") or 0),
                "signal_bar_ts": int(ej.get("signal_bar_ts") or 0),
                "source": "journal",
            }
        )
    return rows


def _open_rows_from_nb2_journal_db() -> list[dict[str, Any]]:
    try:
        from signal_engine.live.em6_bybit.nb2_store import Nb2Store

        store = Nb2Store()
        conn = store.open()
        try:
            raw = store.list_trades(conn, "open", 50)
        finally:
            conn.close()
    except Exception:
        log.exception("em6 bybit nb2 journal open rows")
        return []
    rows: list[dict[str, Any]] = []
    for row in raw:
        r = dict(row)
        ej = _parse_open_entry_json(r.get("entry_json"))
        opened = int(ej.get("entry_fill_ms") or r.get("opened_at") or 0)
        if opened > 0:
            ej["entry_fill_ms"] = int(ej.get("entry_fill_ms") or opened)
            ej.setdefault("strategy_line", "nb2")
        oid = str(r.get("entry_order_id") or "")
        rows.append(
            {
                "symbol": str(r.get("symbol") or ""),
                "side": str(r.get("side") or ""),
                "opened_at": opened,
                "entry_order_id": oid,
                "entry_json": ej,
                "entry_price": float(r.get("entry_price") or 0),
                "max_roe": float(r.get("max_roe") or 0),
                "min_roe": float(r.get("min_roe") or 0),
                "signal_bar_ts": int(ej.get("signal_bar_ts") or 0),
                "strategy_line": "nb2",
                "source": "nb2_journal",
            }
        )
    return rows


def _combine_engine_and_journal_opens(
    engine_rows: list[dict[str, Any]], journal_rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    by_sym: dict[str, dict[str, Any]] = {
        str(r["symbol"]): dict(r) for r in engine_rows if r.get("symbol")
    }
    for j in journal_rows:
        sym = str(j.get("symbol") or "")
        if not sym:
            continue
        prev = by_sym.get(sym)
        if prev is None:
            by_sym[sym] = dict(j)
            continue
        merged = {**prev, **j}
        j_at = int(j.get("opened_at") or 0)
        ej = _parse_open_entry_json(merged.get("entry_json"))
        ej.update(_parse_open_entry_json(j.get("entry_json")))
        if j_at > 0:
            ej["entry_fill_ms"] = int(ej.get("entry_fill_ms") or j_at)
            merged["opened_at"] = j_at
        merged["entry_json"] = ej
        by_sym[sym] = merged
    return list(by_sym.values())


def _merge_open_with_engine(
    exchange_rows: list[dict[str, Any]],
    engine_rows: list[dict[str, Any]],
    *,
    broker: Em6BybitBroker | None = None,
) -> list[dict[str, Any]]:
    """Открытые позиции: цена/время/размер с биржи; мета бота только если не из прошлого."""
    by_sym = {str(r["symbol"]): r for r in engine_rows if r.get("symbol")}
    merged: list[dict[str, Any]] = []
    bro = broker or Em6BybitBroker()
    for er in exchange_rows:
        sym = str(er["symbol"])
        eng = by_sym.get(sym)
        row = dict(er)
        ex_opened = int(row.get("opened_at") or 0)
        row["opened_at_exchange"] = ex_opened
        if not eng:
            fill_ms = bro.entry_fill_ms_for_open_position(
                sym,
                str(row.get("side") or ""),
                float(row.get("entry_price") or 0),
                float(row.get("qty") or 0),
            )
            row["opened_at_exchange"] = ex_opened
            row["opened_at"] = fill_ms if fill_ms > 0 else ex_opened
            if fill_ms > 0:
                row["entry_json"] = {
                    "entry_fill_ms": fill_ms,
                    "exchange_opened_ms": ex_opened,
                }
            else:
                row.pop("entry_json", None)
            row["adopted"] = False
            row["entry_order_id"] = ""
            row.pop("signal_bar_ts", None)
            _apply_stop_rule_label(row)
            merged.append(row)
            continue
        from signal_engine.live.em6_bybit.strategy import Em6BybitStrategy

        oid = str(eng.get("entry_order_id") or "")
        bot_opened = int(eng.get("opened_at") or 0)
        row["opened_at_bot"] = bot_opened
        row["entry_order_id"] = oid
        if oid.startswith("e6b2-"):
            row["strategy_line"] = "nb2"
        elif oid.startswith("e6b-"):
            row["strategy_line"] = "nb1"
        elif str(eng.get("strategy_line") or ""):
            row["strategy_line"] = str(eng.get("strategy_line"))
        row["adopted"] = not Em6BybitStrategy._is_bot_managed_open(
            oid, bot_opened_ms=bot_opened, exchange_opened_ms=ex_opened
        )
        if eng.get("entry_json") is not None:
            row["entry_json"] = eng.get("entry_json")
        sb_eng = int(eng.get("signal_bar_ts") or 0)
        if sb_eng > 0:
            row["signal_bar_ts"] = sb_eng
        ej_eng = _parse_open_entry_json(eng.get("entry_json"))
        journal_fill = int(ej_eng.get("entry_fill_ms") or bot_opened or 0)
        from signal_engine.live.em6_bybit.entry_time import pick_open_entry_fill_ms

        if journal_fill > 0:
            fill_ms = journal_fill
        else:
            link_fill = 0
            if oid.startswith("e6b-") or oid.startswith("e6b2-"):
                link_fill = bro.entry_fill_ms_for_link(
                    sym, oid, lookback_ms=7 * 86_400_000
                )
            side_s = str(row.get("side") or "")
            ep = float(row.get("entry_price") or 0)
            qty = float(row.get("qty") or 0)
            lb = 5 * 86_400_000
            ex_fill = max(
                bro.entry_fill_ms_for_open_position(
                    sym, side_s, ep, qty, lookback_ms=lb
                ),
                bro.latest_bot_entry_fill_ms(sym, side_s, lookback_ms=lb),
                bro.latest_side_entry_fill_ms(sym, side_s, lookback_ms=lb),
            )
            recent = bro.find_latest_e6b_entry_link(
                sym, center_ms=int(time.time() * 1000), window_ms=lb
            )
            if recent:
                rf = bro.entry_fill_ms_for_link(
                    sym, recent, lookback_ms=7 * 86_400_000
                )
                link_fill = max(link_fill, rf)
            fill_ms = pick_open_entry_fill_ms(
                journal_fill_ms=journal_fill,
                link_fill_ms=link_fill,
                exchange_fill_ms=ex_fill,
                exchange_created_ms=ex_opened,
                bot_managed=not row["adopted"] and bool(oid),
            )
        row["opened_at"] = fill_ms
        if fill_ms > 0:
            ej_disp = _parse_open_entry_json(row.get("entry_json"))
            ej_disp["entry_fill_ms"] = fill_ms
            row["entry_json"] = ej_disp
        _strip_stale_open_meta(row, fill_ms)
        ex_entry = float(row.get("entry_price") or 0)
        eng_entry = float(eng.get("entry_price") or 0)
        _recompute_open_excursion_from_exchange_row(row)
        _merge_engine_excursion_into_row(
            row, eng, ex_entry=ex_entry, eng_entry=eng_entry
        )
        _apply_stop_rule_label(row)
        merged.append(row)
    return merged


def _apply_live_wallet_and_positions(
    out: dict[str, Any],
) -> tuple[Em6BybitBroker, dict[str, float] | None, float]:
    """Кошелёк Bybit + linear positions в out (до split NB1/NB2)."""
    broker = Em6BybitBroker()
    wallet_bal = float(out["summary"].get("wallet_usdt") or 0)
    wallet: dict[str, float] | None = None
    if not broker.api_available():
        return broker, wallet, wallet_bal
    try:
        wallet = broker.wallet_usdt()
        avail = round(float(wallet.get("available") or 0), 2)
        wallet_bal = round(float(wallet.get("wallet_balance_usdt") or 0), 2)
        out["summary"]["wallet_usdt"] = wallet_bal
        out["summary"]["wallet_available"] = avail
        out["summary"]["data_source"] = "bybit"
    except Exception:
        pass
    try:
        positions = _linear_positions_with_retry(broker)
        ex_open = _open_rows_from_positions(positions)
        journal_opens = _open_rows_from_journal_db() + _open_rows_from_nb2_journal_db()
        engine_opens = _combine_engine_and_journal_opens(
            list(out.get("open_trades") or [])
            + list(out.get("nb2_open_trades") or []),
            journal_opens,
        )
        merged_all = _merge_open_with_engine(
            ex_open, engine_opens, broker=broker
        )
        journal_by_sym = {
            str(r.get("symbol") or ""): r for r in journal_opens if r.get("symbol")
        }
        for row in merged_all:
            sym = str(row.get("symbol") or "")
            j_ent = float((journal_by_sym.get(sym) or {}).get("entry_price") or 0)
            ex_ent = float(row.get("entry_price") or 0)
            if not _open_entry_prices_aligned(ex_ent, j_ent):
                _recompute_open_excursion_from_exchange_row(row)
        out["open_trades"] = merged_all
        out["nb2_open_trades"] = []
        out["summary"]["exchange_open_positions"] = len(ex_open)
        unreal_sum = round(
            sum(float(r.get("unrealised_pnl") or 0) for r in merged_all), 2
        )
        if not merged_all and abs(unreal_sum) < 0.01 and engine_opens:
            try:
                w = broker.wallet_usdt()
                api_u = float(
                    w.get("unrealised_pnl") or w.get("total_unrealised_pnl") or 0
                )
            except Exception:
                api_u = 0.0
            if abs(api_u) > 0.05:
                positions = _linear_positions_with_retry(broker, attempts=5)
                ex_open = _open_rows_from_positions(positions)
                merged_all = _merge_open_with_engine(
                    ex_open, engine_opens, broker=broker
                )
                for row in merged_all:
                    sym = str(row.get("symbol") or "")
                    j_ent = float(
                        (journal_by_sym.get(sym) or {}).get("entry_price") or 0
                    )
                    ex_ent = float(row.get("entry_price") or 0)
                    if not _open_entry_prices_aligned(ex_ent, j_ent):
                        _recompute_open_excursion_from_exchange_row(row)
                out["open_trades"] = merged_all
                out["summary"]["exchange_open_positions"] = len(ex_open)
                unreal_sum = round(
                    sum(float(r.get("unrealised_pnl") or 0) for r in merged_all), 2
                )
                log.warning(
                    "em6 bybit: positions empty but wallet uPnL %.2f — retry got %s rows",
                    api_u,
                    len(merged_all),
                )
        out["summary"]["total_unrealised_pnl"] = unreal_sum
        out["summary"]["wallet_equity"] = wallet_equity_usdt(
            wallet_bal, unreal_sum, wallet
        )
    except Exception:
        log.exception("em6 bybit merge open positions")
    return broker, wallet, wallet_bal


def _exchange_positions_by_symbol(broker: Em6BybitBroker) -> dict[str, dict[str, Any]]:
    try:
        positions = broker.linear_positions()
    except Exception:
        return {}
    by_sym: dict[str, dict[str, Any]] = {}
    for pos in positions or []:
        if float(pos.get("size") or 0) <= 0:
            continue
        sym = str(pos.get("symbol") or "")
        if sym:
            by_sym[sym] = pos
    return by_sym


def _patch_open_rows_unreal_from_exchange(
    out: dict[str, Any], by_sym: dict[str, dict[str, Any]]
) -> None:
    """Обновить mark/uPnL/ROE в open_trades без journal merge."""
    for key in ("open_trades", "nb2_open_trades", "nb3_open_trades"):
        for row in out.get(key) or []:
            sym = str(row.get("symbol") or "")
            pos = by_sym.get(sym)
            if not pos:
                continue
            entry = float(pos.get("avg_price") or row.get("entry_price") or 0)
            mark = float(pos.get("mark_price") or 0)
            upnl = float(pos.get("unrealised_pnl") or 0)
            lev = float(pos.get("leverage") or row.get("leverage") or 0) or float(
                config.em6_bybit_leverage()
            )
            im = float(pos.get("position_im") or 0)
            margin = im if im > 0 else float(row.get("margin") or 0)
            if margin <= 0 and entry > 0:
                qty = float(pos.get("size") or row.get("qty") or 0)
                margin = qty * entry / lev if lev else 0.0
            roe = (upnl / margin * 100.0) if margin > 0 else 0.0
            if mark > 0:
                row["mark_price"] = mark
            row["unrealised_pnl"] = round(upnl, 4)
            row["roe_pct"] = round(roe, 2)


def _sync_unreal_summary_from_open_lists(out: dict[str, Any]) -> None:
    nb1 = list(out.get("open_trades") or [])
    nb2 = list(out.get("nb2_open_trades") or [])
    nb3 = list(out.get("nb3_open_trades") or [])
    u_nb1 = round(sum(float(r.get("unrealised_pnl") or 0) for r in nb1), 2)
    u_nb2 = round(sum(float(r.get("unrealised_pnl") or 0) for r in nb2), 2)
    u_nb3 = round(sum(float(r.get("unrealised_pnl") or 0) for r in nb3), 2)
    summ = out.setdefault("summary", {})
    summ["nb1_unrealised_pnl"] = u_nb1
    summ["nb2_unrealised_pnl"] = u_nb2
    summ["nb3_unrealised_pnl"] = u_nb3
    summ["nb1_open_trades"] = len(nb1)
    summ["nb2_open_trades"] = len(nb2)
    summ["nb3_open_trades"] = len(nb3)
    summ["total_unrealised_pnl"] = round(u_nb1 + u_nb2 + u_nb3, 2)
    summ["open_trades"] = len(nb1) + len(nb2) + len(nb3)


def _open_rows_from_nb3_journal_db() -> list[dict[str, Any]]:
    try:
        from signal_engine.live.em6_bybit.nb3_store import Nb3Store

        store = Nb3Store()
        conn = store.open()
        try:
            raw = store.list_trades(conn, "open", 50)
        finally:
            conn.close()
    except Exception:
        log.exception("em6 bybit nb3 journal open rows")
        return []
    rows: list[dict[str, Any]] = []
    for row in raw:
        r = dict(row)
        ej = _parse_open_entry_json(r.get("entry_json"))
        opened = int(ej.get("entry_fill_ms") or r.get("opened_at") or 0)
        if opened > 0:
            ej["entry_fill_ms"] = int(ej.get("entry_fill_ms") or opened)
            ej.setdefault("strategy_line", "nb3")
        rows.append(
            {
                "symbol": str(r.get("symbol") or ""),
                "side": str(r.get("side") or ""),
                "opened_at": opened,
                "entry_order_id": str(r.get("entry_order_id") or ""),
                "entry_json": ej,
                "entry_price": float(r.get("entry_price") or 0),
                "max_roe": float(r.get("max_roe") or 0),
                "min_roe": float(r.get("min_roe") or 0),
                "signal_bar_ts": int(ej.get("signal_bar_ts") or 0),
                "strategy_line": "nb3",
                "source": "nb3_journal",
            }
        )
    return rows


def _sync_snapshot_opens_from_exchange(
    out: dict[str, Any], broker: Em6BybitBroker, *, positions_attempts: int = 3
) -> None:
    """Открытые: биржа + журнал, чтобы новая сделка была видна сразу."""
    try:
        positions = _linear_positions_with_retry(broker, attempts=positions_attempts)
    except Exception:
        positions = []
    ex_open = _open_rows_from_positions(positions)
    journal_opens = (
        _open_rows_from_journal_db()
        + _open_rows_from_nb2_journal_db()
        + _open_rows_from_nb3_journal_db()
    )
    engine_opens = _combine_engine_and_journal_opens(
        list(out.get("open_trades") or [])
        + list(out.get("nb2_open_trades") or [])
        + list(out.get("nb3_open_trades") or []),
        journal_opens,
    )
    merged_all = _merge_open_with_engine(ex_open, engine_opens, broker=broker)
    journal_by_sym = {
        str(r.get("symbol") or ""): r
        for r in journal_opens
        if r.get("symbol")
    }
    unreal_sum = round(sum(float(r.get("unrealised_pnl") or 0) for r in merged_all), 2)
    if not merged_all and engine_opens:
        try:
            w = broker.wallet_usdt()
            api_u = float(
                w.get("unrealised_pnl") or w.get("total_unrealised_pnl") or 0
            )
        except Exception:
            api_u = 0.0
        if abs(api_u) > 0.05:
            positions = _linear_positions_with_retry(broker, attempts=5)
            ex_open = _open_rows_from_positions(positions)
            merged_all = _merge_open_with_engine(
                ex_open, engine_opens, broker=broker
            )
            unreal_sum = round(
                sum(float(r.get("unrealised_pnl") or 0) for r in merged_all), 2
            )
            log.warning(
                "em6 bybit fast refresh: positions empty but wallet uPnL %.2f — retry got %s rows",
                api_u,
                len(merged_all),
            )
    for row in merged_all:
        sym = str(row.get("symbol") or "")
        j_ent = float((journal_by_sym.get(sym) or {}).get("entry_price") or 0)
        ex_ent = float(row.get("entry_price") or 0)
        if not _open_entry_prices_aligned(ex_ent, j_ent):
            _recompute_open_excursion_from_exchange_row(row)
    out["open_trades"] = merged_all
    out["nb2_open_trades"] = []
    out["nb3_open_trades"] = []
    summ = out.setdefault("summary", {})
    summ["exchange_open_positions"] = len(ex_open)
    if merged_all:
        summ["total_unrealised_pnl"] = unreal_sum
    _split_snapshot_trades(out)


def refresh_open_financials_snapshot(
    snapshot: dict[str, Any], *, positions_attempts: int = 3
) -> dict[str, Any]:
    """Живой uPnL и список открытых с Bybit + журнал (без тяжёлого closed)."""
    out: dict[str, Any] = dict(snapshot)
    out["summary"] = dict(snapshot.get("summary") or {})
    for key in ("open_trades", "nb2_open_trades", "nb3_open_trades"):
        out[key] = [dict(row) for row in (snapshot.get(key) or [])]
    broker = Em6BybitBroker()
    if not broker.api_available():
        return out
    wallet: dict[str, float] | None = None
    wallet_bal = float(out["summary"].get("wallet_usdt") or 0)
    try:
        _sync_snapshot_opens_from_exchange(
            out, broker, positions_attempts=positions_attempts
        )
        by_sym = _exchange_positions_by_symbol(broker)
        _patch_open_rows_unreal_from_exchange(out, by_sym)
        _sync_unreal_summary_from_open_lists(out)
        try:
            wallet = broker.wallet_usdt()
            wallet_bal = round(float(wallet.get("wallet_balance_usdt") or 0), 2)
            out["summary"]["wallet_usdt"] = wallet_bal
            out["summary"]["wallet_available"] = round(
                float(wallet.get("available") or 0), 2
            )
            out["summary"]["data_source"] = "bybit"
        except Exception:
            pass
        unreal = float(out["summary"].get("total_unrealised_pnl") or 0)
        out["summary"]["wallet_equity"] = wallet_equity_usdt(
            wallet_bal, unreal, wallet
        )
        out["summary"]["financials_refreshed"] = True
    except Exception:
        log.exception("em6 bybit fast refresh open")
    return out


def refresh_dashboard_tick_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Открытые (Bybit) + закрытые (журнал) + summary — единый tick для UI (~2 с)."""
    out = refresh_open_financials_snapshot(snapshot, positions_attempts=1)
    from signal_engine.live.em6_bybit.history import closed_cache_fresh

    broker = Em6BybitBroker()
    refresh_closed = not closed_cache_fresh(
        max_age_sec=float(config.EM6_BYBIT_DASHBOARD_CLOSED_REFRESH_SEC)
    )
    has_closed = bool(out.get("closed_trades") or out.get("nb2_closed_trades"))
    if broker.api_available() and (refresh_closed or not has_closed):
        try:
            hints = [str(r["symbol"]) for r in out.get("open_trades") or []]
            closed = load_closed_for_dashboard(
                broker, symbol_hints=hints, limit=200, sync_journal=False
            )
            out["closed_trades"] = closed
            out["nb2_closed_trades"] = []
            out["nb3_closed_trades"] = []
        except Exception:
            log.exception("em6 bybit dashboard tick closed")
    _split_snapshot_trades(out)
    closed_f = list(out.get("closed_trades") or []) + list(
        out.get("nb2_closed_trades") or []
    )
    for key in ("open_trades", "nb2_open_trades", "nb3_open_trades"):
        out[key] = filter_open_rows_superseded_by_closed(
            list(out.get(key) or []), closed_f
        )
    out.setdefault("summary", {})["financials_refreshed"] = True
    return out


def snapshot_shell_from_engine_cache(
    engine_cache: dict[str, Any] | None,
) -> dict[str, Any]:
    """Списки претендентов/сделок из Redis без REST Bybit (быстрый кадр UI)."""
    eng = engine_cache or {}
    out: dict[str, Any] = {
        "summary": dict(eng.get("summary") or {}),
        "candidates": list(eng.get("candidates") or []),
        "candidate_columns": list(eng.get("candidate_columns") or []),
        "opposite_candidates": list(eng.get("opposite_candidates") or []),
        "opposite_candidate_columns": list(
            eng.get("opposite_candidate_columns") or []
        ),
        "m30_ema200_priority_short_candidates": list(
            eng.get("m30_ema200_priority_short_candidates") or []
        ),
        "m30_ema200_priority_short_candidate_columns": list(
            eng.get("m30_ema200_priority_short_candidate_columns") or []
        ),
        "m30_ema200_priority_long_candidates": list(
            eng.get("m30_ema200_priority_long_candidates") or []
        ),
        "m30_ema200_priority_long_candidate_columns": list(
            eng.get("m30_ema200_priority_long_candidate_columns") or []
        ),
        "h1_ema200_reclaim_long_candidates": list(
            eng.get("h1_ema200_reclaim_long_candidates") or []
        ),
        "h1_ema200_reclaim_long_candidate_columns": list(
            eng.get("h1_ema200_reclaim_long_candidate_columns") or []
        ),
        "h1_ema200_reclaim_short_candidates": list(
            eng.get("h1_ema200_reclaim_short_candidates") or []
        ),
        "h1_ema200_reclaim_short_candidate_columns": list(
            eng.get("h1_ema200_reclaim_short_candidate_columns") or []
        ),
        "volume_stair_candidates": list(eng.get("volume_stair_candidates") or []),
        "volume_stair_candidate_columns": list(
            eng.get("volume_stair_candidate_columns") or []
        ),
        "amplitude_expand_candidates": list(
            eng.get("amplitude_expand_candidates") or []
        ),
        "amplitude_expand_candidate_columns": list(
            eng.get("amplitude_expand_candidate_columns") or []
        ),
        "amplitude_contract_candidates": list(
            eng.get("amplitude_contract_candidates") or []
        ),
        "amplitude_contract_candidate_columns": list(
            eng.get("amplitude_contract_candidate_columns") or []
        ),
        "triple_stoch_candidates": list(eng.get("triple_stoch_candidates") or []),
        "triple_stoch_columns": list(eng.get("triple_stoch_columns") or []),
        "quad_stoch_candidates": list(eng.get("quad_stoch_candidates") or []),
        "quad_stoch_columns": list(eng.get("quad_stoch_columns") or []),
        "open_trades": list(eng.get("open_trades") or []),
        "closed_trades": list(eng.get("closed_trades") or []),
        "nb2_open_trades": list(eng.get("nb2_open_trades") or []),
        "nb2_closed_trades": list(eng.get("nb2_closed_trades") or []),
        "nb2_candidates": list(eng.get("nb2_candidates") or []),
        "nb2_columns": list(eng.get("nb2_columns") or []),
        "nb3_candidates": list(eng.get("nb3_candidates") or []),
        "nb3_candidate_columns": list(eng.get("nb3_candidate_columns") or []),
        "nb3_open_trades": list(eng.get("nb3_open_trades") or []),
        "nb3_closed_trades": list(eng.get("nb3_closed_trades") or []),
    }
    if config.em6_bybit_use_nw_entry():
        out["summary"]["entry_mode"] = config.EM6_BYBIT_ENTRY_MODE
        out["summary"].setdefault("label", _summary_label())
    return out


def merge_public_snapshot(engine_cache: dict[str, Any] | None) -> dict[str, Any]:
    """Снимок движка + кошелёк/позиции. Без REST EMA60."""
    if not engine_cache:
        return snapshot_from_exchange()
    out = snapshot_shell_from_engine_cache(engine_cache)
    broker, wallet, wallet_bal = _apply_live_wallet_and_positions(out)
    if not broker.api_available():
        _split_snapshot_trades(out)
        return out
    try:
        hints = [str(r["symbol"]) for r in out["open_trades"]]
        closed = load_closed_for_dashboard(
            broker, symbol_hints=hints, limit=200, sync_journal=False
        )
        out["closed_trades"] = closed
        out["nb2_closed_trades"] = []
    except Exception:
        log.exception("em6 bybit merge closed")
    out["summary"]["watch_count"] = len(out.get("candidates") or [])
    try:
        w = broker.wallet_usdt()
    except Exception:
        w = None
    _split_snapshot_trades(out)
    combined_closed = (out.get("closed_trades") or []) + (
        out.get("nb2_closed_trades") or []
    )
    out["summary"]["closed_stats_source"] = closed_stats_source_from_rows(
        combined_closed
    )
    summ = out["summary"]
    unreal = float(summ.get("total_unrealised_pnl") or 0)
    summ["wallet_equity"] = wallet_equity_usdt(wallet_bal, unreal, wallet)
    _attach_wallet_and_performance(out["summary"], combined_closed, wallet=w)
    return out


def snapshot_from_db_fallback() -> dict[str, Any]:
    broker = Em6BybitBroker()
    if broker.api_available():
        return snapshot_from_exchange()
    closed = load_closed_for_dashboard(broker, limit=200)
    closed_stats = summary_from_closed(closed)
    store = Em6BybitStore()
    conn = store.open()
    try:
        open_rows = store.list_trades(conn, "open", 50)
        return {
            "summary": {
                "label": _summary_label(),
                "entry_mode": config.EM6_BYBIT_ENTRY_MODE,
                "wallet_equity": 0.0,
                "wallet_available": 0.0,
                "margin_usd": config.em6_bybit_margin_usd(),
                "leverage": config.em6_bybit_leverage(),
                "notional_usd": round(
                    config.em6_bybit_margin_usd() * config.em6_bybit_leverage(), 2
                ),
                "open_trades": len(open_rows),
                "closed_trades": int(closed_stats["closed_trades"]),
                "win_rate": closed_stats["win_rate"],
                "total_pnl_closed": closed_stats["total_pnl_closed"],
                "total_unrealised_pnl": 0.0,
                "watch_count": 0,
                "data_source": "local",
            },
            "candidates": [],
            "candidate_columns": [],
            "triple_stoch_candidates": [],
            "triple_stoch_columns": [],
            "quad_stoch_candidates": [],
            "quad_stoch_columns": [],
            "open_trades": open_rows,
            "closed_trades": closed,
        }
    finally:
        conn.close()