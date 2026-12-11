"""M30 EMA200: режим (slope 3b + стек 50/100/200) и приоритет (1 кросс close за 12h)."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

M30 = "30"
EMA_LEN = 200
SLOPE_BARS = 3
_CROSS_EPS = 1e-10


def _lookback_bars() -> int:
    hours = config.em6_bybit_m30_ema200_priority_lookback_hours()
    return max(4, int(hours * 2))


def _cross_down(prev_diff: float, cur_diff: float) -> bool:
    return prev_diff >= -_CROSS_EPS and cur_diff < -_CROSS_EPS


def _cross_up(prev_diff: float, cur_diff: float) -> bool:
    return prev_diff <= _CROSS_EPS and cur_diff > _CROSS_EPS


def count_crosses(
    a: list[float],
    b: list[float | None],
    i0: int,
    i1: int,
) -> tuple[int, int, int | None, int | None]:
    """down, up, last_down_idx, last_up_idx in [i0..i1]."""
    down = up = 0
    last_down: int | None = None
    last_up: int | None = None
    for t in range(max(i0 + 1, 1), i1 + 1):
        bv0 = b[t - 1]
        bv1 = b[t]
        if bv0 is None or bv1 is None:
            continue
        d0 = float(a[t - 1]) - float(bv0)
        d1 = float(a[t]) - float(bv1)
        if _cross_down(d0, d1):
            down += 1
            last_down = t
        elif _cross_up(d0, d1):
            up += 1
            last_up = t
    return down, up, last_down, last_up


def ema200_slope_3b_pct(
    ema200: list[float | None], i: int
) -> float | None:
    j = i - SLOPE_BARS
    if j < 0 or i >= len(ema200):
        return None
    e0 = ema200[j]
    e1 = ema200[i]
    if e0 is None or e1 is None or abs(float(e0)) < _CROSS_EPS:
        return None
    return (float(e1) - float(e0)) / abs(float(e0)) * 100.0


def evaluate_m30_ema200_priority(
    closes: list[float],
    *,
    bar_index: int,
    lookback_bars: int | None = None,
) -> dict[str, Any]:
    """meta: regime, priority, side hints."""
    lb = lookback_bars if lookback_bars is not None else _lookback_bars()
    meta: dict[str, Any] = {
        "watch_mode": "m30_ema200_priority",
        "m30_ema200_priority_interval": M30,
        "m30_ema200_priority_lookback_hours": config.em6_bybit_m30_ema200_priority_lookback_hours(),
        "m30_ema200_slope_3b_bars": SLOPE_BARS,
    }
    i = bar_index
    need = EMA_LEN + lb + SLOPE_BARS + 2
    if i < need - 1 or len(closes) < need:
        meta["m30_ema200_priority_reason"] = "warmup"
        meta["m30_ema200_regime"] = "none"
        meta["m30_ema200_priority"] = False
        return meta

    e50 = ema(closes, 50)
    e100 = ema(closes, 100)
    e200 = ema(closes, EMA_LEN)
    c = float(closes[i])
    s3 = ema200_slope_3b_pct(e200, i)
    min_slope = config.em6_bybit_m30_ema200_regime_slope_3b_min_pct()
    meta["m30_ema200_slope_3b_pct"] = round(s3, 4) if s3 is not None else None

    e50v = e50[i]
    e100v = e100[i]
    e200v = e200[i]
    if e50v is None or e100v is None or e200v is None or s3 is None:
        meta["m30_ema200_priority_reason"] = "ema_warmup"
        meta["m30_ema200_regime"] = "none"
        meta["m30_ema200_priority"] = False
        return meta

    f50, f100, f200 = float(e50v), float(e100v), float(e200v)
    meta.update(
        {
            "m30_close": round(c, 8),
            "m30_ema50": round(f50, 8),
            "m30_ema100": round(f100, 8),
            "m30_ema200": round(f200, 8),
            "m30_dist_ema200_pct": round((c - f200) / abs(f200) * 100.0, 4),
        }
    )

    regime: Literal["short", "long", "none"] = "none"
    if (
        s3 <= -min_slope
        and f50 < f200
        and f100 < f200
        and c < f200
    ):
        regime = "short"
    elif (
        s3 >= min_slope
        and f50 > f200
        and f100 > f200
        and c > f200
    ):
        regime = "long"
    meta["m30_ema200_regime"] = regime

    i0 = i - lb + 1
    p_dn, p_up, p_last_dn, p_last_up = count_crosses(closes, e200, i0, i)
    s50_dn, s50_up, _, _ = count_crosses(e50, e200, i0, i)
    s100_dn, s100_up, _, _ = count_crosses(e100, e200, i0, i)

    meta["m30_ema200_price_cross_down"] = p_dn
    meta["m30_ema200_price_cross_up"] = p_up
    meta["m30_ema200_ema50_cross_down"] = s50_dn
    meta["m30_ema200_ema50_cross_up"] = s50_up
    meta["m30_ema200_ema100_cross_down"] = s100_dn
    meta["m30_ema200_ema100_cross_up"] = s100_up

    priority = False
    reason = "regime_mismatch"
    bars_ago: int | None = None

    if regime == "short":
        ok = (
            p_dn == 1
            and p_up == 0
            and s50_dn == 1
            and s50_up == 0
            and s100_dn == 1
            and s100_up == 0
            and p_last_dn is not None
        )
        if ok:
            priority = True
            reason = "ok"
            bars_ago = i - p_last_dn
        elif p_dn + p_up > 1:
            reason = "price_multi_cross"
        elif p_dn == 0:
            reason = "no_price_cross"
        elif s50_dn != 1 or s50_up != 0:
            reason = "ema50_cross"
        elif s100_dn != 1 or s100_up != 0:
            reason = "ema100_cross"
        else:
            reason = "price_cross_direction"
    elif regime == "long":
        ok = (
            p_up == 1
            and p_dn == 0
            and s50_up == 1
            and s50_dn == 0
            and s100_up == 1
            and s100_dn == 0
            and p_last_up is not None
        )
        if ok:
            priority = True
            reason = "ok"
            bars_ago = i - p_last_up
        elif p_dn + p_up > 1:
            reason = "price_multi_cross"
        elif p_up == 0:
            reason = "no_price_cross"
        elif s50_up != 1 or s50_dn != 0:
            reason = "ema50_cross"
        elif s100_up != 1 or s100_dn != 0:
            reason = "ema100_cross"
        else:
            reason = "price_cross_direction"
    else:
        if s3 is not None and abs(s3) < min_slope:
            reason = "slope_flat"
        elif c >= f200:
            reason = "stack_or_price"

    meta["m30_ema200_priority"] = priority
    meta["m30_ema200_priority_reason"] = reason if not priority else "ok"
    if bars_ago is not None:
        meta["m30_ema200_price_cross_bars_ago"] = int(bars_ago)
        meta["m30_ema200_price_cross_hours_ago"] = round(bars_ago * 0.5, 2)

    return meta


def priority_candidate_view(
    symbol: str,
    *,
    side: Side,
    close: float,
    meta: dict[str, Any],
    now_ms: int,
) -> dict[str, Any]:
    ej = dict(meta)
    ej["strategy_line"] = "nb1"
    ej["expected_side"] = side
    stretch = "PRI" if ej.get("m30_ema200_priority") else "EMA"
    return {
        "symbol": symbol,
        "side": side,
        "phase": "m30_ema200_priority",
        "signal_bar_ts": 0,
        "cross": "lower" if side == "long" else "upper",
        "close": close,
        "nw_out": 0.0,
        "stretch_column": stretch,
        "since_ms": now_ms,
        "pending": False,
        "entry_json": ej,
        "stoch_ok": True,
    }


def scan_m30_ema200_priority_symbol(
    http: Any,
    symbol: str,
    now_ms: int,
) -> dict[str, Any] | None:
    if not config.em6_bybit_m30_ema200_priority_enabled():
        return None
    need = config.em6_bybit_nw_kline_limit()
    pack = fetch_klines_ohlc(http, symbol, interval=M30, limit=need)
    if pack is None:
        return None
    closes, stamps, highs, lows = pack
    bars = [
        Bar(stamps[j], closes[j], highs[j], lows[j], closes[j], 0.0)
        for j in range(len(closes))
    ]
    closed = closed_bars(bars, M30, now_ms)
    if len(closed) < EMA_LEN + _lookback_bars() + 4:
        return None
    c_list = [b.close for b in closed]
    i_last = len(c_list) - 1
    meta = evaluate_m30_ema200_priority(c_list, bar_index=i_last)
    if not meta.get("m30_ema200_priority"):
        return None
    regime = str(meta.get("m30_ema200_regime") or "")
    if regime not in ("long", "short"):
        return None
    side: Side = "long" if regime == "long" else "short"
    return priority_candidate_view(
        symbol,
        side=side,
        close=float(c_list[i_last]),
        meta=meta,
        now_ms=now_ms,
    )


def scan_m30_ema200_priority_universe(
    http: Any,
    *,
    now_ms: int | None = None,
    symbols: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(short_priority_rows, long_priority_rows)."""
    if not config.em6_bybit_m30_ema200_priority_enabled():
        return [], []
    ts = int(now_ms if now_ms is not None else time.time() * 1000)
    t0 = time.time()
    short_hits: list[dict[str, Any]] = []
    long_hits: list[dict[str, Any]] = []
    for sym in symbols:
        try:
            row = scan_m30_ema200_priority_symbol(http, sym, ts)
            if not row:
                continue
            if row.get("side") == "short":
                short_hits.append(row)
            else:
                long_hits.append(row)
        except Exception:
            log.debug("m30 ema200 priority skip %s", sym, exc_info=True)

    def _sort_key(r: dict[str, Any]) -> tuple[int, float]:
        ej = r.get("entry_json") or {}
        ago = int(ej.get("m30_ema200_price_cross_bars_ago") or 999)
        dist = abs(float(ej.get("m30_dist_ema200_pct") or 0))
        return (ago, -dist)

    short_hits.sort(key=_sort_key)
    long_hits.sort(key=_sort_key)
    log.info(
        "em6 m30 ema200 priority: short=%s long=%s / %s symbols in %.1fs",
        len(short_hits),
        len(long_hits),
        len(symbols),
        time.time() - t0,
    )
    return short_hits, long_hits