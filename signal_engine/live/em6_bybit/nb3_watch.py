"""Претенденты NB3: стох %D на M3 + M5 + M15 в одной зоне (≤20 long / ≥80 short)."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import config
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.nw_entry_filters import em6_entry_flat_blocked
from signal_engine.live.em6_bybit.rest_nw_universe import (
    StochWatchCandidate,
    fetch_klines_ohlc,
    stoch_d_from_ohlc_pack,
    watch_universe_symbols,
)
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

NB3_STOCH_INTERVALS = ("3", "5", "15")


def nb3_stoch_side(
    d_m3: float | None,
    d_m5: float | None,
    d_m15: float | None,
    *,
    long_max: float | None = None,
    short_min: float | None = None,
) -> Side | None:
    """Все три TF в зоне: long ≤ long_max или short ≥ short_min."""
    if d_m3 is None or d_m5 is None or d_m15 is None:
        return None
    lo = float(long_max if long_max is not None else config.em6_nb3_stoch_long_max())
    hi = float(short_min if short_min is not None else config.em6_nb3_stoch_short_min())
    if d_m3 <= lo + 1e-9 and d_m5 <= lo + 1e-9 and d_m15 <= lo + 1e-9:
        return "long"
    if d_m3 + 1e-9 >= hi and d_m5 + 1e-9 >= hi and d_m15 + 1e-9 >= hi:
        return "short"
    return None


def scan_nb3_stoch_watch_universe(
    http: Any,
    *,
    now_ms: int,
    symbol_limit: int | None = None,
    symbols: list[str] | None = None,
) -> list[StochWatchCandidate]:
    """Топ-N: M3/M5/M15 %D (20/80); флэт M15 как NB1; без M15+4H."""
    import time as _time

    t0 = _time.time()
    lim = symbol_limit or config.em6_bybit_nw_universe_top()
    long_max = config.em6_nb3_stoch_long_max()
    short_min = config.em6_nb3_stoch_short_min()
    arrow_iv = config.em6_bybit_entry_arrow_interval()
    stoch_iv = config.em6_bybit_entry_interval()
    min_turn = config.em6_bybit_watch_min_turnover_usdt()
    log.info(
        "em6 nb3 watch scan start: top %s (stoch M3+M5+M15 ≤%.0f / ≥%.0f, flat M%s, turnover≥%.0f)",
        lim,
        long_max,
        short_min,
        stoch_iv,
        min_turn,
    )
    sym_list = watch_universe_symbols(http, limit=lim, symbols=symbols)
    need = config.em6_bybit_nw_kline_limit()
    watch: list[StochWatchCandidate] = []
    for sym in sym_list:
        pack15 = fetch_klines_ohlc(http, sym, interval=stoch_iv, limit=need)
        if pack15 is None:
            continue
        closes, stamps, highs, lows = pack15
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
                "em6 nb3 flat skip %s: range %.2f%% <= %.2f%%",
                sym,
                flat_meta.get("flat_range_pct"),
                flat_meta.get("flat_max_range_pct"),
            )
            continue
        close = float(c_list[i])
        pack3 = fetch_klines_ohlc(http, sym, interval="3", limit=need)
        pack5 = fetch_klines_ohlc(http, sym, interval="5", limit=need)
        d3 = stoch_d_from_ohlc_pack(pack3, "3", now_ms=now_ms)
        d5 = stoch_d_from_ohlc_pack(pack5, "5", now_ms=now_ms)
        d15 = stoch_d_from_ohlc_pack(pack15, stoch_iv, now_ms=now_ms)
        side = nb3_stoch_side(d3, d5, d15, long_max=long_max, short_min=short_min)
        if side is None:
            continue
        filt: dict[str, Any] = {
            "nb3_stoch_mtf": True,
            "stoch_d_m3": round(float(d3), 2) if d3 is not None else None,
            "stoch_d_m5": round(float(d5), 2) if d5 is not None else None,
            "stoch_d_m15": round(float(d15), 2) if d15 is not None else None,
            "stoch_d": round(float(d15), 2) if d15 is not None else None,
            "stoch_ok": True,
            "stoch_long_max": long_max,
            "stoch_short_min": short_min,
            "watch_mode": "nb3_stoch_m3_m5_m15",
            "strategy_line": "nb3",
            "signal_tf": stoch_iv,
            "arrow_tf": arrow_iv,
            "expected_side": side,
            **flat_meta,
        }
        if config.em6_bybit_watch_enrich_research():
            from signal_engine.live.em6_bybit.entry_research import (
                enrich_candidate_entry_filters,
            )

            filt = enrich_candidate_entry_filters(
                http, sym, side, filt, now_ms=now_ms
            )
        watch.append(
            StochWatchCandidate(
                symbol=sym,
                side=side,
                close=close,
                entry_filters=filt,
            )
        )
    elapsed = _time.time() - t0
    log.info(
        "em6 nb3 watch scan done: %s candidates (universe %s) in %.1fs",
        len(watch),
        lim,
        elapsed,
    )
    return watch