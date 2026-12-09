"""NB1: закрыть позицию, если последняя закрытая M30 закрепилась по другую сторону NW."""

from __future__ import annotations

import logging
from typing import Any

import config
from signal_engine.live.em6_bybit.em6_scan_schedule import entry_arrow_bar_open_ms
from signal_engine.live.em6_bybit.m30_nw_break_entry import (
    M30_INTERVAL,
    m30_nw_line_at_index,
)
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)


def m30_nw_close_against_open_side(
    open_side: str, close: float, nw: float
) -> bool:
    """Long: close ниже NW; short: close выше NW."""
    eps = 1e-12
    side = str(open_side).strip().lower()
    if side == "long":
        return close < nw - eps
    if side == "short":
        return close > nw + eps
    return False


def scan_nb1_m30_nw_line_exits(
    http: Any,
    *,
    now_ms: int,
    open_trades: dict[str, Any],
    acted_bar_open_ms: dict[str, int],
) -> list[tuple[str, int, dict[str, Any]]]:
    """Символы к рыночному закрытию после settle последней M30 (без flip)."""
    if not config.em6_bybit_use_nw_smoother():
        return []
    if not config.em6_bybit_nb1_m30_nw_line_exit_enabled():
        return []
    bar_open = entry_arrow_bar_open_ms(now_ms, M30_INTERVAL)
    if bar_open is None:
        return []
    need = config.em6_bybit_nw_kline_limit()
    out: list[tuple[str, int, dict[str, Any]]] = []
    for sym, live in open_trades.items():
        if str(getattr(live, "trade_line", "nb1") or "nb1") != "nb1":
            continue
        if int(acted_bar_open_ms.get(sym) or 0) == int(bar_open):
            continue
        open_side = str(getattr(live, "side", "") or "")
        pack30 = fetch_klines_ohlc(http, sym, interval=M30_INTERVAL, limit=need)
        if pack30 is None:
            continue
        c, stamps, h, l = pack30
        bars = [
            Bar(stamps[i], c[i], h[i], l[i], c[i], 0.0) for i in range(len(c))
        ]
        closed = closed_bars(bars, M30_INTERVAL, now_ms)
        if len(closed) < config.em6_bybit_nw_smoother_min_bars():
            continue
        c_list = [b.close for b in closed]
        t_list = [b.timestamp for b in closed]
        i_last = len(c_list) - 1
        if int(t_list[i_last]) != int(bar_open):
            continue
        nw, meta = m30_nw_line_at_index(c_list, i_last)
        if nw is None:
            continue
        close = float(c_list[i_last])
        if not m30_nw_close_against_open_side(open_side, close, float(nw)):
            continue
        meta = {
            **meta,
            "open_side": open_side,
            "m30_bar_open_ms": int(bar_open),
            "exit_logic": "nb1_m30_close_against_nw",
        }
        out.append((sym, int(bar_open), meta))
        log.info(
            "em6 nb1 m30 NW exit %s %s: close=%s nw=%s bar=%s",
            sym,
            open_side,
            close,
            nw,
            bar_open,
        )
    return out