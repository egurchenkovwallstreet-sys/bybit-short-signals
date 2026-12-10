"""Претенденты UI: 14d по одну сторону EMA200 H1, пробой за 24h, 3 close закрепления — только мониторинг."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.h1_ema200_arrow_gate import H1_EMA_LEN, H1_INTERVAL
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

ReclaimSide = Literal["long", "short"]

_MS_DAY = 86_400_000


def _confirm_closes(
    closes: list[float],
    ema200: list[float | None],
    i: int,
    *,
    confirm_bars: int,
    side: ReclaimSide,
) -> bool:
    if i < confirm_bars - 1:
        return False
    for k in range(i - confirm_bars + 1, i + 1):
        e = ema200[k]
        if e is None:
            return False
        c = float(closes[k])
        f = float(e)
        if side == "long":
            if c <= f + 1e-12:
                return False
        elif c >= f - 1e-12:
            return False
    return True


def _regime_days_ok(
    closes: list[float],
    ema200: list[float | None],
    stamps: list[int],
    *,
    confirm_start_idx: int,
    side: ReclaimSide,
    reclaim_days: float,
) -> tuple[bool, int]:
    """До блока закрепления: все close строго по нужную сторону EMA."""
    span_ms = int(max(1.0, reclaim_days) * _MS_DAY)
    period_end_idx = confirm_start_idx - 1
    if period_end_idx < 0:
        return False, 0
    period_end_ts = int(stamps[period_end_idx])
    period_start_ts = int(stamps[confirm_start_idx]) - span_ms
    n = 0
    for k in range(len(closes)):
        ts = int(stamps[k])
        if ts < period_start_ts or ts > period_end_ts:
            continue
        e = ema200[k]
        if e is None:
            return False, n
        c = float(closes[k])
        f = float(e)
        if side == "long":
            if c >= f - 1e-12:
                return False, n
        elif c <= f + 1e-12:
            return False, n
        n += 1
    min_bars = max(8, int(reclaim_days * 24 * 0.85))
    return n >= min_bars, n


def _cross_in_window(
    closes: list[float],
    ema200: list[float | None],
    stamps: list[int],
    i: int,
    *,
    now_ms: int,
    breakout_ms: int,
    side: ReclaimSide,
) -> tuple[bool, int, dict[str, Any]]:
    cutoff = int(now_ms) - int(breakout_ms)
    meta: dict[str, Any] = {"h1_reclaim_breakout_cutoff_ms": cutoff}
    cross_idx = -1
    cross_ts = 0
    for k in range(1, i + 1):
        if int(stamps[k]) < cutoff:
            continue
        e0 = ema200[k - 1]
        e1 = ema200[k]
        if e0 is None or e1 is None:
            continue
        c0 = float(closes[k - 1])
        c1 = float(closes[k])
        f0 = float(e0)
        f1 = float(e1)
        if side == "long":
            if c0 <= f0 + 1e-12 and c1 > f1 + 1e-12:
                cross_idx = k
                cross_ts = int(stamps[k])
        elif c0 >= f0 - 1e-12 and c1 < f1 - 1e-12:
            cross_idx = k
            cross_ts = int(stamps[k])
    if cross_idx < 0:
        meta["h1_reclaim_reason"] = "no_cross_in_24h"
        return False, -1, meta
    meta.update(
        {
            "h1_reclaim_cross_bar_ts": cross_ts,
            "h1_reclaim_cross_idx": cross_idx,
            "h1_reclaim_ms_since_cross": int(now_ms) - cross_ts,
        }
    )
    return True, cross_idx, meta


def h1_ema200_reclaim_at_bar(
    closes: list[float],
    stamps: list[int],
    bar_index: int,
    *,
    now_ms: int,
    side: ReclaimSide,
) -> tuple[bool, dict[str, Any]]:
    reclaim_days = config.em6_bybit_h1_ema200_reclaim_days()
    confirm = config.em6_bybit_h1_ema200_reclaim_confirm_bars()
    breakout_ms = config.em6_bybit_h1_ema200_reclaim_breakout_ms()
    need = H1_EMA_LEN + int(reclaim_days * 24) + confirm + 8
    i = bar_index
    meta: dict[str, Any] = {
        "watch_mode": "h1_ema200_reclaim",
        "h1_reclaim_side": side,
        "h1_reclaim_days": reclaim_days,
        "h1_reclaim_confirm_bars": confirm,
        "h1_reclaim_breakout_hours": breakout_ms / 3_600_000.0,
    }
    if len(closes) < need or i < H1_EMA_LEN + confirm:
        meta["h1_reclaim_reason"] = "warmup"
        return False, meta
    ema200 = ema(closes, H1_EMA_LEN)
    if ema200[i] is None:
        meta["h1_reclaim_reason"] = "warmup"
        return False, meta

    if not _confirm_closes(closes, ema200, i, confirm_bars=confirm, side=side):
        meta["h1_reclaim_reason"] = "confirm_fail"
        return False, meta

    confirm_start = i - confirm + 1
    ok_days, n_below = _regime_days_ok(
        closes,
        ema200,
        stamps,
        confirm_start_idx=confirm_start,
        side=side,
        reclaim_days=reclaim_days,
    )
    meta["h1_reclaim_regime_bars"] = n_below
    if not ok_days:
        meta["h1_reclaim_reason"] = "regime_days_fail"
        return False, meta

    ok_x, _x_idx, x_meta = _cross_in_window(
        closes,
        ema200,
        stamps,
        i,
        now_ms=now_ms,
        breakout_ms=breakout_ms,
        side=side,
    )
    meta.update(x_meta)
    if not ok_x:
        return False, meta

    meta.update(
        {
            "h1_reclaim_reason": "ok",
            "close_h1": round(float(closes[i]), 8),
            "ema200_h1": round(float(ema200[i]), 8),
            "h1_reclaim_confirm_start_ts": int(stamps[confirm_start]),
        }
    )
    return True, meta


def reclaim_candidate_view(
    symbol: str,
    *,
    side: ReclaimSide,
    close: float,
    reclaim_meta: dict[str, Any],
    now_ms: int,
) -> dict[str, Any]:
    arrow = "▲" if side == "long" else "▼"
    days = reclaim_meta.get("h1_reclaim_days", 14)
    stretch = f"H1·EMA200·{arrow}·{days}d→3×"
    phase = (
        "h1_ema200_reclaim_long" if side == "long" else "h1_ema200_reclaim_short"
    )
    ej: dict[str, Any] = {
        "watch_mode": "h1_ema200_reclaim",
        "h1_reclaim_side": side,
        "nb1_ok": False,
        "expected_side": side,
        "strategy_line": "nb1",
        "h1_reclaim_priority": 1,
        **reclaim_meta,
    }
    return {
        "symbol": symbol,
        "side": side,
        "phase": phase,
        "signal_bar_ts": int(reclaim_meta.get("h1_reclaim_cross_bar_ts") or 0),
        "cross": "lower" if side == "long" else "upper",
        "close": close,
        "nw_out": 0.0,
        "stretch_column": stretch,
        "since_ms": now_ms,
        "pending": False,
        "entry_json": ej,
        "stoch_ok": True,
    }


def scan_h1_ema200_reclaim_symbol(
    http: Any,
    symbol: str,
    now_ms: int,
) -> dict[str, Any] | None:
    if not config.em6_bybit_h1_ema200_reclaim_monitor_enabled():
        return None
    days = config.em6_bybit_h1_ema200_reclaim_days()
    limit = min(
        1000,
        H1_EMA_LEN + int(days * 24) + config.em6_bybit_h1_ema200_reclaim_confirm_bars() + 48,
    )
    pack = fetch_klines_ohlc(http, symbol, interval=H1_INTERVAL, limit=limit)
    if pack is None:
        return None
    closes, stamps, highs, lows = pack
    bars = [
        Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, H1_INTERVAL, now_ms)
    if len(closed) < H1_EMA_LEN + 16:
        return None
    c_list = [b.close for b in closed]
    t_list = [int(b.timestamp) for b in closed]
    i_last = len(c_list) - 1

    ok_long, long_meta = h1_ema200_reclaim_at_bar(
        c_list, t_list, i_last, now_ms=now_ms, side="long"
    )
    if ok_long:
        return reclaim_candidate_view(
            symbol,
            side="long",
            close=float(c_list[i_last]),
            reclaim_meta=long_meta,
            now_ms=now_ms,
        )
    ok_short, short_meta = h1_ema200_reclaim_at_bar(
        c_list, t_list, i_last, now_ms=now_ms, side="short"
    )
    if ok_short:
        return reclaim_candidate_view(
            symbol,
            side="short",
            close=float(c_list[i_last]),
            reclaim_meta=short_meta,
            now_ms=now_ms,
        )
    return None


def scan_h1_ema200_reclaim_universe(
    http: Any,
    *,
    now_ms: int | None = None,
    symbols: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not config.em6_bybit_h1_ema200_reclaim_monitor_enabled():
        return [], []
    ts = int(now_ms if now_ms is not None else time.time() * 1000)
    t0 = time.time()
    long_hits: list[dict[str, Any]] = []
    short_hits: list[dict[str, Any]] = []
    for sym in symbols:
        try:
            row = scan_h1_ema200_reclaim_symbol(http, sym, ts)
            if not row:
                continue
            if row.get("side") == "long":
                long_hits.append(row)
            elif row.get("side") == "short":
                short_hits.append(row)
        except Exception:
            log.debug("h1 ema200 reclaim skip %s", sym, exc_info=True)

    def _sort_key(r: dict[str, Any]) -> int:
        ej = r.get("entry_json") or {}
        return int(ej.get("h1_reclaim_ms_since_cross") or 10**15)

    long_hits.sort(key=_sort_key)
    short_hits.sort(key=_sort_key)
    log.info(
        "em6 h1 ema200 reclaim: long=%s short=%s / %s symbols in %.1fs",
        len(long_hits),
        len(short_hits),
        len(symbols),
        time.time() - t0,
    )
    return long_hits, short_hits