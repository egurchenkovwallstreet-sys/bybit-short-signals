"""Снимок входа EM6 для анализа: стох M15/M30/1h/4h, все NW-стрелки, лаг от стрелки M5."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import numpy as np

import config
from signal_engine.live.em6_bybit.nadaraya_watson import (
    Side,
    arrows_in_series,
    nw_smoother_line,
)
from signal_engine.live.em6_bybit.nw_entry_filters import (
    stoch_meta_last_closed,
    stoch_watch_side,
)
from signal_engine.live.em6_bybit.rest_nw_universe import (
    _bar_step_ms,
    fetch_klines_ohlc,
)
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

STOCH_INTERVALS = ("15", "30", "60", "240")


def _stoch_zone_label(stoch_d: float | None) -> str:
    if stoch_d is None or not np.isfinite(stoch_d):
        return "unknown"
    if stoch_d <= config.em6_bybit_stoch_long_max() + 1e-9:
        return "long"
    if stoch_d + 1e-9 >= config.em6_bybit_stoch_short_min():
        return "short"
    return "neutral"


def stoch_snapshot(
    http: Any,
    symbol: str,
    interval: str,
    trade_side: Side,
    *,
    now_ms: int,
) -> dict[str, Any]:
    need = config.em6_bybit_nw_kline_limit()
    pack = fetch_klines_ohlc(http, symbol, interval=interval, limit=need)
    if pack is None:
        return {"interval": interval, "error": "no_klines"}
    closes, stamps, highs, lows = pack
    bars = [
        Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, interval, now_ms)
    if len(closed) < config.em6_bybit_stoch_k_len():
        return {"interval": interval, "error": "insufficient_bars"}
    h_list = [b.high for b in closed]
    l_list = [b.low for b in closed]
    c_list = [b.close for b in closed]
    i = len(c_list) - 1
    meta = stoch_meta_last_closed(trade_side, h_list, l_list, c_list, bar_index=i)
    d = meta.get("stoch_d")
    zone = _stoch_zone_label(float(d) if d is not None else None)
    watch_side = stoch_watch_side(
        float(d) if d is not None and np.isfinite(float(d)) else None
    )
    return {
        "interval": interval,
        "bar_ts": int(closed[-1].timestamp),
        "stoch_k": meta.get("stoch_k"),
        "stoch_d": meta.get("stoch_d"),
        "stoch_ok": meta.get("stoch_ok"),
        "zone": zone,
        "watch_side": watch_side,
        "stoch_long_max": meta.get("stoch_long_max"),
        "stoch_short_min": meta.get("stoch_short_min"),
    }


def nw_arrows_on_interval(
    http: Any,
    symbol: str,
    interval: str,
    *,
    now_ms: int,
    max_arrows: int | None = None,
) -> list[dict[str, Any]]:
    need = config.em6_bybit_nw_kline_limit()
    pack = fetch_klines_ohlc(http, symbol, interval=interval, limit=need)
    if pack is None:
        return []
    closes, stamps, highs, lows = pack
    bars = [
        Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, interval, now_ms)
    min_need = config.em6_bybit_nw_smoother_min_bars()
    if len(closed) < min_need:
        return []
    c_list = [b.close for b in closed]
    t_list = [b.timestamp for b in closed]
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    repaint = config.em6_bybit_nw_entry_repaint()
    out = nw_smoother_line(
        np.asarray(c_list, dtype=float), h=h, window=window, repaint=repaint
    )
    warm = max(2, window - 1)
    raw = arrows_in_series(out, t_list, min_warm=warm)
    step = _bar_step_ms(interval)
    out_rows: list[dict[str, Any]] = []
    i_last = len(c_list) - 1
    ts_to_idx = {int(ts): j for j, ts in enumerate(t_list)}
    for a in raw:
        bar_ts = int(a["bar_ts"])
        idx = ts_to_idx.get(bar_ts)
        out_rows.append(
            {
                "interval": interval,
                "bar_ts": bar_ts,
                "bar_close_ms": bar_ts + step,
                "side": a["side"],
                "arrow": a["arrow"],
                "nw_out": round(float(a["out"]), 8),
                "bars_ago": i_last - idx if idx is not None else None,
            }
        )
    if max_arrows is not None and len(out_rows) > max_arrows:
        out_rows = out_rows[-max_arrows:]
    return out_rows


def build_entry_research(
    http: Any,
    *,
    symbol: str,
    side: str,
    opened_at_ms: int,
    entry_json: dict[str, Any] | None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Полный снимок для таблицы em6_bybit_entry_research."""
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    ej = dict(entry_json or {})
    ef = ej.get("nw_entry_filters")
    if isinstance(ef, dict):
        for k, v in ef.items():
            ej.setdefault(k, v)
    trade_side: Side = "long" if side == "long" else "short"
    arrow_ts = int(ej.get("signal_bar_ts") or 0)
    arrow_iv = str(
        ej.get("signal_tf")
        or ej.get("nw_tf")
        or config.em6_bybit_entry_arrow_interval()
    )
    arrow_step = _bar_step_ms(arrow_iv)
    arrow_close_ms = arrow_ts + arrow_step if arrow_ts > 0 else None
    ms_after = (
        int(opened_at_ms) - int(arrow_close_ms)
        if arrow_close_ms is not None
        else None
    )

    stoch_by_tf: dict[str, Any] = {}
    for iv in STOCH_INTERVALS:
        stoch_by_tf[iv] = stoch_snapshot(
            http, symbol, iv, trade_side, now_ms=now_ms
        )

    max_arrows = max(50, int(config.EM6_BYBIT_ENTRY_RESEARCH_MAX_ARROWS))
    arrows_by_tf: dict[str, list[dict[str, Any]]] = {}
    for iv in STOCH_INTERVALS:
        arrows_by_tf[iv] = nw_arrows_on_interval(
            http, symbol, iv, now_ms=now_ms, max_arrows=max_arrows
        )

    return {
        "symbol": symbol,
        "side": side,
        "opened_at": int(opened_at_ms),
        "captured_at": now_ms,
        "entry_arrow_bar_ts": arrow_ts or None,
        "entry_arrow_interval": arrow_iv,
        "entry_arrow_close_ms": arrow_close_ms,
        "ms_after_arrow_close": ms_after,
        "entry_arrow_bars_ago": ej.get("entry_arrow_bars_ago"),
        "stoch_by_tf": stoch_by_tf,
        "arrows_by_tf": arrows_by_tf,
        "entry_json": ej,
    }