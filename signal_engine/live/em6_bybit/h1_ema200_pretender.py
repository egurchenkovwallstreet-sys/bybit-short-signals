"""Претендент NB1: сторона по наклону EMA200 на 1h (lookback N, |Δ| ≥ min %)."""

from __future__ import annotations

from typing import Any

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.h1_ema200_arrow_gate import H1_INTERVAL, H1_EMA_LEN
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.nw_entry_filters import em6_entry_flat_blocked
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars


def h1_ema200_slope_side(closes: list[float]) -> tuple[Side | None, dict[str, Any]]:
    """Long: EMA200 1h выросла ≥ min% за lookback; short: упала ≥ min%."""
    lookback = config.em6_bybit_h1_ema200_slope_lookback_bars()
    min_pct = config.em6_bybit_h1_ema200_slope_min_pct()
    meta: dict[str, Any] = {
        "h1_ema200_slope_lookback_bars": lookback,
        "h1_ema200_slope_min_pct": min_pct,
    }
    need = H1_EMA_LEN + lookback
    if len(closes) < need:
        meta["nb1_reason"] = "h1_ema200_slope_warmup"
        return None, meta
    e200 = ema(closes, H1_EMA_LEN)
    i = len(closes) - 1
    j = i - lookback
    now_v, old_v = e200[i], e200[j]
    if now_v is None or old_v is None:
        meta["nb1_reason"] = "h1_ema200_slope_warmup"
        return None, meta
    f_now, f_old = float(now_v), float(old_v)
    if f_old <= 0:
        meta["nb1_reason"] = "h1_ema200_slope_warmup"
        return None, meta
    pct = (f_now - f_old) / f_old * 100.0
    meta.update(
        {
            "ema200_h1": round(f_now, 8),
            "ema200_h1_prev": round(f_old, 8),
            "h1_ema200_slope_pct": round(pct, 4),
            "close_h1": round(float(closes[i]), 8),
        }
    )
    if pct >= min_pct - 1e-12:
        meta["h1_ema200_slope_trend"] = "up"
        return "long", meta
    if pct <= -min_pct + 1e-12:
        meta["h1_ema200_slope_trend"] = "down"
        return "short", meta
    meta["nb1_reason"] = "h1_ema200_slope_flat"
    return None, meta


def verify_nb1_h1_ema200_pretender_http(
    http: Any,
    symbol: str,
    side: Side,
    now_ms: int,
) -> tuple[bool, dict[str, Any]]:
    """Повтор на входе (пока entry off): флэт M15 + наклон EMA200 1h."""
    stoch_iv = config.em6_bybit_entry_interval()
    need = max(config.em6_bybit_nw_kline_limit(), H1_EMA_LEN + 20)
    meta: dict[str, Any] = {
        "nb1_ok": False,
        "watch_mode": "nb1_h1_ema200_slope",
        "nb1_reason": None,
    }
    pack15 = fetch_klines_ohlc(http, symbol, interval=stoch_iv, limit=need)
    pack1h = fetch_klines_ohlc(http, symbol, interval=H1_INTERVAL, limit=need)
    if pack15 is None or pack1h is None:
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

    c1h, s1h, _, _ = pack1h
    bars1h = [Bar(s1h[i], c1h[i], c1h[i], c1h[i], c1h[i], 0.0) for i in range(len(c1h))]
    closed1h = closed_bars(bars1h, H1_INTERVAL, now_ms)
    if len(closed1h) < H1_EMA_LEN + config.em6_bybit_h1_ema200_slope_lookback_bars():
        meta["nb1_reason"] = "h1_warmup"
        return False, meta
    c1h_list = [b.close for b in closed1h]
    expected, slope_meta = h1_ema200_slope_side(c1h_list)
    meta.update(slope_meta)
    if expected is None:
        return False, meta
    if expected != side:
        meta["nb1_reason"] = "h1_ema200_side_mismatch"
        return False, meta
    meta["nb1_ok"] = True
    meta["nb1_reason"] = "ok"
    meta["expected_side"] = side
    return True, meta