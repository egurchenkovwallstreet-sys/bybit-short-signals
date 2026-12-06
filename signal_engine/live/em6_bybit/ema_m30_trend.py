"""Тренд EMA100 на M30: растут / падают / флэт (|Δ| ≤ flat_pct)."""

from __future__ import annotations

from typing import Any

import config
from signal_engine.indicators import ema
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars


def ema100_m30_change_pct(closes: list[float]) -> tuple[str | None, float, float]:
    """Тренд по изменению EMA100 за lookback закрытых баров M30.

    Returns (trend, pct, ema100_now) где trend in up|down|None (флэт).
    """
    lookback = config.em6_bybit_ema_m30_trend_lookback_bars()
    flat = config.em6_bybit_ema_m30_trend_flat_pct()
    need = 100 + lookback
    if len(closes) < need:
        return None, 0.0, 0.0
    e100 = ema(closes, 100)
    i = len(closes) - 1
    j = i - lookback
    now_v = e100[i]
    old_v = e100[j]
    if now_v is None or old_v is None:
        return None, 0.0, 0.0
    f_now = float(now_v)
    f_old = float(old_v)
    if f_old <= 0:
        return None, 0.0, f_now
    pct = (f_now - f_old) / f_old * 100.0
    if pct > flat + 1e-12:
        return "up", pct, f_now
    if pct < -flat - 1e-12:
        return "down", pct, f_now
    return None, pct, f_now


def ema_m30_trend_view(
    symbol: str,
    trend: str,
    pct: float,
    ema100: float,
    close: float,
) -> dict[str, Any]:
    col = "EMA·▲ M30" if trend == "up" else "EMA·▼ M30"
    side = "long" if trend == "up" else "short"
    return {
        "symbol": symbol,
        "side": side,
        "trend": trend,
        "close": round(float(close), 8),
        "stretch_column": col,
        "ema_m30_pct": round(float(pct), 3),
        "ema100_m30": round(float(ema100), 8),
        "phase": "ema_m30_trend",
    }


def classify_symbol_ema_m30_trend(
    closes: list[float],
    stamps: list[float],
    highs: list[float],
    lows: list[float],
    *,
    symbol: str,
    now_ms: int,
) -> dict[str, Any] | None:
    bars = [
        Bar(int(stamps[i]), closes[i], highs[i], lows[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, "30", now_ms)
    if len(closed) < 100 + config.em6_bybit_ema_m30_trend_lookback_bars():
        return None
    c_list = [float(b.close) for b in closed]
    trend, pct, ema100 = ema100_m30_change_pct(c_list)
    if trend not in ("up", "down"):
        return None
    return ema_m30_trend_view(
        symbol, trend, pct, ema100, float(c_list[-1])
    )