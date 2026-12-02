"""Топ ликвидных USDT-перп Bybit + NW Smoothers: вход M15, HTF 4h."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import config
from signal_engine.live.em6_bybit.nw_entry_filters import nw_entry_allowed, stoch_meta_last_closed
from signal_engine.live.em6_bybit.nadaraya_watson import (
    NwArrowSignal,
    NwSignal,
    Side,
    arrow_on_bar,
    cross_on_last_closed_bar,
    last_historical_arrow,
    nw_smoother_line,
)
import numpy as np
from signal_engine.swing_highs import closed_bars
from signal_engine.state import Bar

log = logging.getLogger(__name__)

_BAR_MS = {
    "15": 900_000,
    "30": 1_800_000,
    "60": 3_600_000,
    "240": 14_400_000,
    "D": 86_400_000,
}


def _bar_step_ms(interval: str) -> int:
    return _BAR_MS.get(interval, 3_600_000)


def htf_confirms_last_arrow(
    closes: list[float],
    timestamps: list[int],
    entry_side: Side,
) -> tuple[bool, dict]:
    """Последняя стрелка в истории HTF (не только на последней свече) совпадает с entry_side."""
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    repaint = config.em6_bybit_nw_use_repaint()
    last = last_historical_arrow(closes, timestamps, h=h, window=window, repaint=repaint)
    if not last:
        return False, {"htf_ok": False, "htf_reason": "no_arrow"}
    ok = last["side"] == entry_side
    meta = {
        "htf_ok": ok,
        "htf_interval": config.em6_bybit_htf_interval(),
        "htf_last_side": last["side"],
        "htf_last_arrow_bar_ts": int(last["bar_ts"]),
        "htf_last_nw_out": float(last["out"]),
        "htf_entry_side": entry_side,
    }
    return ok, meta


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


def fetch_klines_ohlc(
    http: Any, symbol: str, *, interval: str, limit: int
) -> tuple[list[float], list[int], list[float], list[float]] | None:
    min_need = (
        config.em6_bybit_nw_smoother_min_bars()
        if config.em6_bybit_use_nw_smoother()
        else config.em6_bybit_nw_min_bars()
    )
    try:
        resp = http.get_kline(
            category="linear",
            symbol=symbol,
            interval=str(interval),
            limit=min(limit, 1000),
        )
    except Exception:
        return None
    rows = (resp.get("result") or {}).get("list") or []
    if len(rows) < min_need:
        return None
    rows = list(reversed(rows))
    highs = [float(r[2]) for r in rows]
    lows = [float(r[3]) for r in rows]
    closes = [float(r[4]) for r in rows]
    stamps = [int(r[0]) for r in rows]
    return closes, stamps, highs, lows


def fetch_1h_closes(
    http: Any, symbol: str, *, limit: int
) -> tuple[list[float], list[int], list[float], list[float]] | None:
    return fetch_klines_ohlc(http, symbol, interval="60", limit=limit)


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
    *,
    interval: str = "60",
    highs: list[float] | None = None,
    lows: list[float] | None = None,
) -> NwArrowScan:
    """Стрелка на закрытом баре interval + претендент на формирующемся."""
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    min_need = config.em6_bybit_nw_smoother_min_bars()
    step_ms = _bar_step_ms(interval)
    if highs is None or lows is None or len(highs) != len(closes) or len(lows) != len(closes):
        highs = list(closes)
        lows = list(closes)
    bars = [
        Bar(timestamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, interval, now_ms)
    pending: list[NwArrowSignal] = []
    confirmed: list[NwArrowSignal] = []

    if len(bars) >= min_need and len(closed) >= min_need:
        c_list = [b.close for b in closed]
        h_list = [b.high for b in closed]
        l_list = [b.low for b in closed]
        t_list = [b.timestamp for b in closed]
        i = len(c_list) - 1
        nw_out, side, arrow, bar_ts = arrow_on_bar(
            c_list, t_list, i, h=h, window=window, repaint=config.em6_bybit_nw_use_repaint()
        )
        if side and arrow and bar_ts is not None:
            out_line = nw_smoother_line(
                np.asarray(c_list, dtype=float),
                h=h,
                window=window,
                repaint=config.em6_bybit_nw_use_repaint(),
            )
            cur_nw = float(nw_out or out_line[i])
            allowed, filt = nw_entry_allowed(
                side=side,
                bar_index=i,
                current_nw=cur_nw,
                highs=h_list,
                lows=l_list,
                closes=c_list,
                out=out_line,
                interval=interval,
            )
            if allowed:
                filt["signal_tf"] = interval
                confirmed.append(
                    NwArrowSignal(
                        symbol=symbol,
                        side=side,
                        arrow=arrow,
                        bar_ts=bar_ts,
                        close=float(c_list[i]),
                        nw_out=cur_nw,
                        bandwidth=h,
                        pending=False,
                        entry_filters=filt,
                    )
                )
            else:
                log.debug(
                    "em6 nw skip %s %s bar=%s filters=%s",
                    symbol,
                    side,
                    bar_ts,
                    filt,
                )

    forming = bars[-1] if bars and (bars[-1].timestamp + step_ms > now_ms) else None
    if forming and len(bars) >= min_need:
        c_ext = [b.close for b in closed] + [float(forming.close)]
        t_ext = [b.timestamp for b in closed] + [int(forming.timestamp)]
        j = len(c_ext) - 1
        nw_out, side, arrow, bar_ts = arrow_on_bar(
            c_ext, t_ext, j, h=h, window=window, repaint=config.em6_bybit_nw_use_repaint()
        )
        if side and arrow and bar_ts is not None:
            h_list = [b.high for b in closed]
            l_list = [b.low for b in closed]
            c_list = [b.close for b in closed]
            stoch = stoch_meta_last_closed(side, h_list, l_list, c_list)
            if not stoch.get("stoch_ok"):
                log.debug(
                    "em6 nw skip pending %s %s: stoch_k=%s",
                    symbol,
                    side,
                    stoch.get("stoch_k"),
                )
            else:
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
                        entry_filters={**stoch, "signal_tf": interval, "pending": True},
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
        closes, stamps, _hi, _lo = pack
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
    entry_iv = config.em6_bybit_entry_interval()
    htf_iv = config.em6_bybit_htf_interval()
    pending: list[NwArrowSignal] = []
    closed: list[NwArrowSignal] = []
    for sym in top_linear_usdt_symbols(http, limit=lim):
        pack = fetch_klines_ohlc(http, sym, interval=entry_iv, limit=need)
        if pack is None:
            continue
        closes, stamps, highs, lows = pack
        sc = nw_arrows_for_closes(
            sym,
            closes,
            stamps,
            now_ms,
            interval=entry_iv,
            highs=highs,
            lows=lows,
        )
        pack_htf = fetch_klines_ohlc(http, sym, interval=htf_iv, limit=need)
        htf_closes: list[float] = []
        htf_stamps: list[int] = []
        if pack_htf:
            htf_closes, htf_stamps, _, _ = pack_htf
        for sig in sc.closed:
            if sig.entry_filters.get("stoch_ok") is False:
                log.debug(
                    "em6 nw skip %s %s: stoch_k=%s",
                    sym,
                    sig.side,
                    sig.entry_filters.get("stoch_k"),
                )
                continue
            if not htf_closes:
                log.debug("em6 nw skip %s: no htf %s klines", sym, htf_iv)
                continue
            ok, hmeta = htf_confirms_last_arrow(htf_closes, htf_stamps, sig.side)
            if not ok:
                log.debug(
                    "em6 nw skip %s %s: htf last=%s",
                    sym,
                    sig.side,
                    hmeta.get("htf_last_side"),
                )
                continue
            filt = dict(sig.entry_filters)
            filt.update(hmeta)
            closed.append(
                NwArrowSignal(
                    symbol=sig.symbol,
                    side=sig.side,
                    arrow=sig.arrow,
                    bar_ts=sig.bar_ts,
                    close=sig.close,
                    nw_out=sig.nw_out,
                    bandwidth=sig.bandwidth,
                    pending=False,
                    entry_filters=filt,
                )
            )
        for sig in sc.pending:
            if sig.entry_filters.get("stoch_ok") is False:
                continue
            pend_filt = dict(sig.entry_filters or {})
            pend_filt.setdefault("signal_tf", entry_iv)
            pend_filt["pending"] = True
            if pack_htf:
                ok, hmeta = htf_confirms_last_arrow(htf_closes, htf_stamps, sig.side)
                pend_filt.update(hmeta)
                pend_filt["htf_would_ok"] = ok
            pending.append(
                NwArrowSignal(
                    symbol=sig.symbol,
                    side=sig.side,
                    arrow=sig.arrow,
                    bar_ts=sig.bar_ts,
                    close=sig.close,
                    nw_out=sig.nw_out,
                    bandwidth=sig.bandwidth,
                    pending=True,
                    entry_filters=pend_filt,
                )
            )
    return NwArrowScan(pending=pending, closed=closed)