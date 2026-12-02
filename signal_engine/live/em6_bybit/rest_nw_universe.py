"""Топ ликвидных USDT-перп Bybit + NW Smoothers / Envelope на 1h."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import config
from signal_engine.live.em6_bybit.nadaraya_watson import (
    NwArrowSignal,
    NwSignal,
    arrow_on_bar,
    cross_on_last_closed_bar,
)
from signal_engine.swing_highs import closed_bars
from signal_engine.state import Bar

log = logging.getLogger(__name__)

_HOUR_MS = 3_600_000


def top_linear_usdt_symbols(
    http: Any,
    *,
    limit: int,
    min_turnover_usdt: float = 0,
) -> list[str]:
    try:
        tickers = (http.get_tickers(category="linear").get("result") or {}).get("list") or []
    except Exception:
        log.exception("em6 nw: get_tickers")
        return []
    ranked: list[tuple[float, str]] = []
    for t in tickers:
        sym = str(t.get("symbol") or "")
        if not sym.endswith("USDT"):
            continue
        turn = float(t.get("turnover24h") or 0)
        if min_turnover_usdt > 0 and turn + 1e-9 < min_turnover_usdt:
            continue
        ranked.append((turn, sym))
    ranked.sort(reverse=True)
    return [s for _, s in ranked[:limit]]


def fetch_1h_closes(http: Any, symbol: str, *, limit: int) -> tuple[list[float], list[int]] | None:
    min_need = (
        config.em6_bybit_nw_smoother_min_bars()
        if config.em6_bybit_use_nw_smoother()
        else config.em6_bybit_nw_min_bars()
    )
    try:
        resp = http.get_kline(
            category="linear",
            symbol=symbol,
            interval="60",
            limit=min(limit, 1000),
        )
    except Exception:
        return None
    rows = (resp.get("result") or {}).get("list") or []
    if len(rows) < min_need:
        return None
    rows = list(reversed(rows))
    closes = [float(r[4]) for r in rows]
    stamps = [int(r[0]) for r in rows]
    return closes, stamps


def nw_signal_for_closes(
    symbol: str,
    closes: list[float],
    timestamps: list[int],
    now_ms: int,
) -> NwSignal | None:
    bars = [
        Bar(timestamps[i], closes[i], closes[i], closes[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, "60", now_ms)
    if len(closed) < config.em6_bybit_nw_min_bars():
        return None
    c_list = [b.close for b in closed]
    t_list = [b.timestamp for b in closed]
    h = config.em6_bybit_nw_bandwidth()
    mult = config.em6_bybit_nw_mult()
    window = config.em6_bybit_nw_window()
    snap, side, kind = cross_on_last_closed_bar(
        c_list, t_list, h=h, mult=mult, window=window
    )
    if snap is None or side is None or kind is None:
        return None
    return NwSignal(
        symbol=symbol,
        side=side,
        kind=kind,
        bar_ts=snap.bar_ts,
        close=snap.close,
        out=snap.out,
        upper=snap.upper,
        lower=snap.lower,
        mae=snap.mae,
        bandwidth=h,
        mult=mult,
    )


@dataclass
class NwArrowScan:
    pending: list[NwArrowSignal]
    closed: list[NwArrowSignal]


def nw_arrows_for_closes(
    symbol: str,
    closes: list[float],
    timestamps: list[int],
    now_ms: int,
) -> NwArrowScan:
    """Стрелка на закрытом 1h + претендент на незакрытом баре (текущий close)."""
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    min_need = config.em6_bybit_nw_smoother_min_bars()
    bars = [
        Bar(timestamps[i], closes[i], closes[i], closes[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, "60", now_ms)
    pending: list[NwArrowSignal] = []
    confirmed: list[NwArrowSignal] = []

    if len(bars) >= min_need and len(closed) >= min_need:
        c_list = [b.close for b in closed]
        t_list = [b.timestamp for b in closed]
        i = len(c_list) - 1
        nw_out, side, arrow, bar_ts = arrow_on_bar(
            c_list, t_list, i, h=h, window=window, repaint=config.em6_bybit_nw_use_repaint()
        )
        if side and arrow and bar_ts is not None:
            confirmed.append(
                NwArrowSignal(
                    symbol=symbol,
                    side=side,
                    arrow=arrow,
                    bar_ts=bar_ts,
                    close=float(c_list[i]),
                    nw_out=float(nw_out or 0),
                    bandwidth=h,
                    pending=False,
                )
            )

    forming = bars[-1] if bars and (bars[-1].timestamp + _HOUR_MS > now_ms) else None
    if forming and len(bars) >= min_need:
        c_ext = [b.close for b in closed] + [float(forming.close)]
        t_ext = [b.timestamp for b in closed] + [int(forming.timestamp)]
        j = len(c_ext) - 1
        nw_out, side, arrow, bar_ts = arrow_on_bar(
            c_ext, t_ext, j, h=h, window=window, repaint=config.em6_bybit_nw_use_repaint()
        )
        if side and arrow and bar_ts is not None:
            pending.append(
                NwArrowSignal(
                    symbol=symbol,
                    side=side,
                    arrow=arrow,
                    bar_ts=bar_ts,
                    close=float(c_ext[j]),
                    nw_out=float(nw_out or 0),
                    bandwidth=h,
                    pending=True,
                )
            )
    return NwArrowScan(pending=pending, closed=confirmed)


def scan_nw_signals(
    http: Any,
    *,
    now_ms: int,
    symbol_limit: int | None = None,
) -> list[NwSignal]:
    lim = symbol_limit or config.em6_bybit_nw_universe_top()
    need = config.em6_bybit_nw_kline_limit()
    out: list[NwSignal] = []
    for sym in top_linear_usdt_symbols(http, limit=lim):
        pack = fetch_1h_closes(http, sym, limit=need)
        if pack is None:
            continue
        closes, stamps = pack
        sig = nw_signal_for_closes(sym, closes, stamps, now_ms)
        if sig is not None:
            out.append(sig)
    return out


def scan_nw_arrows(
    http: Any,
    *,
    now_ms: int,
    symbol_limit: int | None = None,
) -> NwArrowScan:
    lim = symbol_limit or config.em6_bybit_nw_universe_top()
    need = config.em6_bybit_nw_kline_limit()
    pending: list[NwArrowSignal] = []
    closed: list[NwArrowSignal] = []
    for sym in top_linear_usdt_symbols(http, limit=lim):
        pack = fetch_1h_closes(http, sym, limit=need)
        if pack is None:
            continue
        closes, stamps = pack
        sc = nw_arrows_for_closes(sym, closes, stamps, now_ms)
        pending.extend(sc.pending)
        closed.extend(sc.closed)
    return NwArrowScan(pending=pending, closed=closed)