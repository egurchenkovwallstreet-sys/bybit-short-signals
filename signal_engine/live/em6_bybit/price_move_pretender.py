"""Претендент NB1: сторона по изменению цены за lookback часов (|Δclose| ≥ min %)."""

from __future__ import annotations

from typing import Any

import config
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.nw_entry_filters import em6_entry_flat_blocked
from signal_engine.live.em6_bybit.nw_smoother_chop import nb1_nw_chop_blocked
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars


def _lookback_bars(interval: str) -> int:
    hours = config.em6_bybit_nb1_price_move_lookback_hours()
    mins = {
        "1": 1,
        "3": 3,
        "5": 5,
        "15": 15,
        "30": 30,
        "60": 60,
        "240": 240,
    }.get(str(interval), 15)
    return max(1, int(hours * 60.0 / mins))


def price_move_side(
    closes: list[float],
    bar_index: int,
    *,
    interval: str | None = None,
) -> tuple[Side | None, dict[str, Any]]:
    """Long: close вырос ≥ min% за lookback; short: упал ≥ min%."""
    iv = interval or config.em6_bybit_entry_interval()
    lookback = _lookback_bars(iv)
    min_pct = config.em6_bybit_nb1_price_move_min_pct()
    hours = config.em6_bybit_nb1_price_move_lookback_hours()
    meta: dict[str, Any] = {
        "price_move_lookback_hours": hours,
        "price_move_lookback_bars": lookback,
        "price_move_min_pct": min_pct,
        "price_move_interval": iv,
    }
    j = bar_index - lookback
    if j < 0 or bar_index >= len(closes):
        meta["nb1_reason"] = "price_move_warmup"
        return None, meta
    f_now = float(closes[bar_index])
    f_old = float(closes[j])
    if f_old <= 0:
        meta["nb1_reason"] = "price_move_warmup"
        return None, meta
    pct = (f_now - f_old) / f_old * 100.0
    meta.update(
        {
            "price_move_pct": round(pct, 4),
            "price_move_close_now": round(f_now, 8),
            "price_move_close_ref": round(f_old, 8),
        }
    )
    if pct >= min_pct - 1e-12:
        meta["price_move_trend"] = "up"
        return "long", meta
    if pct <= -min_pct + 1e-12:
        meta["price_move_trend"] = "down"
        return "short", meta
    meta["nb1_reason"] = "price_move_flat"
    return None, meta


def verify_nb1_price_move_pretender_http(
    http: Any,
    symbol: str,
    side: Side,
    now_ms: int,
    *,
    match_watch_side: bool = True,
) -> tuple[bool, dict[str, Any]]:
    """Повтор на входе: флэт M15 + движение цены за lookback.

    match_watch_side=False: бокс watch (side) не сверяем с M30 NW — вход по пробою отдельно.
    """
    stoch_iv = config.em6_bybit_entry_interval()
    need = max(
        config.em6_bybit_nw_kline_limit(),
        _lookback_bars(stoch_iv) + config.em6_bybit_stoch_k_len() + 5,
    )
    meta: dict[str, Any] = {
        "nb1_ok": False,
        "watch_mode": "nb1_price_move_6h",
        "nb1_reason": None,
    }
    pack15 = fetch_klines_ohlc(http, symbol, interval=stoch_iv, limit=need)
    if pack15 is None:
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
    c15_list = [b.close for b in closed15]
    i15 = len(c15_list) - 1
    flat_block, flat_meta = em6_entry_flat_blocked(
        h15_list, l15_list, i15, interval=stoch_iv
    )
    meta.update(flat_meta)
    if flat_block:
        meta["nb1_reason"] = "flat_m15"
        return False, meta

    move_side, move_meta = price_move_side(c15_list, i15, interval=stoch_iv)
    meta.update(move_meta)
    if move_side is None:
        return False, meta

    from signal_engine.live.em6_bybit.m30_nw_break_entry import (
        M30_INTERVAL,
        m30_nw_position_side_from_pack,
    )

    need30 = config.em6_bybit_nw_kline_limit()
    pack30 = fetch_klines_ohlc(http, symbol, interval=M30_INTERVAL, limit=need30)
    if pack30 is None:
        meta["nb1_reason"] = "no_m30_klines"
        return False, meta
    nw_side, nw_meta = m30_nw_position_side_from_pack(pack30, now_ms)
    meta.update(nw_meta)
    if nw_side is None:
        return False, meta
    meta["watch_box_side"] = side
    meta["m30_nw_box_side"] = nw_side
    if match_watch_side and nw_side != side:
        meta["nb1_reason"] = "m30_nw_side_mismatch"
        meta["expected_side"] = nw_side
        return False, meta
    chop_block, chop_meta = nb1_nw_chop_blocked(
        c15_list, i15, interval=stoch_iv, side=side
    )
    meta.update(chop_meta)
    if chop_block:
        meta["nb1_reason"] = "nw_chop"
        return False, meta
    from signal_engine.live.em6_bybit.m30_ema20_entry_veto import (
        ema20_veto_from_m30_pack,
    )

    veto_block, veto_meta = ema20_veto_from_m30_pack(side, pack30, now_ms)
    meta.update(veto_meta)
    if veto_block:
        return False, meta
    meta["nb1_ok"] = True
    meta["nb1_reason"] = "ok"
    meta["expected_side"] = side
    return True, meta