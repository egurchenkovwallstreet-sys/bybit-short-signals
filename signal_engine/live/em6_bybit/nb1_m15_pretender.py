"""Претендент NB1: стох M15 (20/80) + EMA50/100/price vs EMA200 + наклон EMA200."""

from __future__ import annotations

from typing import Any

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.nw_entry_filters import (
    em6_entry_flat_blocked,
    stochastic_d_smoothed,
)
from signal_engine.live.em6_bybit.stoch_htf_cross import stoch_kd_cross_on_closed_bars
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars


def m15_stoch_watch_side(stoch_d: float | None) -> Side | None:
    if stoch_d is None:
        return None
    lo = config.em6_bybit_stoch_long_max()
    hi = config.em6_bybit_stoch_short_min()
    d = float(stoch_d)
    if d <= lo + 1e-9:
        return "long"
    if d + 1e-9 >= hi:
        return "short"
    return None


def nb1_m15_pretender_ok(side: Side, closes: list[float]) -> tuple[bool, dict[str, Any]]:
    need = 201
    if len(closes) < need:
        return False, {"nb1_reason": "m15_ema_warmup", "nb1_ok": False}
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
        "signal_tf": "15",
        "watch_mode": "nb1_m15_pretender",
        "ema50_m15": round(float(e50), 8),
        "ema100_m15": round(float(e100), 8),
        "ema200_m15": round(float(e200), 8),
        "ema200_m15_prev": round(float(e200_prev), 8),
        "close_m15": round(close, 8),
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
            meta["nb1_reason"] = "m15_long_ema_stack"
    else:
        ok = (
            f200 < f200p - 1e-12
            and close < f200 - 1e-12
            and f50 < f200 - 1e-12
            and f100 < f200 - 1e-12
        )
        if not ok:
            meta["nb1_reason"] = "m15_short_ema_stack"
    meta["nb1_ok"] = ok
    return ok, meta


def m5_stoch_kd_cross_entry_ok(
    side: Side,
    highs: list[float],
    lows: list[float],
    closes: list[float],
    *,
    bar_ts: int,
) -> tuple[bool, dict[str, Any]]:
    """K пересекает D на последнем закрытом M5 в сторону сделки."""
    kd = stoch_kd_cross_on_closed_bars(highs, lows, closes, bar_ts=bar_ts)
    cross = kd.get("kd_cross")
    if side == "long":
        ok = cross == "up"
    else:
        ok = cross == "down"
    return ok, {
        **kd,
        "stoch_kd_entry_ok": ok,
        "stoch_k_m5": kd.get("stoch_k"),
        "stoch_d_m5": kd.get("stoch_d"),
    }


def verify_nb1_m15_pretender_http(
    http: Any,
    symbol: str,
    side: Side,
    now_ms: int,
) -> tuple[bool, dict[str, Any]]:
    """Повтор претендента на входе: флэт M15 + зона %D + EMA M15."""
    from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc

    stoch_iv = config.em6_bybit_entry_interval()
    need = max(config.em6_bybit_nw_kline_limit(), 260)
    pack15 = fetch_klines_ohlc(http, symbol, interval=stoch_iv, limit=need)
    if pack15 is None:
        return False, {"nb1_reason": "no_klines", "nb1_ok": False}

    closes, stamps, highs, lows = pack15
    bars = [
        Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, stoch_iv, now_ms)
    if len(closed) < config.em6_bybit_stoch_k_len():
        return False, {"nb1_reason": "warmup", "nb1_ok": False}
    mh = [b.high for b in closed]
    ml = [b.low for b in closed]
    mc = [b.close for b in closed]
    i15 = len(mc) - 1
    flat_block, flat_meta = em6_entry_flat_blocked(mh, ml, i15, interval=stoch_iv)
    meta: dict[str, Any] = {
        "nb1_ok": False,
        "watch_mode": "nb1_m15_pretender",
        "flat_block": flat_block,
        **flat_meta,
    }
    if flat_block:
        meta["nb1_reason"] = "flat_m15"
        return False, meta

    d15 = stochastic_d_smoothed(mh, ml, mc, i15)
    zone_side = m15_stoch_watch_side(d15)
    if zone_side is None or zone_side != side:
        meta["nb1_reason"] = "m15_stoch_zone"
        meta["stoch_d"] = round(float(d15), 2) if d15 is not None else None
        return False, meta

    pret_ok, pret_meta = nb1_m15_pretender_ok(side, mc)
    meta.update(pret_meta)
    if not pret_ok:
        return False, meta

    meta["stoch_d"] = round(float(d15), 2) if d15 is not None else None
    meta["stoch_ok"] = True
    meta["nb1_ok"] = True
    meta["signal_tf"] = stoch_iv
    return True, meta