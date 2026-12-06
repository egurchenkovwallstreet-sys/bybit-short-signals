"""Претендент NB1: флэт M15, %D, NW 1h, EMA20/60 и стох K/D на M15+1h."""

from __future__ import annotations

from typing import Any

import numpy as np

from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.nw_entry_filters import (
    em6_entry_flat_blocked,
    stoch_meta_last_closed,
    stoch_watch_side,
    stochastic_d_smoothed,
)
from signal_engine.live.em6_bybit.rest_nw_universe import htf_confirms_last_arrow
from signal_engine.live.em6_bybit.stoch_htf_cross import stoch_kd_cross_on_closed_bars


def ema20_60_side_ok(side: Side, closes: list[float]) -> tuple[bool, dict[str, Any]]:
    """EMA20/60 на последних закрытых барах: цена vs 20, 20 vs 60, наклон 20."""
    if len(closes) < 62:
        return False, {"ema_ok": False, "ema_reason": "warmup"}
    e20s = ema(closes, 20)
    e60s = ema(closes, 60)
    i = len(closes) - 1
    e20 = e20s[i]
    e60 = e60s[i]
    e20_prev = e20s[i - 1]
    if e20 is None or e60 is None or e20_prev is None:
        return False, {"ema_ok": False, "ema_reason": "warmup"}
    close = float(closes[i])
    meta: dict[str, Any] = {
        "ema_ok": False,
        "ema20": round(float(e20), 8),
        "ema60": round(float(e60), 8),
        "ema20_prev": round(float(e20_prev), 8),
        "close": round(close, 8),
    }
    if side == "short":
        ok = (
            close < float(e20) - 1e-12
            and float(e20) < float(e60) - 1e-12
            and float(e20) < float(e20_prev) - 1e-12
        )
    else:
        ok = (
            close > float(e20) + 1e-12
            and float(e20) > float(e60) + 1e-12
            and float(e20) > float(e20_prev) + 1e-12
        )
    meta["ema_ok"] = ok
    if not ok:
        fails: list[str] = []
        if side == "short":
            if not (close < float(e20) - 1e-12):
                fails.append("close_above_ema20")
            if not (float(e20) < float(e60) - 1e-12):
                fails.append("ema20_not_below_ema60")
            if not (float(e20) < float(e20_prev) - 1e-12):
                fails.append("ema20_not_falling")
        else:
            if not (close > float(e20) + 1e-12):
                fails.append("close_below_ema20")
            if not (float(e20) > float(e60) + 1e-12):
                fails.append("ema20_not_above_ema60")
            if not (float(e20) > float(e20_prev) + 1e-12):
                fails.append("ema20_not_rising")
        meta["ema_fail"] = fails
    return ok, meta


def stoch_kd_side_ok(
    side: Side,
    highs: list[float],
    lows: list[float],
    closes: list[float],
    *,
    bar_ts: int = 0,
) -> tuple[bool, dict[str, Any]]:
    """K/D на закрытом баре: импульс и пересечение в сторону сделки."""
    kd = stoch_kd_cross_on_closed_bars(highs, lows, closes, bar_ts=bar_ts)
    if kd.get("error"):
        return False, {"stoch_kd_ok": False, **kd}
    k_now = kd.get("stoch_k")
    k_prev = kd.get("stoch_k_prev")
    d_now = kd.get("stoch_d")
    cross = kd.get("kd_cross")
    pos = kd.get("k_vs_d")
    if (
        k_now is None
        or k_prev is None
        or d_now is None
        or cross is None
        or pos is None
    ):
        return False, {"stoch_kd_ok": False, "stoch_kd_reason": "nan", **kd}
    k_f = float(k_now)
    kp_f = float(k_prev)
    if side == "short":
        impulse = pos == "below" and k_f <= kp_f + 1e-9
        cross_ok = cross == "down" or (cross == "none" and k_f < float(d_now))
        ok = impulse and cross_ok
    else:
        impulse = pos == "above" and k_f + 1e-9 >= kp_f
        cross_ok = cross == "up" or (cross == "none" and k_f > float(d_now))
        ok = impulse and cross_ok
    return ok, {"stoch_kd_ok": ok, **kd}


