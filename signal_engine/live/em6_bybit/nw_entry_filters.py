"""Фильтры входа NW Smoothers: не флэт + структура парных стрелок (NW out)."""

from __future__ import annotations

from typing import Any

import numpy as np

import config
from signal_engine.live.em6_bybit.nadaraya_watson import Side, arrow_at_index


def nw_previous_same_side_out(out: np.ndarray, bar_index: int, side: Side) -> float | None:
    """Значение NW на баре предыдущей стрелки того же направления."""
    if bar_index < 2:
        return None
    for j in range(bar_index - 1, 1, -1):
        prev_side, arrow = arrow_at_index(out, j)
        if prev_side != side or arrow is None:
            continue
        v = float(out[j])
        if np.isfinite(v):
            return v
    return None


def nw_arrow_structure_ok(
    side: Side,
    current_nw: float,
    previous_nw: float | None,
) -> bool:
    if previous_nw is None or not np.isfinite(current_nw):
        return False
    if side == "long":
        return previous_nw < current_nw
    return previous_nw > current_nw


def nw_flat_range_pct(
    highs: list[float],
    lows: list[float],
    *,
    start: int,
    end: int,
) -> float | None:
    if end < start or end >= len(highs) or end >= len(lows):
        return None
    seg_h = highs[start : end + 1]
    seg_l = lows[start : end + 1]
    if not seg_h:
        return None
    hi = max(seg_h)
    lo = min(seg_l)
    if hi <= 0 or lo <= 0:
        return None
    mid = (hi + lo) / 2.0
    if mid <= 0:
        return None
    return (hi - lo) / mid * 100.0


def nw_flat_swing_pct(out: np.ndarray, *, start: int, end: int) -> float | None:
    if end < start or end >= len(out):
        return None
    a = float(out[start])
    b = float(out[end])
    if not np.isfinite(a) or not np.isfinite(b) or abs(b) < 1e-12:
        return None
    return abs(b - a) / abs(b) * 100.0


def nw_market_not_flat(
    highs: list[float],
    lows: list[float],
    out: np.ndarray,
    bar_index: int,
) -> tuple[bool, dict[str, Any]]:
    """
    Флэт (консолидация): узкий диапазон цены и слабый ход линии NW за lookback 1h баров.
  Достаточно движения, если выполнены оба порога (цена И NW).
    """
    lookback = config.em6_bybit_nw_flat_bars()
    min_range = config.em6_bybit_nw_flat_min_range_pct()
    min_nw = config.em6_bybit_nw_flat_min_nw_swing_pct()
    need = max(8, lookback // 2)
    start = max(0, bar_index - lookback + 1)
    if bar_index - start + 1 < need:
        meta = {"flat_ok": False, "flat_reason": "warmup", "flat_bars": bar_index - start + 1}
        return False, meta
    range_pct = nw_flat_range_pct(highs, lows, start=start, end=bar_index)
    swing_pct = nw_flat_swing_pct(out, start=start, end=bar_index)
    if range_pct is None or swing_pct is None:
        meta = {"flat_ok": False, "flat_reason": "nan"}
        return False, meta
    ok = range_pct >= min_range and swing_pct >= min_nw
    meta = {
        "flat_ok": ok,
        "flat_range_pct": round(range_pct, 4),
        "flat_nw_swing_pct": round(swing_pct, 4),
        "flat_min_range_pct": min_range,
        "flat_min_nw_swing_pct": min_nw,
        "flat_bars": bar_index - start + 1,
    }
    return ok, meta


def nw_entry_allowed(
    *,
    side: Side,
    bar_index: int,
    current_nw: float,
    highs: list[float],
    lows: list[float],
    out: np.ndarray,
) -> tuple[bool, dict[str, Any]]:
    flat_ok, flat_meta = nw_market_not_flat(highs, lows, out, bar_index)
    prev_nw = nw_previous_same_side_out(out, bar_index, side)
    struct_ok = nw_arrow_structure_ok(side, current_nw, prev_nw)
    meta: dict[str, Any] = {
        **flat_meta,
        "structure_ok": struct_ok,
        "nw_out": current_nw,
        "prev_same_side_nw_out": prev_nw,
    }
    ok = flat_ok and struct_ok
    meta["entry_filters_ok"] = ok
    return ok, meta