"""Топ ликвидных USDT-перп Bybit + NW Smoothers: вход M15, HTF 4h."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from collections.abc import Callable
from typing import Any

import config
from signal_engine.live.em6_bybit.nw_entry_filters import (
    em6_entry_flat_blocked,
    nw_entry_allowed,
    stoch_entry_ok,
    stoch_meta_last_closed,
    stoch_watch_side,
    stochastic_d_smoothed,
    quad_stoch_side,
    triple_stoch_side,
)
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
    "3": 180_000,
    "5": 300_000,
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
    repaint = config.em6_bybit_nw_entry_repaint()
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


def watch_universe_symbols(
    http: Any,
    *,
    limit: int | None = None,
    symbols: list[str] | None = None,
) -> list[str]:
    """Топ-N по turnover24h с фильтром ликвидности (все линии претендентов)."""
    if symbols is not None:
        return symbols
    lim = limit or config.em6_bybit_nw_universe_top()
    return top_linear_usdt_symbols(
        http,
        limit=lim,
        min_turnover_usdt=config.em6_bybit_watch_min_turnover_usdt(),
    )


def stoch_d_last_closed_bar(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    stamps: list[int],
    interval: str,
    now_ms: int,
) -> tuple[float | None, float, int]:
    """%D на последнем закрытом баре; close и bar_ts."""
    bars = [
        Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, interval, now_ms)
    if len(closed) < config.em6_bybit_stoch_k_len():
        return None, 0.0, 0
    h_list = [b.high for b in closed]
    l_list = [b.low for b in closed]
    c_list = [b.close for b in closed]
    i = len(c_list) - 1
    d = stochastic_d_smoothed(h_list, l_list, c_list, i)
    return d, float(c_list[i]), int(closed[-1].timestamp)


def stoch_d_from_ohlc_pack(
    pack: tuple[list[float], list[int], list[float], list[float]] | None,
    interval: str,
    *,
    now_ms: int,
) -> float | None:
    if pack is None:
        return None
    closes, stamps, highs, lows = pack
    d, _, _ = stoch_d_last_closed_bar(
        closes, highs, lows, stamps, interval, now_ms
    )
    return d


def fetch_stoch_d(
    http: Any, symbol: str, interval: str, *, now_ms: int
) -> float | None:
    need = config.em6_bybit_nw_kline_limit()
    pack = fetch_klines_ohlc(http, symbol, interval=interval, limit=need)
    return stoch_d_from_ohlc_pack(pack, interval, now_ms=now_ms)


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
            c_list, t_list, i, h=h, window=window, repaint=config.em6_bybit_nw_entry_repaint()
        )
        if side and arrow and bar_ts is not None:
            out_line = nw_smoother_line(
                np.asarray(c_list, dtype=float),
                h=h,
                window=window,
                repaint=config.em6_bybit_nw_entry_repaint(),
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
            c_ext, t_ext, j, h=h, window=window, repaint=config.em6_bybit_nw_entry_repaint()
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
    for sym in watch_universe_symbols(http, limit=lim):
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
    for sym in watch_universe_symbols(http, limit=lim):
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


@dataclass
class StochWatchCandidate:
    symbol: str
    side: Side
    close: float
    entry_filters: dict[str, Any]


@dataclass
class StochNwUniverseScan:
    """Топ-N: watch по стоху M15+4H; вход — стрелка NW на закрытом M15."""

    watch: list[StochWatchCandidate]
    entries: list[NwArrowSignal]


def _stoch_flat_from_watch_prefill(
    stoch_prefill: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    if not stoch_prefill.get("stoch_ok") or stoch_prefill.get("flat_block"):
        return None
    stoch = {
        k: stoch_prefill[k]
        for k in stoch_prefill
        if k.startswith("stoch") or k == "stoch_ok"
    }
    flat_meta = {k: stoch_prefill[k] for k in stoch_prefill if k.startswith("flat")}
    return stoch, flat_meta


def nw_last_closed_arrow_signal(
    symbol: str,
    now_ms: int,
    *,
    required_side: Side,
    stoch_interval: str,
    stoch_closes: list[float],
    stoch_timestamps: list[int],
    stoch_highs: list[float],
    stoch_lows: list[float],
    arrow_interval: str,
    arrow_closes: list[float],
    arrow_timestamps: list[int],
    arrow_highs: list[float],
    arrow_lows: list[float],
    stoch_prefill: dict[str, Any] | None = None,
) -> NwArrowSignal | None:
    """NW-стрелка на entry_arrow TF (lookback N); стох %D и флэт — последний закрытый M15."""
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    min_need = config.em6_bybit_nw_smoother_min_bars()
    lookback = (
        1
        if config.em6_bybit_use_nw_smoother()
        else config.em6_bybit_entry_arrow_lookback_bars()
    )
    if stoch_prefill is not None:
        pref = _stoch_flat_from_watch_prefill(stoch_prefill)
        if pref is None:
            return None
        stoch, flat_meta = pref
        stoch_tf = str(stoch_prefill.get("signal_tf") or stoch_interval)
    else:
        stoch_bars = [
            Bar(stoch_timestamps[i], stoch_closes[i], stoch_highs[i], stoch_lows[i], stoch_closes[i], 0.0)
            for i in range(len(stoch_closes))
        ]
        stoch_closed = closed_bars(stoch_bars, stoch_interval, now_ms)
        if not stoch_closed:
            return None
        sh_list = [b.high for b in stoch_closed]
        sl_list = [b.low for b in stoch_closed]
        sc_list = [b.close for b in stoch_closed]
        i_stoch = len(sc_list) - 1
        stoch = stoch_meta_last_closed(
            required_side, sh_list, sl_list, sc_list, bar_index=i_stoch
        )
        if not stoch.get("stoch_ok"):
            return None
        flat_block, flat_meta = em6_entry_flat_blocked(
            sh_list, sl_list, i_stoch, interval=stoch_interval
        )
        if flat_block:
            return None
        stoch_tf = stoch_interval
    bars = [
        Bar(arrow_timestamps[i], arrow_closes[i], arrow_highs[i], arrow_lows[i], arrow_closes[i], 0.0)
        for i in range(len(arrow_closes))
    ]
    closed = closed_bars(bars, arrow_interval, now_ms)
    if len(closed) < min_need:
        return None
    c_list = [b.close for b in closed]
    h_list = [b.high for b in closed]
    l_list = [b.low for b in closed]
    t_list = [b.timestamp for b in closed]
    i_last = len(c_list) - 1
    out_line = nw_smoother_line(
        np.asarray(c_list, dtype=float),
        h=h,
        window=window,
        repaint=config.em6_bybit_nw_entry_repaint(),
    )
    i0 = max(0, i_last - lookback + 1)
    hit: tuple[int, str, str, int] | None = None
    for i in range(i_last, i0 - 1, -1):
        nw_out, side, arrow, bar_ts = arrow_on_bar(
            c_list, t_list, i, h=h, window=window, repaint=config.em6_bybit_nw_entry_repaint()
        )
        if side and arrow and bar_ts is not None and side == required_side:
            hit = (i, arrow, str(side), int(bar_ts))
            break
    if hit is None:
        return None
    i, arrow, side, bar_ts = hit
    cur_nw = float(out_line[i])
    bars_ago = i_last - i
    return NwArrowSignal(
        symbol=symbol,
        side=side,
        arrow=arrow,
        bar_ts=bar_ts,
        close=float(c_list[i]),
        nw_out=cur_nw,
        bandwidth=h,
        pending=False,
        entry_filters={
            **stoch,
            **flat_meta,
            "stoch_tf": stoch_tf,
            "arrow_tf": arrow_interval,
            "signal_tf": arrow_interval,
            "entry_logic": f"stoch_m15_d_nw_{arrow_interval}",
            "nw_out": cur_nw,
            "entry_arrow_lookback_bars": lookback,
            "entry_arrow_bars_ago": bars_ago,
        },
    )


def scan_stoch_watch_universe(
    http: Any,
    *,
    now_ms: int,
    symbol_limit: int | None = None,
    symbols: list[str] | None = None,
    on_found: Callable[[StochWatchCandidate], None] | None = None,
) -> tuple[
    list[StochWatchCandidate],
    list[StochWatchCandidate],
    list[StochWatchCandidate],
]:
    """Топ-N: watch (M15+4H), 3TF и 4TF (стох на всех TF в одной зоне)."""
    import time as _time

    lim = symbol_limit or config.em6_bybit_nw_universe_top()
    t0 = _time.time()
    stoch_iv = config.em6_bybit_entry_interval()
    arrow_iv = config.em6_bybit_entry_arrow_interval()
    min_turn = config.em6_bybit_watch_min_turnover_usdt()
    log.info(
        "em6 watch scan start: top %s (stoch %s%%D + 4h, arrow tf %s, turnover≥%.0f USDT)",
        lim,
        stoch_iv,
        arrow_iv,
        min_turn,
    )
    need = config.em6_bybit_nw_kline_limit()
    htf_iv = config.em6_bybit_htf_interval()
    from signal_engine.live.em6_bybit.entry_research import (
        enrich_candidate_entry_filters,
    )

    def _watch_filt(
        sym: str, side: Side, raw: dict[str, Any]
    ) -> dict[str, Any]:
        if config.em6_bybit_watch_enrich_research():
            return enrich_candidate_entry_filters(
                http, sym, side, raw, now_ms=now_ms
            )
        return dict(raw)

    watch: list[StochWatchCandidate] = []
    triple_stoch: list[StochWatchCandidate] = []
    quad_stoch: list[StochWatchCandidate] = []
    sym_list = watch_universe_symbols(http, limit=lim, symbols=symbols)
    if symbols is not None:
        log.info(
            "em6 watch batch: %s symbols (universe top %s)",
            len(sym_list),
            lim,
        )
    for sym in sym_list:
        pack = fetch_klines_ohlc(http, sym, interval=stoch_iv, limit=need)
        if pack is None:
            continue
        closes, stamps, highs, lows = pack
        bars = [
            Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
            for i in range(len(closes))
        ]
        closed = closed_bars(bars, stoch_iv, now_ms)
        if len(closed) < config.em6_bybit_stoch_k_len():
            continue
        h_list = [b.high for b in closed]
        l_list = [b.low for b in closed]
        c_list = [b.close for b in closed]
        i = len(c_list) - 1
        flat_block, flat_meta = em6_entry_flat_blocked(
            h_list, l_list, i, interval=stoch_iv
        )
        if flat_block:
            log.debug(
                "em6 flat skip %s: range %.2f%% <= %.2f%%",
                sym,
                flat_meta.get("flat_range_pct"),
                flat_meta.get("flat_max_range_pct"),
            )
            continue
        d = stochastic_d_smoothed(h_list, l_list, c_list, i)
        d30: float | None = None
        d60: float | None = None
        d240: float | None = None
        if stoch_watch_side(d) is not None:
            d30 = fetch_stoch_d(http, sym, "30", now_ms=now_ms)
            d60 = fetch_stoch_d(http, sym, "60", now_ms=now_ms)
            triple_side = triple_stoch_side(d, d30, d60)
            if triple_side is not None:
                d240 = fetch_stoch_d(http, sym, "240", now_ms=now_ms)
                quad_side = quad_stoch_side(d, d30, d60, d240)
                triple_filt = _watch_filt(
                    sym,
                    triple_side,
                    {
                        "triple_stoch_mtf": True,
                        "stoch_d_m15": round(float(d), 2) if d is not None else None,
                        "stoch_d_m30": round(float(d30), 2) if d30 is not None else None,
                        "stoch_d_60": round(float(d60), 2) if d60 is not None else None,
                        "stoch_d_240": round(float(d240), 2) if d240 is not None else None,
                        "stoch_d": round(float(d), 2) if d is not None else None,
                        "stoch_ok": True,
                        "watch_mode": "triple_stoch_m15_m30_1h",
                    },
                )
                triple_stoch.append(
                    StochWatchCandidate(
                        symbol=sym,
                        side=triple_side,
                        close=float(c_list[i]),
                        entry_filters=triple_filt,
                    )
                )
                if quad_side is not None:
                    quad_filt = _watch_filt(
                        sym,
                        quad_side,
                        {
                            "quad_stoch_mtf": True,
                            "stoch_d_m15": round(float(d), 2) if d is not None else None,
                            "stoch_d_m30": round(float(d30), 2) if d30 is not None else None,
                            "stoch_d_60": round(float(d60), 2) if d60 is not None else None,
                            "stoch_d_240": round(float(d240), 2) if d240 is not None else None,
                            "stoch_d": round(float(d), 2) if d is not None else None,
                            "stoch_ok": True,
                            "watch_mode": "quad_stoch_m15_m30_1h_4h",
                        },
                    )
                    quad_stoch.append(
                        StochWatchCandidate(
                            symbol=sym,
                            side=quad_side,
                            close=float(c_list[i]),
                            entry_filters=quad_filt,
                        )
                    )
        expected = stoch_watch_side(d)
        if expected is None:
            continue
        pack_htf = fetch_klines_ohlc(http, sym, interval=htf_iv, limit=need)
        if pack_htf is None:
            continue
        htf_closes, htf_stamps, _, _ = pack_htf
        ok, hmeta = htf_confirms_last_arrow(htf_closes, htf_stamps, expected)
        if not ok:
            continue
        stoch = stoch_meta_last_closed(expected, h_list, l_list, c_list, bar_index=i)
        filt = _watch_filt(
            sym,
            expected,
            {
                **stoch,
                **hmeta,
                **flat_meta,
                "signal_tf": stoch_iv,
                "watch_mode": "stoch_m15_d",
                "arrow_tf": arrow_iv,
                "expected_side": expected,
            },
        )
        cand = StochWatchCandidate(
            symbol=sym,
            side=expected,
            close=float(c_list[i]),
            entry_filters=filt,
        )
        watch.append(cand)
        if on_found is not None:
            try:
                on_found(cand)
            except Exception:
                log.exception("em6 watch on_found %s", sym)
    elapsed = _time.time() - t0
    log.info(
        "em6 watch scan done: %s watch + %s 3TF + %s 4TF (universe %s) in %.1fs",
        len(watch),
        len(triple_stoch),
        len(quad_stoch),
        lim,
        elapsed,
    )
    return watch, triple_stoch, quad_stoch


def scan_stoch_entries_for_watch(
    http: Any,
    *,
    now_ms: int,
    watch: list[StochWatchCandidate],
    arrow_interval: str | None = None,
    use_watch_stoch_prefill: bool = False,
) -> list[NwArrowSignal]:
    """Лёгкий проход: M5 NW только для символов в watch."""
    import time as _time

    if not watch:
        return []
    t0 = _time.time()
    stoch_iv = config.em6_bybit_entry_interval()
    arrow_iv = str(arrow_interval or config.em6_bybit_entry_arrow_interval())
    need = config.em6_bybit_nw_kline_limit()
    log.info(
        "em6 entry scan start: %s symbols (%sm NW)",
        len(watch),
        arrow_iv,
    )
    entries: list[NwArrowSignal] = []
    for cand in watch:
        pack15 = fetch_klines_ohlc(http, cand.symbol, interval=stoch_iv, limit=need)
        pack5 = fetch_klines_ohlc(http, cand.symbol, interval=arrow_iv, limit=need)
        if pack15 is None or pack5 is None:
            continue
        s_closes, s_stamps, s_highs, s_lows = pack15
        a_closes, a_stamps, a_highs, a_lows = pack5
        prefill = None
        if use_watch_stoch_prefill and (cand.entry_filters or {}).get("stoch_ok"):
            prefill = dict(cand.entry_filters or {})
        sig = nw_last_closed_arrow_signal(
            cand.symbol,
            now_ms,
            required_side=cand.side,
            stoch_interval=stoch_iv,
            stoch_closes=s_closes,
            stoch_timestamps=s_stamps,
            stoch_highs=s_highs,
            stoch_lows=s_lows,
            arrow_interval=arrow_iv,
            arrow_closes=a_closes,
            arrow_timestamps=a_stamps,
            arrow_highs=a_highs,
            arrow_lows=a_lows,
            stoch_prefill=prefill,
        )
        if sig is None:
            continue
        ef = dict(sig.entry_filters)
        for k, v in cand.entry_filters.items():
            if str(k).startswith("htf"):
                ef[k] = v
        entries.append(
            NwArrowSignal(
                symbol=sig.symbol,
                side=sig.side,
                arrow=sig.arrow,
                bar_ts=sig.bar_ts,
                close=sig.close,
                nw_out=sig.nw_out,
                bandwidth=sig.bandwidth,
                pending=False,
                entry_filters=ef,
            )
        )
    elapsed = _time.time() - t0
    log.info(
        "em6 entry scan done: %s signals (%s watch) in %.1fs",
        len(entries),
        len(watch),
        elapsed,
    )
    return entries


def scan_stoch_nw_universe(
    http: Any,
    *,
    now_ms: int,
    symbol_limit: int | None = None,
) -> StochNwUniverseScan:
    """Полный проход (watch + entry); для совместимости и тестов."""
    watch, _triple, _quad = scan_stoch_watch_universe(
        http, now_ms=now_ms, symbol_limit=symbol_limit
    )
    entries = scan_stoch_entries_for_watch(http, now_ms=now_ms, watch=watch)
    return StochNwUniverseScan(watch=watch, entries=entries)