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


def em6_entry_flat_blocked(
    highs: list[float],
    lows: list[float],
    bar_index: int,
    *,
    interval: str | None = None,
) -> tuple[bool, dict[str, Any]]:
    """
    True = флэт (диапазон за lookback ≤ порога) → вход/претендент пропускаем.
    """
    iv = interval or config.em6_bybit_entry_interval()
    lookback = config.em6_bybit_flat_lookback_bars(iv)
    max_range = config.em6_bybit_flat_max_range_pct()
    start = max(0, bar_index - lookback + 1)
    bars_used = bar_index - start + 1
    if bars_used < max(8, lookback // 4):
        return False, {
            "flat_block": False,
            "flat_reason": "warmup",
            "flat_bars_used": bars_used,
            "flat_bars_need": lookback,
        }
    range_pct = nw_flat_range_pct(highs, lows, start=start, end=bar_index)
    if range_pct is None:
        return False, {"flat_block": False, "flat_reason": "nan"}
    is_flat = range_pct + 1e-9 <= max_range
    return is_flat, {
        "flat_block": is_flat,
        "flat_range_pct": round(range_pct, 4),
        "flat_max_range_pct": max_range,
        "flat_lookback_hours": config.em6_bybit_flat_lookback_hours(),
        "flat_bars_used": bars_used,
        "flat_interval": iv,
    }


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


def _stoch_raw_k(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    i: int,
    k_len: int,
) -> float | None:
    if i < k_len - 1:
        return None
    seg_h = highs[i - k_len + 1 : i + 1]
    seg_l = lows[i - k_len + 1 : i + 1]
    if not seg_h:
        return None
    hh = max(seg_h)
    ll = min(seg_l)
    c = float(closes[i])
    if hh <= ll:
        return 50.0
    return (c - ll) / (hh - ll) * 100.0


def stochastic_k_smoothed(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    bar_index: int,
    *,
    k_len: int | None = None,
    smooth_k: int | None = None,
) -> float | None:
    """%K (14,3) на close бара bar_index — как на графике."""
    k_len = k_len or config.em6_bybit_stoch_k_len()
    smooth_k = smooth_k or config.em6_bybit_stoch_smooth_k()
    need = k_len - 1 + max(smooth_k, 1) - 1
    if bar_index < need:
        return None
    raw: list[float] = []
    for i in range(k_len - 1, bar_index + 1):
        v = _stoch_raw_k(highs, lows, closes, i, k_len)
        if v is None:
            return None
        raw.append(v)
    if len(raw) < smooth_k:
        return None
    return sum(raw[-smooth_k:]) / smooth_k


def stochastic_d_smoothed(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    bar_index: int,
    *,
    smooth_d: int | None = None,
) -> float | None:
    """%D = SMA(%K, smooth_d) на баре bar_index."""
    smooth_d = smooth_d or config.em6_bybit_stoch_smooth_d()
    ks: list[float] = []
    for j in range(bar_index - smooth_d + 1, bar_index + 1):
        if j < 0:
            return None
        v = stochastic_k_smoothed(highs, lows, closes, j)
        if v is None or not np.isfinite(v):
            return None
        ks.append(float(v))
    if len(ks) < smooth_d:
        return None
    return sum(ks) / len(ks)


TRIPLE_STOCH_MTF_INTERVALS = ("15", "30", "60")


def _aligned_stoch_side(*vals: float | None) -> Side | None:
    if any(v is None or not np.isfinite(float(v)) for v in vals):
        return None
    lo = config.em6_bybit_stoch_long_max()
    hi = config.em6_bybit_stoch_short_min()
    if all(float(v) <= lo + 1e-9 for v in vals):
        return "long"
    if all(float(v) + 1e-9 >= hi for v in vals):
        return "short"
    return None


def triple_stoch_side(
    d_m15: float | None,
    d_m30: float | None,
    d_h1: float | None,
) -> Side | None:
    """Все три %D в long- или short-зоне — одна сторона."""
    return _aligned_stoch_side(d_m15, d_m30, d_h1)


def quad_stoch_side(
    d_m15: float | None,
    d_m30: float | None,
    d_h1: float | None,
    d_h4: float | None,
) -> Side | None:
    """M15, M30, 1h и 4h %D в одной зоне."""
    return _aligned_stoch_side(d_m15, d_m30, d_h1, d_h4)


def stoch_watch_side(stoch_d: float | None) -> Side | None:
    """Перекуп/перепрод %D на последнем закрытом M15 → ожидаемая сторона сделки."""
    if stoch_d is None or not np.isfinite(stoch_d):
        return None
    if stoch_d + 1e-9 >= config.em6_bybit_stoch_short_min():
        return "short"
    if stoch_d <= config.em6_bybit_stoch_long_max() + 1e-9:
        return "long"
    return None


def stoch_entry_ok(side: Side, stoch_d: float | None) -> bool:
    if stoch_d is None or not np.isfinite(stoch_d):
        return False
    if side == "long":
        return stoch_d <= config.em6_bybit_stoch_long_max()
    return stoch_d >= config.em6_bybit_stoch_short_min()


def _stoch_d_from_view(view: dict[str, Any]) -> float | None:
    ef = view.get("entry_json") or {}
    if not isinstance(ef, dict):
        ef = {}
    for key in ("stoch_d", "stoch_k"):
        raw = view.get(key)
        if raw is None:
            raw = ef.get(key)
        if raw is None:
            continue
        try:
            v = float(raw)
        except (TypeError, ValueError):
            continue
        if np.isfinite(v):
            return v
    return None


def candidate_m30_nw_rank(view: dict[str, Any]) -> float | None:
    """Выше ранг — дальше от NW M30 в сторону претендента (short выше, long ниже)."""
    ef = view.get("entry_json") or {}
    if not isinstance(ef, dict):
        return None
    wm = str(ef.get("watch_mode") or "")
    if wm not in ("nb1_price_move_6h", "nb1_opposite_pretender"):
        return None
    raw = ef.get("m30_nw_stretch_pct")
    if raw is None:
        return None
    try:
        pct = float(raw)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(pct):
        return None
    side = str(view.get("side") or "")
    if side == "short" and pct > 0:
        return pct
    if side == "long" and pct < 0:
        return -pct
    return 0.0


def candidate_stoch_rank(view: dict[str, Any]) -> float:
    """Выше ранг — глубже зона: long ниже 30, short выше 70."""
    d = _stoch_d_from_view(view)
    if d is None:
        return -1.0
    side = str(view.get("side") or "")
    lo = config.em6_bybit_stoch_long_max()
    hi = config.em6_bybit_stoch_short_min()
    if side == "long":
        score = lo - d
        if d <= lo + 1e-9:
            score += 100.0
        return score
    if side == "short":
        score = d - hi
        if d + 1e-9 >= hi:
            score += 100.0
        return score
    return abs(d - 50.0)


def candidate_panel_rank(view: dict[str, Any]) -> float:
    nw_rank = candidate_m30_nw_rank(view)
    if nw_rank is not None:
        return nw_rank
    return candidate_stoch_rank(view)


def sort_candidates_by_stoch(views: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        views,
        key=lambda v: (candidate_panel_rank(v), str(v.get("symbol") or "")),
        reverse=True,
    )


def stoch_meta_last_closed(
    side: Side,
    highs: list[float],
    lows: list[float],
    closes: list[float],
    bar_index: int | None = None,
) -> dict[str, Any]:
    """%D (и %K) на закрытом баре entry TF; зоны входа по %D."""
    i = len(closes) - 1 if bar_index is None else bar_index
    if i < 0 or len(closes) < config.em6_bybit_stoch_k_len():
        return {
            "stoch_k": None,
            "stoch_d": None,
            "stoch_ok": False,
            "stoch_zone_line": "d",
            "stoch_long_max": config.em6_bybit_stoch_long_max(),
            "stoch_short_min": config.em6_bybit_stoch_short_min(),
        }
    k = stochastic_k_smoothed(highs, lows, closes, i)
    d = stochastic_d_smoothed(highs, lows, closes, i)
    ok = stoch_entry_ok(side, d)
    return {
        "stoch_k": round(k, 2) if k is not None else None,
        "stoch_d": round(d, 2) if d is not None else None,
        "stoch_ok": ok,
        "stoch_zone_line": "d",
        "stoch_long_max": config.em6_bybit_stoch_long_max(),
        "stoch_short_min": config.em6_bybit_stoch_short_min(),
    }


def nw_entry_allowed(
    *,
    side: Side,
    bar_index: int,
    current_nw: float,
    highs: list[float],
    lows: list[float],
    closes: list[float],
    out: np.ndarray,
    interval: str = "60",
) -> tuple[bool, dict[str, Any]]:
    flat_ok, flat_meta = nw_market_not_flat(highs, lows, out, bar_index)
    prev_nw = nw_previous_same_side_out(out, bar_index, side)
    struct_ok = nw_arrow_structure_ok(side, current_nw, prev_nw)
    stoch_k = stochastic_k_smoothed(highs, lows, closes, bar_index)
    stoch_d = stochastic_d_smoothed(highs, lows, closes, bar_index)
    apply_stoch = interval == config.em6_bybit_entry_interval()
    stoch_ok = stoch_entry_ok(side, stoch_d) if apply_stoch else True
    meta: dict[str, Any] = {
        **flat_meta,
        "structure_ok": struct_ok,
        "nw_out": current_nw,
        "prev_same_side_nw_out": prev_nw,
        "stoch_k": round(stoch_k, 2) if stoch_k is not None else None,
        "stoch_d": round(stoch_d, 2) if stoch_d is not None else None,
        "stoch_ok": stoch_ok if apply_stoch else None,
        "stoch_long_max": config.em6_bybit_stoch_long_max(),
        "stoch_short_min": config.em6_bybit_stoch_short_min(),
    }
    ok = flat_ok and struct_ok and stoch_ok
    meta["entry_filters_ok"] = ok
    return ok, meta