"""Stoch M15: однократное ужесточение trail до 10% ROE при экстремуме против позиции."""

from __future__ import annotations

import time
from typing import Any

import config
from signal_engine.live.em6_bybit.nw_entry_filters import stochastic_k_smoothed
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars


def stoch_extreme_cross_for_trail(side: str, k_prev: float | None, k_now: float | None) -> bool:
    """Противоположная зона входа: long → верх (short_min), short → низ (long_max)."""
    if k_prev is None or k_now is None:
        return False
    hi = config.em6_bybit_stoch_short_min()
    lo = config.em6_bybit_stoch_long_max()
    if side == "long":
        return k_prev < hi and k_now >= hi
    if side == "short":
        return k_prev > lo and k_now <= lo
    return False


def m15_stoch_cross_event(
    candles: list[dict[str, Any]],
    side: str,
    *,
    now_ms: int | None = None,
) -> tuple[bool, dict[str, Any]]:
    """
    На последнем закрытом 15m: переход в противоположную стох-зону (70/30).
    """
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    if len(candles) < 20:
        return False, {"stoch_trail_reason": "warmup"}
    bars = [
        Bar(
            int(c.get("timestamp") or 0),
            float(c.get("open") or c.get("close") or 0),
            float(c.get("high") or 0),
            float(c.get("low") or 0),
            float(c.get("close") or 0),
            0.0,
        )
        for c in candles
        if c.get("timestamp")
    ]
    closed = closed_bars(bars, "15", now)
    if len(closed) < 20:
        return False, {"stoch_trail_reason": "no_closed"}
    highs = [b.high for b in closed]
    lows = [b.low for b in closed]
    closes = [b.close for b in closed]
    i = len(closed) - 1
    bar_ts = int(closed[i].timestamp)
    k_now = stochastic_k_smoothed(highs, lows, closes, i)
    k_prev = stochastic_k_smoothed(highs, lows, closes, i - 1) if i >= 1 else None
    ok = stoch_extreme_cross_for_trail(side, k_prev, k_now)
    meta = {
        "stoch_trail_cross": ok,
        "stoch_m15_bar_ts": bar_ts,
        "stoch_k_prev": round(k_prev, 2) if k_prev is not None else None,
        "stoch_k_now": round(k_now, 2) if k_now is not None else None,
    }
    return ok, meta