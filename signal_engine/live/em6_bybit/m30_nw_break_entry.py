"""Вход NB1: пробой NW smoother на M30 + close по сторону пробоя."""

from __future__ import annotations

from typing import Any

import numpy as np

import config
from signal_engine.live.em6_bybit.nadaraya_watson import NwArrowSignal, Side, nw_smoother_line
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

M30_INTERVAL = "30"


def m30_nw_line_at_index(
    closes: list[float],
    bar_index: int,
) -> tuple[float | None, dict[str, Any]]:
    """NW smoother на закрытых M30 до bar_index включительно."""
    meta: dict[str, Any] = {"m30_nw_interval": M30_INTERVAL}
    min_need = config.em6_bybit_nw_smoother_min_bars()
    if bar_index < 0 or bar_index >= len(closes) or len(closes) < min_need:
        meta["nb1_reason"] = "m30_nw_warmup"
        return None, meta
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    out = nw_smoother_line(
        np.asarray(closes, dtype=float),
        h=h,
        window=window,
        repaint=config.em6_bybit_nw_entry_repaint(),
    )
    nw = float(out[bar_index])
    if not np.isfinite(nw):
        meta["nb1_reason"] = "m30_nw_nan"
        return None, meta
    meta["m30_nw_out"] = round(nw, 8)
    meta["m30_nw_bandwidth"] = h
    return nw, meta


def m30_nw_position_side_at_bar(
    closes: list[float],
    bar_index: int,
) -> tuple[Side | None, dict[str, Any]]:
    """Short: close выше NW; long: close ниже NW (последняя закрытая M30)."""
    nw, meta = m30_nw_line_at_index(closes, bar_index)
    if nw is None:
        return None, meta
    close = float(closes[bar_index])
    meta["m30_close"] = round(close, 8)
    if nw <= 0:
        meta["nb1_reason"] = "m30_nw_warmup"
        return None, meta
    stretch_pct = (close - nw) / nw * 100.0
    meta["m30_nw_stretch_pct"] = round(stretch_pct, 4)
    eps = 1e-12
    if close > nw + eps:
        meta["m30_nw_position"] = "above"
        return "short", meta
    if close < nw - eps:
        meta["m30_nw_position"] = "below"
        return "long", meta
    meta["nb1_reason"] = "m30_nw_on_line"
    return None, meta


def m30_nw_position_side_from_pack(
    pack30: tuple[list[float], list[int], list[float], list[float]],
    now_ms: int,
) -> tuple[Side | None, dict[str, Any]]:
    a_closes, a_stamps, a_highs, a_lows = pack30
    bars = [
        Bar(a_stamps[i], a_closes[i], a_highs[i], a_lows[i], a_closes[i], 0.0)
        for i in range(len(a_closes))
    ]
    closed = closed_bars(bars, M30_INTERVAL, now_ms)
    if len(closed) < config.em6_bybit_nw_smoother_min_bars():
        return None, {"nb1_reason": "m30_nw_warmup"}
    c_list = [b.close for b in closed]
    return m30_nw_position_side_at_bar(c_list, len(c_list) - 1)


def m30_nw_break_side_at_bar(
    closes: list[float],
    out: np.ndarray,
    bar_index: int,
) -> Side | None:
    """Short: было ≥ NW, close ниже NW; long зеркально."""
    if bar_index < 1 or bar_index >= len(closes):
        return None
    if np.isnan(out[bar_index]) or np.isnan(out[bar_index - 1]):
        return None
    c_prev = float(closes[bar_index - 1])
    c_now = float(closes[bar_index])
    o_prev = float(out[bar_index - 1])
    o_now = float(out[bar_index])
    d_prev = c_prev - o_prev
    d_now = c_now - o_now
    eps = 1e-12
    if d_prev >= -eps and d_now < -eps:
        return "short"
    if d_prev <= eps and d_now > eps:
        return "long"
    return None


def nw_m30_break_entry_signal(
    symbol: str,
    now_ms: int,
    *,
    required_side: Side | None = None,
    pack30: tuple[list[float], list[int], list[float], list[float]],
    prefill: dict[str, Any],
    skip_ema20_veto: bool = False,
) -> NwArrowSignal | None:
    """Последняя закрытая M30: пробой NW; сторона входа = сторона пробоя (не бокса watch)."""
    a_closes, a_stamps, a_highs, a_lows = pack30
    bars = [
        Bar(a_stamps[i], a_closes[i], a_highs[i], a_lows[i], a_closes[i], 0.0)
        for i in range(len(a_closes))
    ]
    closed = closed_bars(bars, M30_INTERVAL, now_ms)
    min_need = config.em6_bybit_nw_smoother_min_bars()
    if len(closed) < min_need:
        return None
    c_list = [b.close for b in closed]
    t_list = [b.timestamp for b in closed]
    i_last = len(c_list) - 1
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    out = nw_smoother_line(
        np.asarray(c_list, dtype=float),
        h=h,
        window=window,
        repaint=config.em6_bybit_nw_entry_repaint(),
    )
    side = m30_nw_break_side_at_bar(c_list, out, i_last)
    if side is None:
        return None
    if required_side is not None and side != required_side:
        return None
    veto_meta: dict[str, Any] = {}
    if not skip_ema20_veto:
        from signal_engine.live.em6_bybit.m30_ema20_entry_veto import (
            ema20_veto_from_m30_pack,
        )

        veto_block, veto_meta = ema20_veto_from_m30_pack(side, pack30, now_ms)
        if veto_block:
            return None
    cur_nw = float(out[i_last])
    arrow = "down" if side == "short" else "up"
    ef = {
        **prefill,
        **veto_meta,
        "stoch_kd_entry_required": False,
        "stoch_ok": True,
        "signal_tf": M30_INTERVAL,
        "arrow_tf": M30_INTERVAL,
        "entry_kd_tf": M30_INTERVAL,
        "entry_logic": "nb1_m30_nw_break_direction",
        "nw_out": cur_nw,
        "entry_arrow_lookback_bars": 1,
        "entry_arrow_bars_ago": 0,
        "m30_nw_break": True,
        "cross": "lower" if side == "long" else "upper",
    }
    return NwArrowSignal(
        symbol=symbol,
        side=side,
        arrow=arrow,
        bar_ts=int(t_list[i_last]),
        close=float(c_list[i_last]),
        nw_out=cur_nw,
        bandwidth=h,
        pending=False,
        entry_filters=ef,
    )