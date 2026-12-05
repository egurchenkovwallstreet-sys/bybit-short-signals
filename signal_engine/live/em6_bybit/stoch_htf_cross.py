"""Пересечение %K и %D стохастика на старших TF (M15…4h) для журнала входа."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import numpy as np

import config
from signal_engine.live.em6_bybit.nw_entry_filters import (
    stochastic_d_smoothed,
    stochastic_k_smoothed,
)
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

CrossKind = Literal["up", "down", "none"]
KvD = Literal["above", "below", "equal"]

JOURNAL_HTF_INTERVALS: tuple[str, ...] = ("15", "30", "60", "240")
JOURNAL_HTF_LABELS: dict[str, str] = {
    "15": "M15",
    "30": "M30",
    "60": "1h",
    "240": "4h",
}


def classify_kd_cross(
    k_prev: float | None,
    d_prev: float | None,
    k_now: float | None,
    d_now: float | None,
) -> tuple[CrossKind | None, KvD | None]:
    if (
        k_prev is None
        or d_prev is None
        or k_now is None
        or d_now is None
        or not all(np.isfinite(x) for x in (k_prev, d_prev, k_now, d_now))
    ):
        return None, None
    if k_now > d_now:
        pos: KvD = "above"
    elif k_now < d_now:
        pos = "below"
    else:
        pos = "equal"
    if k_prev <= d_prev and k_now > d_now:
        return "up", pos
    if k_prev >= d_prev and k_now < d_now:
        return "down", pos
    return "none", pos


def stoch_kd_cross_on_closed_bars(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    *,
    bar_ts: int,
) -> dict[str, Any]:
    """K/D на последнем закрытом баре и пересечение vs пред. бар."""
    min_len = config.em6_bybit_stoch_k_len() + 2
    if len(closes) < min_len:
        return {
            "bar_ts": bar_ts,
            "error": "insufficient_bars",
        }
    i = len(closes) - 1
    k_now = stochastic_k_smoothed(highs, lows, closes, i)
    d_now = stochastic_d_smoothed(highs, lows, closes, i)
    k_prev = stochastic_k_smoothed(highs, lows, closes, i - 1)
    d_prev = stochastic_d_smoothed(highs, lows, closes, i - 1)
    cross, k_vs_d = classify_kd_cross(k_prev, d_prev, k_now, d_now)
    return {
        "bar_ts": bar_ts,
        "stoch_k": round(k_now, 2) if k_now is not None and np.isfinite(k_now) else None,
        "stoch_d": round(d_now, 2) if d_now is not None and np.isfinite(d_now) else None,
        "stoch_k_prev": round(k_prev, 2)
        if k_prev is not None and np.isfinite(k_prev)
        else None,
        "stoch_d_prev": round(d_prev, 2)
        if d_prev is not None and np.isfinite(d_prev)
        else None,
        "kd_cross": cross,
        "k_vs_d": k_vs_d,
    }


def _cross_summary(by_tf: dict[str, Any]) -> str:
    parts: list[str] = []
    for iv in JOURNAL_HTF_INTERVALS:
        lbl = JOURNAL_HTF_LABELS.get(iv, iv)
        row = by_tf.get(iv) or {}
        c = row.get("kd_cross")
        if c == "up":
            parts.append(f"{lbl} K↑D")
        elif c == "down":
            parts.append(f"{lbl} K↓D")
        elif c == "none" or c is None:
            kv = row.get("k_vs_d")
            if kv == "above":
                parts.append(f"{lbl} K>D")
            elif kv == "below":
                parts.append(f"{lbl} K<D")
            else:
                parts.append(f"{lbl} —")
        else:
            parts.append(f"{lbl} —")
    return " · ".join(parts)


def capture_htf_stoch_kd_cross_journal(
    http: Any,
    symbol: str,
    *,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Снимок K/D-пересечений M15, M30, 1h, 4h для entry_json журнала."""
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    need = config.em6_bybit_nw_kline_limit()
    by_tf: dict[str, Any] = {}
    for iv in JOURNAL_HTF_INTERVALS:
        pack = fetch_klines_ohlc(http, symbol, interval=iv, limit=need)
        if pack is None:
            by_tf[iv] = {
                "interval": iv,
                "label": JOURNAL_HTF_LABELS.get(iv, iv),
                "error": "no_klines",
            }
            continue
        closes, stamps, highs, lows = pack
        bars = [
            Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
            for i in range(len(closes))
        ]
        closed = closed_bars(bars, iv, now_ms)
        if len(closed) < config.em6_bybit_stoch_k_len() + 2:
            by_tf[iv] = {
                "interval": iv,
                "label": JOURNAL_HTF_LABELS.get(iv, iv),
                "error": "insufficient_bars",
            }
            continue
        h_list = [b.high for b in closed]
        l_list = [b.low for b in closed]
        c_list = [b.close for b in closed]
        meta = stoch_kd_cross_on_closed_bars(
            h_list,
            l_list,
            c_list,
            bar_ts=int(closed[-1].timestamp),
        )
        by_tf[iv] = {
            "interval": iv,
            "label": JOURNAL_HTF_LABELS.get(iv, iv),
            **meta,
        }
    payload: dict[str, Any] = {
        "captured_ms": now_ms,
        "symbol": symbol,
        "by_tf": by_tf,
        "summary": _cross_summary(by_tf),
    }
    return payload