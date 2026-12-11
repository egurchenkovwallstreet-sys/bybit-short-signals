"""Панели приоритета: наклон EMA200 на H1 за N закрытых баров (±min %)."""

from __future__ import annotations

import logging
import time
from typing import Any

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

H1_INTERVAL = "60"
EMA_LEN = 200


def ema200_slope_over_bars_pct(
    ema200: list[float | None],
    i: int,
    *,
    bars: int,
) -> float | None:
    j = i - int(bars)
    if j < 0 or i >= len(ema200):
        return None
    e0 = ema200[j]
    e1 = ema200[i]
    if e0 is None or e1 is None or abs(float(e0)) < 1e-12:
        return None
    return (float(e1) - float(e0)) / abs(float(e0)) * 100.0


def evaluate_h1_ema200_slope5(
    closes: list[float],
    *,
    bar_index: int,
) -> dict[str, Any]:
    bars = config.em6_bybit_h1_ema200_slope5_bars()
    min_pct = config.em6_bybit_h1_ema200_slope5_min_pct()
    meta: dict[str, Any] = {
        "watch_mode": "h1_ema200_slope5",
        "h1_ema200_slope_interval": H1_INTERVAL,
        "h1_ema200_slope_bars": bars,
        "h1_ema200_slope_min_pct": min_pct,
    }
    i = bar_index
    if i < EMA_LEN + bars:
        meta["h1_ema200_slope_reason"] = "warmup"
        return meta
    e200 = ema(closes, EMA_LEN)
    slope = ema200_slope_over_bars_pct(e200, i, bars=bars)
    if slope is None:
        meta["h1_ema200_slope_reason"] = "ema_warmup"
        return meta
    c = float(closes[i])
    e200v = e200[i]
    meta["h1_ema200_slope5_pct"] = round(slope, 4)
    if e200v is not None:
        e = float(e200v)
        meta.update(
            {
                "h1_close": round(c, 8),
                "h1_ema200": round(e, 8),
                "h1_dist_ema200_pct": round((c - e) / abs(e) * 100.0, 4),
            }
        )
    side: Side | None = None
    if slope <= -min_pct + 1e-12:
        side = "short"
        meta["h1_ema200_slope_trend"] = "down"
        meta["h1_ema200_slope_hit"] = True
    elif slope >= min_pct - 1e-12:
        side = "long"
        meta["h1_ema200_slope_trend"] = "up"
        meta["h1_ema200_slope_hit"] = True
    else:
        meta["h1_ema200_slope_hit"] = False
        meta["h1_ema200_slope_reason"] = "below_threshold"
    meta["expected_side"] = side
    return meta


def is_h1_ema200_slope5_panel_row(row: dict[str, Any]) -> bool:
    """Только актуальный формат панели (не legacy M30 cross)."""
    if not row:
        return False
    ej = row.get("entry_json") if isinstance(row.get("entry_json"), dict) else {}
    if str(row.get("phase") or "") == "h1_ema200_slope5":
        return ej.get("watch_mode") == "h1_ema200_slope5" and bool(
            ej.get("h1_ema200_slope_hit")
        )
    return False


def filter_h1_ema200_panel_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if is_h1_ema200_slope5_panel_row(r)]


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
    ej.setdefault("expected_side", side)
    return {
        "symbol": symbol,
        "side": side,
        "phase": "h1_ema200_slope5",
        "signal_bar_ts": 0,
        "cross": "lower" if side == "long" else "upper",
        "close": close,
        "nw_out": 0.0,
        "stretch_column": "H1E200",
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
    need = max(config.em6_bybit_nw_kline_limit(), EMA_LEN + config.em6_bybit_h1_ema200_slope5_bars() + 10)
    pack = fetch_klines_ohlc(http, symbol, interval=H1_INTERVAL, limit=need)
    if pack is None:
        return None
    closes, stamps, highs, lows = pack
    bars = [
        Bar(stamps[j], closes[j], highs[j], lows[j], closes[j], 0.0)
        for j in range(len(closes))
    ]
    closed = closed_bars(bars, H1_INTERVAL, now_ms)
    bars_need = EMA_LEN + config.em6_bybit_h1_ema200_slope5_bars() + 2
    if len(closed) < bars_need:
        return None
    c_list = [b.close for b in closed]
    i_last = len(c_list) - 1
    meta = evaluate_h1_ema200_slope5(c_list, bar_index=i_last)
    if not meta.get("h1_ema200_slope_hit"):
        return None
    side = meta.get("expected_side")
    if side not in ("long", "short"):
        return None
    return priority_candidate_view(
        symbol,
        side=side,  # type: ignore[arg-type]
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
    """(short_panel_rows, long_panel_rows) — наклон EMA200 H1 вниз / вверх."""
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
            log.debug("h1 ema200 slope5 skip %s", sym, exc_info=True)

    def _sort_key(r: dict[str, Any]) -> float:
        ej = r.get("entry_json") or {}
        return abs(float(ej.get("h1_ema200_slope5_pct") or 0))

    short_hits.sort(key=_sort_key, reverse=True)
    long_hits.sort(key=_sort_key, reverse=True)
    log.info(
        "em6 h1 ema200 slope5: short=%s long=%s / %s symbols in %.1fs",
        len(short_hits),
        len(long_hits),
        len(symbols),
        time.time() - t0,
    )
    return short_hits, long_hits