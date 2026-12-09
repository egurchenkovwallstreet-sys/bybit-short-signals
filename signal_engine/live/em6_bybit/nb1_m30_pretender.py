"""Претендент NB1: флэт M15 + стох M30 (25/75) + EMA100 M30 по стороне."""

from __future__ import annotations

from typing import Any

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.nw_entry_filters import (
    em6_entry_flat_blocked,
    stochastic_d_smoothed,
)
from signal_engine.live.em6_bybit.h1_ema200_arrow_gate import h1_ema200_permits_from_http
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars


def m30_stoch_watch_side(stoch_d: float | None) -> Side | None:
    if stoch_d is None:
        return None
    lo = config.em6_bybit_nb1_stoch_long_max()
    hi = config.em6_bybit_nb1_stoch_short_min()
    d = float(stoch_d)
    if d <= lo + 1e-9:
        return "long"
    if d + 1e-9 >= hi:
        return "short"
    return None


def m30_ema100_entry_ok(
    side: Side,
    closes: list[float],
) -> tuple[bool, dict[str, Any]]:
    """Long: close > EMA100 и EMA100 растёт; short: close < EMA100 и EMA100 падает."""
    meta: dict[str, Any] = {}
    if len(closes) < 102:
        meta["nb1_reason"] = "m30_ema100_warmup"
        return False, meta
    e100 = ema(closes, 100)
    i = len(closes) - 1
    cur, prev = e100[i], e100[i - 1]
    if cur is None or prev is None:
        meta["nb1_reason"] = "m30_ema100_warmup"
        return False, meta
    close = float(closes[i])
    fc, fp = float(cur), float(prev)
    meta.update(
        {
            "ema100_m30": round(fc, 8),
            "ema100_m30_prev": round(fp, 8),
            "close_m30": round(close, 8),
        }
    )
    if side == "long":
        if close <= fc + 1e-12:
            meta["nb1_reason"] = "m30_long_below_ema100"
            return False, meta
        if fc <= fp + 1e-12:
            meta["nb1_reason"] = "m30_ema100_not_rising"
            return False, meta
    else:
        if close >= fc - 1e-12:
            meta["nb1_reason"] = "m30_short_above_ema100"
            return False, meta
        if fc >= fp - 1e-12:
            meta["nb1_reason"] = "m30_ema100_not_falling"
            return False, meta
    return True, meta


def verify_nb1_entry_pretender_http(
    http: Any,
    symbol: str,
    side: Side,
    now_ms: int,
) -> tuple[bool, dict[str, Any]]:
    """Повтор на входе: флэт M15 + M30 стох 25/75 + EMA100 M30 по стороне."""
    stoch_iv = config.em6_bybit_entry_interval()
    watch_iv = config.em6_bybit_nb1_watch_stoch_interval()
    need = max(config.em6_bybit_nw_kline_limit(), 260)
    pack15 = fetch_klines_ohlc(http, symbol, interval=stoch_iv, limit=need)
    pack30 = fetch_klines_ohlc(http, symbol, interval=watch_iv, limit=need)
    meta: dict[str, Any] = {
        "nb1_ok": False,
        "watch_mode": "nb1_m30_pretender",
        "nb1_reason": None,
    }
    if pack15 is None or pack30 is None:
        meta["nb1_reason"] = "no_klines"
        return False, meta
    c15, s15, h15, l15 = pack15
    bars15 = [
        Bar(s15[i], c15[i], h15[i], l15[i], c15[i], 0.0) for i in range(len(c15))
    ]
    closed15 = closed_bars(bars15, stoch_iv, now_ms)
    if len(closed15) < config.em6_bybit_stoch_k_len():
        meta["nb1_reason"] = "m15_warmup"
        return False, meta
    h15_list = [b.high for b in closed15]
    l15_list = [b.low for b in closed15]
    i15 = len(closed15) - 1
    flat_block, flat_meta = em6_entry_flat_blocked(
        h15_list, l15_list, i15, interval=stoch_iv
    )
    meta.update(flat_meta)
    if flat_block:
        meta["nb1_reason"] = "flat_m15"
        return False, meta

    c30, s30, h30, l30 = pack30
    bars30 = [
        Bar(s30[i], c30[i], h30[i], l30[i], c30[i], 0.0) for i in range(len(c30))
    ]
    closed30 = closed_bars(bars30, watch_iv, now_ms)
    if len(closed30) < config.em6_bybit_stoch_k_len():
        meta["nb1_reason"] = "m30_warmup"
        return False, meta
    h30_list = [b.high for b in closed30]
    l30_list = [b.low for b in closed30]
    c30_list = [b.close for b in closed30]
    i30 = len(c30_list) - 1
    d30 = stochastic_d_smoothed(h30_list, l30_list, c30_list, i30)
    meta["stoch_d_m30"] = round(float(d30), 2) if d30 is not None else None
    meta["stoch_long_max"] = config.em6_bybit_nb1_stoch_long_max()
    meta["stoch_short_min"] = config.em6_bybit_nb1_stoch_short_min()
    zone_side = m30_stoch_watch_side(d30)
    if zone_side is None:
        meta["nb1_reason"] = "m30_stoch_zone"
        return False, meta
    if zone_side != side:
        meta["nb1_reason"] = "m30_side_mismatch"
        return False, meta
    ema_ok, ema_meta = m30_ema100_entry_ok(side, c30_list)
    meta.update(ema_meta)
    if not ema_ok:
        return False, meta
    h1_ok, h1_meta = h1_ema200_permits_from_http(http, symbol, side, now_ms, limit=need)
    meta.update(h1_meta)
    if not h1_ok:
        return False, meta
    meta["nb1_ok"] = True
    meta["nb1_reason"] = "ok"
    meta["expected_side"] = side
    return True, meta