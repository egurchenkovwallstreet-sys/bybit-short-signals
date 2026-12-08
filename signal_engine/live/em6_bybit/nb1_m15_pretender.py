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


def m15_ema200_pierced_recently(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    *,
    bar_index: int | None = None,
) -> tuple[bool, dict[str, Any]]:
    """
    True — на M15 за lookback (дефолт 1h) было пересечение close относительно EMA200
    или свеча прошила EMA200 (low < EMA200 < high) с close по другую сторону от пред. бара.
    """
    if not closes:
        return False, {"ema200_pierced": False}
    i = len(closes) - 1 if bar_index is None else int(bar_index)
    lookback = config.em6_bybit_ema200_pierce_lookback_bars()
    meta: dict[str, Any] = {
        "ema200_pierced": False,
        "ema200_pierce_lookback_bars": lookback,
        "ema200_pierce_lookback_hours": config.em6_bybit_ema200_pierce_lookback_hours(),
    }
    if i < 1 or len(highs) <= i or len(lows) <= i:
        return False, {**meta, "ema200_pierce_reason": "warmup"}
    e200s = ema(closes, 200)
    start = max(1, i - lookback + 1)
    for j in range(start, i + 1):
        e_prev = e200s[j - 1]
        e = e200s[j]
        if e_prev is None or e is None:
            continue
        fp, f = float(e_prev), float(e)
        c_prev = float(closes[j - 1])
        c = float(closes[j])
        h = float(highs[j])
        l = float(lows[j])
        close_cross = (c_prev - fp) * (c - f) < -1e-18
        wick_pierce = (
            l < f < h
            and ((c_prev > fp and c < f) or (c_prev < fp and c > f))
        )
        if close_cross or wick_pierce:
            meta["ema200_pierced"] = True
            meta["ema200_pierce_bar_index"] = j
            meta["ema200_pierce_close_cross"] = close_cross
            meta["ema200_pierce_wick"] = wick_pierce
            meta["ema200_at_pierce"] = round(f, 8)
            return True, meta
    return False, meta


def m15_ema200_proximity_blocked(
    side: Side,
    close: float,
    ema200: float,
) -> tuple[bool, dict[str, Any]]:
    """Long: close сверху EMA200, но в пределах block_pct. Short: снизу — симметрично."""
    pct_lim = config.em6_bybit_ema200_proximity_block_pct()
    meta: dict[str, Any] = {
        "ema200_proximity_block_pct": pct_lim,
        "ema200_proximity_blocked": False,
    }
    if pct_lim <= 0 or ema200 <= 0:
        return False, meta
    f200 = float(ema200)
    c = float(close)
    if side == "long":
        if c <= f200 + 1e-12:
            return False, meta
        dist_pct = (c - f200) / f200 * 100.0
        meta["ema200_distance_pct"] = round(dist_pct, 4)
        if dist_pct <= pct_lim + 1e-9:
            meta["ema200_proximity_blocked"] = True
            meta["ema200_proximity_side"] = "above"
            return True, meta
    else:
        if c >= f200 - 1e-12:
            return False, meta
        dist_pct = (f200 - c) / f200 * 100.0
        meta["ema200_distance_pct"] = round(dist_pct, 4)
        if dist_pct <= pct_lim + 1e-9:
            meta["ema200_proximity_blocked"] = True
            meta["ema200_proximity_side"] = "below"
            return True, meta
    return False, meta


def nb1_m15_pretender_ok(
    side: Side,
    closes: list[float],
    highs: list[float] | None = None,
    lows: list[float] | None = None,
) -> tuple[bool, dict[str, Any]]:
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
    h_list = highs if highs is not None else closes
    l_list = lows if lows is not None else closes
    pierced, pierce_meta = m15_ema200_pierced_recently(h_list, l_list, closes, bar_index=i)
    if pierced:
        return False, {
            "nb1_reason": "m15_ema200_pierced_1h",
            "nb1_ok": False,
            **pierce_meta,
        }
    close = float(closes[i])
    f50, f100, f200, f200p = float(e50), float(e100), float(e200), float(e200_prev)
    meta: dict[str, Any] = {
        "nb1_ok": False,
        "signal_tf": "15",
        "watch_mode": "nb1_m15_pretender",
        "ema50_m15": round(f50, 8),
        "ema100_m15": round(f100, 8),
        "ema200_m15": round(f200, 8),
        "ema200_m15_prev": round(f200p, 8),
        "close_m15": round(close, 8),
    }
    near, prox_meta = m15_ema200_proximity_blocked(side, close, f200)
    meta.update(prox_meta)
    if near:
        reason = (
            "m15_ema200_proximity_long"
            if side == "long"
            else "m15_ema200_proximity_short"
        )
        return False, {**meta, "nb1_reason": reason, "nb1_ok": False}
    if side == "long" and close < f100 - 1e-12:
        return False, {
            **meta,
            "nb1_reason": "m15_long_below_ema100",
            "nb1_ok": False,
        }
    if side == "short" and close > f100 + 1e-12:
        return False, {
            **meta,
            "nb1_reason": "m15_short_above_ema100",
            "nb1_ok": False,
        }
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

    pret_ok, pret_meta = nb1_m15_pretender_ok(side, mc, mh, ml)
    meta.update(pret_meta)
    if not pret_ok:
        return False, meta

    meta["stoch_d"] = round(float(d15), 2) if d15 is not None else None
    meta["stoch_ok"] = True
    meta["nb1_ok"] = True
    meta["signal_tf"] = stoch_iv
    return True, meta