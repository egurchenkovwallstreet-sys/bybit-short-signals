"""Фильтр «пилы»: слишком частые пересечения close и линии NW smoother."""

from __future__ import annotations

from typing import Any

import numpy as np

import config
from signal_engine.live.em6_bybit.nadaraya_watson import nw_smoother_line


def _lookback_bars(interval: str) -> int:
    hours = config.em6_bybit_nb1_nw_cross_lookback_hours()
    mins = {
        "1": 1,
        "3": 3,
        "5": 5,
        "15": 15,
        "30": 30,
        "60": 60,
        "240": 240,
    }.get(str(interval), 15)
    return max(2, int(hours * 60.0 / mins))


def count_nw_smoother_price_crosses(
    closes: list[float],
    bar_index: int,
    *,
    interval: str | None = None,
) -> tuple[int | None, dict[str, Any]]:
    """
    Число пересечений close с линией NW smoother на закрытых барах
    в окне lookback (по умолчанию 12h на entry TF).
    """
    iv = interval or config.em6_bybit_entry_interval()
    lookback = _lookback_bars(iv)
    max_cross = config.em6_bybit_nb1_nw_cross_max_count()
    meta: dict[str, Any] = {
        "nw_cross_lookback_hours": config.em6_bybit_nb1_nw_cross_lookback_hours(),
        "nw_cross_lookback_bars": lookback,
        "nw_cross_max_allowed": max_cross,
        "nw_cross_interval": iv,
    }
    min_bars = config.em6_bybit_nw_smoother_min_bars()
    if bar_index < min_bars or bar_index >= len(closes):
        meta["nw_cross_reason"] = "warmup"
        return None, meta
    start = bar_index - lookback + 1
    if start < min_bars:
        meta["nw_cross_reason"] = "warmup"
        meta["nw_cross_bars_used"] = bar_index - min_bars + 1
        return None, meta

    arr = np.asarray(closes, dtype=float)
    out = nw_smoother_line(
        arr,
        h=config.em6_bybit_nw_bandwidth(),
        window=config.em6_bybit_nw_window(),
        repaint=config.em6_bybit_nw_entry_repaint(),
    )
    crosses = 0
    for i in range(start, bar_index + 1):
        if np.isnan(out[i]) or np.isnan(out[i - 1]):
            continue
        d0 = float(arr[i - 1]) - float(out[i - 1])
        d1 = float(arr[i]) - float(out[i])
        if abs(d0) < 1e-15 or abs(d1) < 1e-15:
            continue
        if (d0 > 0) != (d1 > 0):
            crosses += 1
    meta["nw_cross_count"] = crosses
    meta["nw_cross_bars_used"] = bar_index - start + 1
    return crosses, meta


def nb1_nw_chop_blocked(
    closes: list[float],
    bar_index: int,
    *,
    interval: str | None = None,
) -> tuple[bool, dict[str, Any]]:
    """True → исключить претендента (пересечений NW больше порога)."""
    count, meta = count_nw_smoother_price_crosses(
        closes, bar_index, interval=interval
    )
    max_cross = config.em6_bybit_nb1_nw_cross_max_count()
    if count is None:
        return False, meta
    blocked = count > max_cross
    meta["nw_chop_block"] = blocked
    if blocked:
        meta["nb1_reason"] = "nw_chop"
    return blocked, meta