def nb1_pretender_checks(
    *,
    side: Side,
    m15_highs: list[float],
    m15_lows: list[float],
    m15_closes: list[float],
    h1_closes: list[float],
    h1_timestamps: list[int],
    h1_highs: list[float],
    h1_lows: list[float],
    m15_bar_ts: int,
    h1_bar_ts: int,
    m15_interval: str,
    require_stoch_kd: bool = True,
) -> tuple[bool, dict[str, Any]]:
    """Все условия претендента NB1 на уже загруженных M15 и 1h."""
    i = len(m15_closes) - 1
    flat_block, flat_meta = em6_entry_flat_blocked(
        m15_highs, m15_lows, i, interval=m15_interval
    )
    if flat_block:
        return False, {**flat_meta, "nb1_reason": "flat_m15"}

    d = stochastic_d_smoothed(m15_highs, m15_lows, m15_closes, i)
    expected = stoch_watch_side(d)
    if expected is None or expected != side:
        return False, {"nb1_reason": "stoch_d_zone", "stoch_d": d}

    stoch = stoch_meta_last_closed(
        side, m15_highs, m15_lows, m15_closes, bar_index=i
    )
    if not stoch.get("stoch_ok"):
        return False, {**stoch, "nb1_reason": "stoch_d_entry"}

    ok_htf, hmeta = htf_confirms_last_arrow(h1_closes, h1_timestamps, side)
    if not ok_htf:
        return False, {**hmeta, "nb1_reason": "htf_nw"}

    ok_m15_ema, ema_m15 = ema20_60_side_ok(side, m15_closes)
    if not ok_m15_ema:
        return False, {**ema_m15, "nb1_reason": "ema_m15", **hmeta}

    ok_h1_ema, ema_h1 = ema20_60_side_ok(side, h1_closes)
    if not ok_h1_ema:
        return False, {**ema_h1, "nb1_reason": "ema_1h", **hmeta}

    kd_m15: dict[str, Any] = {}
    kd_h1: dict[str, Any] = {}
    if require_stoch_kd:
        ok_kd_m15, kd_m15 = stoch_kd_side_ok(
            side, m15_highs, m15_lows, m15_closes, bar_ts=m15_bar_ts
        )
        if not ok_kd_m15:
            return False, {**kd_m15, "nb1_reason": "stoch_kd_m15", **hmeta}

        ok_kd_h1, kd_h1 = stoch_kd_side_ok(
            side, h1_highs, h1_lows, h1_closes, bar_ts=h1_bar_ts
        )
        if not ok_kd_h1:
            return False, {**kd_h1, "nb1_reason": "stoch_kd_1h", **hmeta}

    meta: dict[str, Any] = {
        "nb1_pretender_ok": True,
        **stoch,
        **flat_meta,
        **hmeta,
        "ema_m15": ema_m15,
        "ema_1h": ema_h1,
        "stoch_kd_watch_skipped": not require_stoch_kd,
    }
    if require_stoch_kd:
        meta["stoch_kd_m15"] = kd_m15
        meta["stoch_kd_1h"] = kd_h1
    return True, meta


def verify_nb1_pretender_http(
    http: Any,
    symbol: str,
    side: Side,
    now_ms: int,
    *,
    require_stoch_kd: bool = True,
) -> tuple[bool, dict[str, Any]]:
    """Повтор условий на момент входа (REST M15 + 1h); K/D по умолчанию обязателен."""
    import config
    from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
    from signal_engine.state import Bar
    from signal_engine.swing_highs import closed_bars

    stoch_iv = config.em6_bybit_entry_interval()
    htf_iv = config.em6_bybit_htf_interval()
    need = config.em6_bybit_nw_kline_limit()

    pack15 = fetch_klines_ohlc(http, symbol, interval=stoch_iv, limit=need)
    pack_h1 = fetch_klines_ohlc(http, symbol, interval=htf_iv, limit=need)
    if pack15 is None or pack_h1 is None:
        return False, {"nb1_reason": "no_klines"}

    def _closed_lists(pack: tuple, iv: str):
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
            int(closed[-1].timestamp),
        )

    m15 = _closed_lists(pack15, stoch_iv)
    h1 = _closed_lists(pack_h1, htf_iv)
    if m15 is None or h1 is None:
        return False, {"nb1_reason": "insufficient_bars"}
    mh, ml, mc, m15_stamps, m15_ts = m15
    h1h, h1l, h1c, h1_stamps, h1_ts = h1
    if len(mc) < config.em6_bybit_stoch_k_len():
        return False, {"nb1_reason": "m15_warmup"}

    return nb1_pretender_checks(
        side=side,
        m15_highs=mh,
        m15_lows=ml,
        m15_closes=mc,
        h1_closes=h1c,
        h1_timestamps=h1_stamps,
        h1_highs=h1h,
        h1_lows=h1l,
        m15_bar_ts=m15_ts,
        h1_bar_ts=h1_ts,
        m15_interval=stoch_iv,
        require_stoch_kd=require_stoch_kd,
    )