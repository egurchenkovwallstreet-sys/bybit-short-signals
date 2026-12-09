"""Фильтр «пилы»: слишком частые пересечения close и линии NW smoother."""

from __future__ import annotations

from typing import Any

import numpy as np

import config
from signal_engine.live.em6_bybit.nadaraya_watson import Side, nw_smoother_line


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


def _cross_indices(
    arr: np.ndarray,
    out: np.ndarray,
    start: int,
    bar_index: int,
) -> list[int]:
    indices: list[int] = []
    for i in range(start, bar_index + 1):
        if np.isnan(out[i]) or np.isnan(out[i - 1]):
            continue
        d0 = float(arr[i - 1]) - float(out[i - 1])
        d1 = float(arr[i]) - float(out[i])
        if abs(d0) < 1e-15 or abs(d1) < 1e-15:
            continue
        if (d0 > 0) != (d1 > 0):
            indices.append(i)
    return indices


def _signal_cross_bar(
    indices: list[int],
    arr: np.ndarray,
    out: np.ndarray,
    *,
    side: Side | None,
) -> int | None:
    """Последнее пересечение, после которого close на стороне претендента (short выше NW, long ниже)."""
    if not indices:
        return None
    if side is not None:
        eps = 1e-15
        for i in reversed(indices):
            d1 = float(arr[i]) - float(out[i])
            if side == "short" and d1 > eps:
                return i
            if side == "long" and d1 < -eps:
                return i
    return indices[-1]


def count_nw_smoother_price_crosses(
    closes: list[float],
    bar_index: int,
    *,
    interval: str | None = None,
    side: Side | None = None,
) -> tuple[int | None, dict[str, Any]]:
    """
    Пересечения close с NW smoother в окне lookback.

    Для претендента: считаем только пересечения **до** последнего сигнального;
    само сигнальное (последнее в сторону бокса) не входит в счётчик.
    """
    iv = interval or config.em6_bybit_entry_interval()
    lookback = _lookback_bars(iv)
    max_cross = config.em6_bybit_nb1_nw_cross_max_count()
    meta: dict[str, Any] = {
        "nw_cross_lookback_hours": config.em6_bybit_nb1_nw_cross_lookback_hours(),
        "nw_cross_lookback_bars": lookback,
        "nw_cross_max_allowed": max_cross,
        "nw_cross_interval": iv,
        "nw_cross_excludes_signal": True,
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
    all_indices = _cross_indices(arr, out, start, bar_index)
    signal_i = _signal_cross_bar(all_indices, arr, out, side=side)
    if signal_i is None:
        before = len(all_indices)
    else:
        before = sum(1 for j in all_indices if j < signal_i)
    meta["nw_cross_total"] = len(all_indices)
    meta["nw_cross_signal_bar"] = signal_i
    meta["nw_cross_count"] = before
    meta["nw_cross_bars_used"] = bar_index - start + 1
    return before, meta


def nb1_nw_chop_blocked(
    closes: list[float],
    bar_index: int,
    *,
    interval: str | None = None,
    side: Side | None = None,
) -> tuple[bool, dict[str, Any]]:
    """True → исключить претендента (до сигнального пересечения пересечений > порога)."""
    count, meta = count_nw_smoother_price_crosses(
        closes, bar_index, interval=interval, side=side
    )
    max_cross = config.em6_bybit_nb1_nw_cross_max_count()
    if count is None:
        return False, meta
    blocked = count > max_cross
    meta["nw_chop_block"] = blocked
    if blocked:
        meta["nb1_reason"] = "nw_chop"
    return blocked, meta