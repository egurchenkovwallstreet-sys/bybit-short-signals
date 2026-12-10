"""4h swing-экстремумы: последние N локальных high/low (для уровней на графике и аналитики)."""

from __future__ import annotations

from typing import Any

from signal_engine.live.em6_bybit.h1_extreme_trend_lines import (
    SWING_PIVOT_BARS,
    _bar_dicts_to_bars,
    _swing_candidates,
)
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

H4_INTERVAL = "240"
DEFAULT_MAX_EXTREMES = 10


def swing_extremes_from_bars(
    bars: list[Bar],
    *,
    pivot: int = SWING_PIVOT_BARS,
    max_extremes: int = DEFAULT_MAX_EXTREMES,
) -> list[dict[str, Any]]:
    """Хронологический список swing high/low; оставляем последние max_extremes точек."""
    if not bars or max_extremes <= 0:
        return []
    p = max(1, min(int(pivot), 5))
    highs = _swing_candidates(bars, high=True, pivot=p)
    lows = _swing_candidates(bars, high=False, pivot=p)
    points: list[tuple[int, float, str, int]] = []
    for i, b in highs:
        points.append((i, float(b.high), "high", int(b.timestamp)))
    for i, b in lows:
        points.append((i, float(b.low), "low", int(b.timestamp)))
    points.sort(key=lambda row: (row[0], row[2]))
    if len(points) > max_extremes:
        points = points[-max_extremes:]
    return [
        {"bar_index": i, "price": price, "kind": kind, "ts_ms": ts}
        for i, price, kind, ts in points
    ]


def h4_extreme_levels_from_candles(
    candles: list[dict[str, Any]],
    *,
    now_ms: int,
    pivot: int = SWING_PIVOT_BARS,
    max_extremes: int = DEFAULT_MAX_EXTREMES,
) -> list[dict[str, Any]]:
    bars = _bar_dicts_to_bars(candles)
    closed = closed_bars(bars, H4_INTERVAL, now_ms)
    return swing_extremes_from_bars(
        closed, pivot=pivot, max_extremes=max_extremes
    )