"""Претенденты NB3: стох %D на M3 + M5 + M15 в одной зоне (≤20 long / ≥80 short)."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import config
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.rest_nw_universe import (
    StochWatchCandidate,
    fetch_klines_ohlc,
    fetch_stoch_d,
    top_linear_usdt_symbols,
)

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
    """Топ-N: только NB3 — M3/M5/M15 %D синхронно (20 / 80). Без M15+4H и без flat NB1."""
    import time as _time

    t0 = _time.time()
    lim = symbol_limit or config.em6_bybit_nw_universe_top()
    long_max = config.em6_nb3_stoch_long_max()
    short_min = config.em6_nb3_stoch_short_min()
    arrow_iv = config.em6_bybit_entry_arrow_interval()
    log.info(
        "em6 nb3 watch scan start: top %s (stoch M3+M5+M15 ≤%.0f / ≥%.0f)",
        lim,
        long_max,
        short_min,
    )
    sym_list = symbols if symbols is not None else top_linear_usdt_symbols(http, limit=lim)
    need = config.em6_bybit_nw_kline_limit()
    watch: list[StochWatchCandidate] = []
    for sym in sym_list:
        d3 = fetch_stoch_d(http, sym, "3", now_ms=now_ms)
        d5 = fetch_stoch_d(http, sym, "5", now_ms=now_ms)
        d15 = fetch_stoch_d(http, sym, "15", now_ms=now_ms)
        side = nb3_stoch_side(d3, d5, d15, long_max=long_max, short_min=short_min)
        if side is None:
            continue
        pack15 = fetch_klines_ohlc(http, sym, interval="15", limit=need)
        close = 0.0
        if pack15 is not None and pack15[0]:
            close = float(pack15[0][-1])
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
            "signal_tf": "15",
            "arrow_tf": arrow_iv,
            "expected_side": side,
            "nb3_no_nb1_flat": True,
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