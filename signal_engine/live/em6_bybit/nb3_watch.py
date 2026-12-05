"""Претенденты NB3: стох %D на M3 + M5 + M15 в одной зоне (≤20 long / ≥80 short)."""

from __future__ import annotations

import logging
from typing import Literal

import config
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.rest_nw_universe import StochWatchCandidate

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
    """Топ-N NB3 only (скрипты); prod — unified watch."""
    from signal_engine.live.em6_bybit.unified_watch import scan_unified_watch_universe

    res = scan_unified_watch_universe(
        http,
        now_ms=now_ms,
        symbol_limit=symbol_limit,
        symbols=symbols,
        include_nb3=True,
    )
    return res.nb3_watch