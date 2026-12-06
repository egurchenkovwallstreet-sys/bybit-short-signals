"""Претендент NB1: стох M30 (20/80) + EMA50/100/price vs EMA200 + наклон EMA200."""

from __future__ import annotations

from typing import Any

from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.nadaraya_watson import Side

M30_STOCH_LONG_MAX = 20.0
M30_STOCH_SHORT_MIN = 80.0


def m30_stoch_watch_side(stoch_d: float | None) -> Side | None:
    if stoch_d is None:
        return None
    d = float(stoch_d)
    if d <= M30_STOCH_LONG_MAX + 1e-9:
        return "long"
    if d + 1e-9 >= M30_STOCH_SHORT_MIN:
        return "short"
    return None


def nb1_m30_pretender_ok(side: Side, closes: list[float]) -> tuple[bool, dict[str, Any]]:
    need = 201
    if len(closes) < need:
        return False, {"nb1_reason": "m30_warmup", "nb1_ok": False}
    e50s = ema(closes, 50)
    e100s = ema(closes, 100)
    e200s = ema(closes, 200)
    i = len(closes) - 1
    e50 = e50s[i]
    e100 = e100s[i]
    e200 = e200s[i]
    e200_prev = e200s[i - 1]
    if e50 is None or e100 is None or e200 is None or e200_prev is None:
        return False, {"nb1_reason": "ema_warmup", "nb1_ok": False}
    close = float(closes[i])
    meta: dict[str, Any] = {
        "nb1_ok": False,
        "signal_tf": "30",
        "watch_mode": "nb1_m30_pretender",
        "ema50_m30": round(float(e50), 8),
        "ema100_m30": round(float(e100), 8),
        "ema200_m30": round(float(e200), 8),
        "ema200_m30_prev": round(float(e200_prev), 8),
        "close_m30": round(close, 8),
    }
    f50, f100, f200, f200p = float(e50), float(e100), float(e200), float(e200_prev)
    if side == "long":
        ok = (
            f200 > f200p + 1e-12
            and close > f200 + 1e-12
            and f50 > f200 + 1e-12
            and f100 > f200 + 1e-12
        )
        if not ok:
            meta["nb1_reason"] = "m30_long_ema_stack"
    else:
        ok = (
            f200 < f200p - 1e-12
            and close < f200 - 1e-12
            and f50 < f200 - 1e-12
            and f100 < f200 - 1e-12
        )
        if not ok:
            meta["nb1_reason"] = "m30_short_ema_stack"
    meta["nb1_ok"] = ok
    return ok, meta