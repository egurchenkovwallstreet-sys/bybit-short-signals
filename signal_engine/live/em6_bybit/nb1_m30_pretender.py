"""Претендент NB1: стох M30 (20/80) + EMA50/100/price vs EMA200 + наклон EMA200."""

from __future__ import annotations

from typing import Any

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.nw_entry_filters import (
    em6_entry_flat_blocked,
    stochastic_d_smoothed,
    stochastic_k_smoothed,
)
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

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


def m30_stoch_k_vs_d_ok(side: Side, k: float | None, d: float | None) -> bool:
    if k is None or d is None:
        return False
    fk, fd = float(k), float(d)
    if side == "long":
        return fk > fd + 1e-12
    return fk < fd - 1e-12


def m30_stoch_kd_last_closed(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    *,
    bar_index: int | None = None,
) -> dict[str, Any]:
    i = len(closes) - 1 if bar_index is None else bar_index
    if i < 0 or len(closes) < config.em6_bybit_stoch_k_len():
        return {
            "stoch_k_m30": None,
            "stoch_d_m30": None,
            "stoch_kd_entry_ok": False,
        }
    k = stochastic_k_smoothed(highs, lows, closes, i)
    d = stochastic_d_smoothed(highs, lows, closes, i)
    return {
        "stoch_k_m30": round(k, 2) if k is not None else None,
        "stoch_d_m30": round(d, 2) if d is not None else None,
        "stoch_k": round(k, 2) if k is not None else None,
        "stoch_d": round(d, 2) if d is not None else None,
    }


def verify_nb1_m30_pretender_http(
    http: Any,
    symbol: str,
    side: Side,
    now_ms: int,
) -> tuple[bool, dict[str, Any]]:
    """Повтор претендента на момент входа: флэт M15 + зона/EMA M30 + K vs D на M30."""
    from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc

    stoch_iv = config.em6_bybit_entry_interval()
    need = config.em6_bybit_nw_kline_limit()
    m30_need = max(need, 260)

    pack15 = fetch_klines_ohlc(http, symbol, interval=stoch_iv, limit=need)
    pack30 = fetch_klines_ohlc(http, symbol, interval="30", limit=m30_need)
    if pack15 is None or pack30 is None:
        return False, {"nb1_reason": "no_klines", "nb1_ok": False}

    def _closed(pack: tuple, iv: str):
        closes, stamps, highs, lows = pack
        bars = [
            Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
            for i in range(len(closes))
        ]
        closed = closed_bars(bars, iv, now_ms)
        if not closed:
            return None
        return (
            [b.high for b in closed],
            [b.low for b in closed],
            [b.close for b in closed],
            [int(b.timestamp) for b in closed],
        )

    m15 = _closed(pack15, stoch_iv)
    m30 = _closed(pack30, "30")
    if m15 is None or m30 is None:
        return False, {"nb1_reason": "insufficient_bars", "nb1_ok": False}
    mh, ml, mc, _ = m15
    h30, l30, c30, _ = m30
    if len(mc) < config.em6_bybit_stoch_k_len() or len(c30) < config.em6_bybit_stoch_k_len():
        return False, {"nb1_reason": "warmup", "nb1_ok": False}

    i15 = len(mc) - 1
    flat_block, flat_meta = em6_entry_flat_blocked(mh, ml, i15, interval=stoch_iv)
    meta: dict[str, Any] = {
        "nb1_ok": False,
        "watch_mode": "nb1_m30_pretender",
        "flat_block": flat_block,
        **flat_meta,
    }
    if flat_block:
        meta["nb1_reason"] = "flat_m15"
        return False, meta

    i30 = len(c30) - 1
    d30 = stochastic_d_smoothed(h30, l30, c30, i30)
    zone_side = m30_stoch_watch_side(d30)
    if zone_side is None or zone_side != side:
        meta["nb1_reason"] = "m30_stoch_zone"
        meta["stoch_d_m30"] = round(float(d30), 2) if d30 is not None else None
        return False, meta

    pret_ok, pret_meta = nb1_m30_pretender_ok(side, c30)
    meta.update(pret_meta)
    if not pret_ok:
        return False, meta

    kd = m30_stoch_kd_last_closed(h30, l30, c30, bar_index=i30)
    meta.update(kd)
    kd_ok = m30_stoch_k_vs_d_ok(side, kd.get("stoch_k_m30"), kd.get("stoch_d_m30"))
    meta["stoch_kd_entry_ok"] = kd_ok
    meta["stoch_ok"] = kd_ok
    if not kd_ok:
        meta["nb1_reason"] = "m30_stoch_kd"
        meta["nb1_ok"] = False
        return False, meta

    meta["nb1_ok"] = True
    meta["signal_tf"] = stoch_iv
    return True, meta