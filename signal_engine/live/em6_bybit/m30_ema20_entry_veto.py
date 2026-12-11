"""NB1: жёсткий veto M30 close vs EMA20 (short < EMA20, long > EMA20)."""

from __future__ import annotations

from typing import Any

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

M30_INTERVAL = "30"
VETO_REASON = "m30_ema20_veto"


def ema20_veto_blocked(
    side: Side,
    closes: list[float],
    *,
    bar_index: int | None = None,
) -> tuple[bool, dict[str, Any]]:
    """(blocked, meta). blocked=True → вход запрещён. warmup → не блокируем."""
    meta: dict[str, Any] = {
        "m30_ema20_veto_interval": M30_INTERVAL,
        "m30_ema20_veto_strict": True,
    }
    if not config.em6_bybit_nb1_m30_ema20_veto_enabled():
        meta["m30_ema20_veto_enabled"] = False
        meta["m30_ema20_veto_pass"] = True
        return False, meta
    meta["m30_ema20_veto_enabled"] = True
    if not closes:
        meta["m30_ema20_veto_pass"] = True
        meta["m30_ema20_veto_skip"] = "no_closes"
        return False, meta
    i = int(bar_index if bar_index is not None else len(closes) - 1)
    if i < 19 or len(closes) < 20:
        meta["m30_ema20_veto_pass"] = True
        meta["m30_ema20_veto_skip"] = "ema20_warmup"
        return False, meta
    e20_series = ema(closes, 20)
    e20v = e20_series[i] if i < len(e20_series) else None
    if e20v is None:
        meta["m30_ema20_veto_pass"] = True
        meta["m30_ema20_veto_skip"] = "ema20_nan"
        return False, meta
    c = float(closes[i])
    e20 = float(e20v)
    meta.update(
        {
            "m30_close": round(c, 8),
            "m30_ema20": round(e20, 8),
            "m30_dist_ema20_pct": round((c - e20) / abs(e20) * 100.0, 4),
        }
    )
    side_l = str(side).lower()
    if side_l == "short":
        blocked = c >= e20
        meta["m30_ema20_required"] = "close_strict_below_ema20"
    elif side_l == "long":
        blocked = c <= e20
        meta["m30_ema20_required"] = "close_strict_above_ema20"
    else:
        meta["m30_ema20_veto_pass"] = True
        return False, meta
    meta["m30_ema20_veto_blocked"] = blocked
    meta["m30_ema20_veto_pass"] = not blocked
    if blocked:
        meta["nb1_reason"] = VETO_REASON
    return blocked, meta


def ema20_veto_from_m30_pack(
    side: Side,
    pack30: tuple[list[float], list[int], list[float], list[float]],
    now_ms: int,
) -> tuple[bool, dict[str, Any]]:
    """blocked + meta по закрытым M30 барам."""
    a_closes, a_stamps, a_highs, a_lows = pack30
    bars = [
        Bar(a_stamps[i], a_closes[i], a_highs[i], a_lows[i], a_closes[i], 0.0)
        for i in range(len(a_closes))
    ]
    closed = closed_bars(bars, M30_INTERVAL, now_ms)
    if len(closed) < 20:
        return False, {
            "m30_ema20_veto_pass": True,
            "m30_ema20_veto_skip": "m30_warmup",
        }
    c_list = [b.close for b in closed]
    return ema20_veto_blocked(side, c_list, bar_index=len(c_list) - 1)


def verify_m30_ema20_veto_http(
    http: Any,
    symbol: str,
    side: Side,
    now_ms: int,
) -> tuple[bool, dict[str, Any]]:
    """(pass, meta). pass=False если veto."""
    need = config.em6_bybit_nw_kline_limit()
    pack30 = fetch_klines_ohlc(http, symbol, interval=M30_INTERVAL, limit=need)
    if pack30 is None:
        return True, {"m30_ema20_veto_skip": "no_m30_klines", "m30_ema20_veto_pass": True}
    blocked, meta = ema20_veto_from_m30_pack(side, pack30, now_ms)
    return not blocked, meta


def merge_veto_into_meta(meta: dict[str, Any], veto_meta: dict[str, Any]) -> bool:
    """Обновляет meta; возвращает False если veto сработал."""
    meta.update(veto_meta)
    if veto_meta.get("m30_ema20_veto_blocked"):
        meta["nb1_ok"] = False
        meta["nb1_reason"] = VETO_REASON
        return False
    return True