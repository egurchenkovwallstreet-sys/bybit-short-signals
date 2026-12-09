"""Претенденты M15: растущий объём (каждая свеча ≥ step%) и одно направление, ≥ min баров."""

from __future__ import annotations

import logging
import time
from typing import Any

import config
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)


def fetch_klines_ohlcv(
    http: Any, symbol: str, *, interval: str, limit: int
) -> tuple[list[float], list[int], list[float], list[float], list[float], list[float]] | None:
    try:
        resp = http.get_kline(
            category="linear",
            symbol=symbol,
            interval=str(interval),
            limit=min(limit, 1000),
        )
    except Exception:
        return None
    rows = (resp.get("result") or {}).get("list") or []
    if len(rows) < 8:
        return None
    rows = list(reversed(rows))
    opens = [float(r[1]) for r in rows]
    highs = [float(r[2]) for r in rows]
    lows = [float(r[3]) for r in rows]
    closes = [float(r[4]) for r in rows]
    volumes = [float(r[5]) for r in rows]
    stamps = [int(r[0]) for r in rows]
    return closes, stamps, highs, lows, opens, volumes


def _candle_dir(opens: list[float], closes: list[float], i: int) -> int:
    if closes[i] > opens[i]:
        return 1
    if closes[i] < opens[i]:
        return -1
    return 0


def m15_volume_stair_at_bar(
    opens: list[float],
    closes: list[float],
    volumes: list[float],
    bar_index: int,
    *,
    min_bars: int | None = None,
    step_pct: float | None = None,
) -> tuple[Side | None, dict[str, Any]]:
    """
    Цепочка заканчивается на bar_index (последняя закрытая M15).
    vol[i] >= vol[i-1] * (1 + step%); все свечи в одну сторону (close vs open).
    """
    min_n = min_bars if min_bars is not None else config.em6_bybit_m15_volume_stair_min_bars()
    step = (
        step_pct if step_pct is not None else config.em6_bybit_m15_volume_stair_step_pct()
    )
    step_ratio = 1.0 + max(0.0, float(step)) / 100.0
    meta: dict[str, Any] = {
        "vol_stair_min_bars": min_n,
        "vol_stair_step_pct": step,
        "vol_stair_interval": "15",
    }
    if bar_index < 1 or bar_index >= len(closes):
        meta["vol_stair_reason"] = "warmup"
        return None, meta
    d0 = _candle_dir(opens, closes, bar_index)
    if d0 == 0:
        meta["vol_stair_reason"] = "flat_last_bar"
        return None, meta
    side: Side = "long" if d0 > 0 else "short"
    chain_end = bar_index
    chain_start = bar_index
    i = bar_index
    while i > 0:
        if volumes[i] + 1e-15 < volumes[i - 1] * step_ratio:
            break
        if _candle_dir(opens, closes, i - 1) != d0:
            break
        chain_start = i - 1
        i -= 1
    chain_len = chain_end - chain_start + 1
    meta["vol_stair_bars"] = chain_len
    meta["vol_stair_bar_start_ts"] = None
    meta["vol_stair_bar_end_ts"] = None
    if chain_len < min_n:
        meta["vol_stair_reason"] = "chain_too_short"
        return None, meta
    v0 = float(volumes[chain_start])
    v1 = float(volumes[chain_end])
    meta.update(
        {
            "vol_stair_reason": "ok",
            "vol_stair_side": side,
            "vol_stair_vol_first": round(v0, 4),
            "vol_stair_vol_last": round(v1, 4),
            "vol_stair_vol_ratio": round(v1 / v0, 4) if v0 > 0 else None,
            "vol_stair_close": round(float(closes[chain_end]), 8),
        }
    )
    return side, meta


def volume_stair_candidate_view(
    symbol: str,
    *,
    side: Side,
    close: float,
    stair_meta: dict[str, Any],
    now_ms: int,
) -> dict[str, Any]:
    arrow = "▲" if side == "long" else "▼"
    n = int(stair_meta.get("vol_stair_bars") or 0)
    stretch = f"VOL·{arrow}·{n}"
    ej = {
        "watch_mode": "m15_volume_stair",
        "nb1_ok": True,
        "expected_side": side,
        "strategy_line": "nb1",
        **stair_meta,
    }
    return {
        "symbol": symbol,
        "side": side,
        "phase": "m15_volume_stair",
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


def scan_m15_volume_stair_symbol(
    http: Any,
    symbol: str,
    now_ms: int,
) -> dict[str, Any] | None:
    if not config.em6_bybit_m15_volume_stair_enabled():
        return None
    iv = config.em6_bybit_entry_interval()
    need = max(32, config.em6_bybit_m15_volume_stair_min_bars() + 4)
    pack = fetch_klines_ohlcv(http, symbol, interval=iv, limit=need)
    if pack is None:
        return None
    closes, stamps, highs, lows, opens, volumes = pack
    bars = [
        Bar(stamps[i], opens[i], highs[i], lows[i], closes[i], volumes[i])
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, iv, now_ms)
    if len(closed) < config.em6_bybit_m15_volume_stair_min_bars():
        return None
    o_list = [b.open for b in closed]
    c_list = [b.close for b in closed]
    v_list = [b.volume for b in closed]
    t_list = [b.timestamp for b in closed]
    i_last = len(c_list) - 1
    side, meta = m15_volume_stair_at_bar(o_list, c_list, v_list, i_last)
    if side is None:
        return None
    meta["vol_stair_bar_start_ts"] = int(t_list[i_last - int(meta["vol_stair_bars"]) + 1])
    meta["vol_stair_bar_end_ts"] = int(t_list[i_last])
    return volume_stair_candidate_view(
        symbol,
        side=side,
        close=float(c_list[i_last]),
        stair_meta=meta,
        now_ms=now_ms,
    )


def scan_m15_volume_stair_universe(
    http: Any,
    *,
    now_ms: int | None = None,
    symbols: list[str],
) -> list[dict[str, Any]]:
    if not config.em6_bybit_m15_volume_stair_enabled():
        return []
    ts = int(now_ms if now_ms is not None else time.time() * 1000)
    t0 = time.time()
    hits: list[dict[str, Any]] = []
    for sym in symbols:
        try:
            row = scan_m15_volume_stair_symbol(http, sym, ts)
            if row:
                hits.append(row)
        except Exception:
            log.debug("vol stair skip %s", sym, exc_info=True)
    hits.sort(
        key=lambda r: (
            int((r.get("entry_json") or {}).get("vol_stair_bars") or 0),
            float((r.get("entry_json") or {}).get("vol_stair_vol_ratio") or 0),
        ),
        reverse=True,
    )
    log.info(
        "em6 m15 volume stair scan: %s hits / %s symbols in %.1fs",
        len(hits),
        len(symbols),
        time.time() - t0,
    )
    return hits