"""Entry context v4: 20 закрытых баров × 5 TF — OHLCV, NW, стох, EMA, RSI + BTC и рынок."""

from __future__ import annotations

import logging
import time
from typing import Any

import numpy as np

import config
from signal_engine.indicators import ema, rsi
from signal_engine.live.em6_bybit.nadaraya_watson import arrow_on_bar, nw_smoother_line
from signal_engine.live.em6_bybit.nw_entry_filters import (
    stochastic_d_smoothed,
    stochastic_k_smoothed,
)
from signal_engine.live.em6_bybit.rest_nw_universe import top_linear_usdt_symbols
from signal_engine.live.em6_bybit.stoch_htf_cross import classify_kd_cross
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

ENTRY_CONTEXT_V4_SCHEMA = 1
V4_INTERVALS = ("5", "15", "30", "60", "240")
BTC_SYMBOL = "BTCUSDT"


def entry_context_v4_bar_count() -> int:
    return max(5, int(config.EM6_BYBIT_ENTRY_CONTEXT_V4_BARS))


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
        log.debug("v4 klines %s %s", symbol, interval, exc_info=True)
        return None
    rows = (resp.get("result") or {}).get("list") or []
    min_need = max(80, entry_context_v4_bar_count() + 65)
    if len(rows) < min_need:
        return None
    rows = list(reversed(rows))
    highs = [float(r[2]) for r in rows]
    lows = [float(r[3]) for r in rows]
    closes = [float(r[4]) for r in rows]
    stamps = [int(r[0]) for r in rows]
    vols = [float(r[5]) if len(r) > 5 else 0.0 for r in rows]
    turns = [float(r[6]) if len(r) > 6 else vols[i] for i, r in enumerate(rows)]
    return closes, stamps, highs, lows, vols, turns


def _closed_ohlcv(
    pack: tuple,
    interval: str,
    now_ms: int,
) -> tuple[list[float], list[int], list[float], list[float], list[float]] | None:
    closes, stamps, highs, lows, vols, turns = pack
    bars = [
        Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], vols[i])
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, interval, now_ms)
    need = entry_context_v4_bar_count() + 30
    if len(closed) < need:
        return None
    vol_out = [
        float(turns[i]) if i < len(turns) and turns[i] > 0 else float(vols[i])
        for i in range(len(closed))
    ]
    return (
        [b.close for b in closed],
        [int(b.timestamp) for b in closed],
        [b.high for b in closed],
        [b.low for b in closed],
        vol_out,
    )


def _rsi_at(closes: list[float], end: int, period: int = 14) -> float | None:
    if end < period:
        return None
    v = rsi(closes[: end + 1], period)
    return round(float(v), 2) if v is not None and np.isfinite(v) else None


def _volume_ratio(vols: list[float], end: int, lookback: int = 20) -> float | None:
    start = max(0, end - lookback + 1)
    window = vols[start : end + 1]
    if not window or window[-1] <= 0:
        return None
    avg = sum(window) / len(window)
    if avg <= 0:
        return None
    return round(float(window[-1] / avg), 4)


def series_last_n_bars(
    *,
    symbol: str,
    interval: str,
    closes: list[float],
    stamps: list[int],
    highs: list[float],
    lows: list[float],
    vols: list[float],
    n_bars: int,
    btc_closes: list[float] | None = None,
) -> dict[str, Any]:
    """Последние n закрытых баров: индикаторы по каждому бару (компактные списки)."""
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    repaint = config.em6_bybit_nw_entry_repaint()
    c_arr = np.asarray(closes, dtype=float)
    nw = nw_smoother_line(c_arr, h=h, window=window, repaint=repaint)
    e20 = ema(closes, 20)
    e60 = ema(closes, 60)
    e200 = ema(closes, 200) if len(closes) >= 200 else [None] * len(closes)

    start = max(0, len(closes) - n_bars)
    out_ts: list[int] = []
    out_c: list[float] = []
    out_h: list[float] = []
    out_l: list[float] = []
    out_vol: list[float] = []
    out_vol_r: list[float | None] = []
    out_rsi: list[float | None] = []
    out_k: list[float | None] = []
    out_d: list[float | None] = []
    out_e20: list[float | None] = []
    out_e60: list[float | None] = []
    out_e200: list[float | None] = []
    out_nw: list[float | None] = []
    out_arrow: list[str | None] = []
    out_range: list[float | None] = []
    out_body: list[float | None] = []
    out_rs_btc: list[float | None] = []

    for i in range(start, len(closes)):
        ts = int(stamps[i])
        c = float(closes[i])
        hi, lo = float(highs[i]), float(lows[i])
        out_ts.append(ts)
        out_c.append(round(c, 8))
        out_h.append(round(hi, 8))
        out_l.append(round(lo, 8))
        out_vol.append(round(float(vols[i]), 4))
        out_vol_r.append(_volume_ratio(vols, i))
        out_rsi.append(_rsi_at(closes, i))
        k = stochastic_k_smoothed(highs, lows, closes, i)
        d = stochastic_d_smoothed(highs, lows, closes, i)
        out_k.append(round(k, 2) if k is not None else None)
        out_d.append(round(d, 2) if d is not None else None)
        e20v = e20[i]
        e60v = e60[i]
        out_e20.append(round(float(e20v), 8) if e20v is not None else None)
        out_e60.append(round(float(e60v), 8) if e60v is not None else None)
        e200v = e200[i] if i < len(e200) else None
        out_e200.append(round(float(e200v), 8) if e200v is not None else None)
        nw_v = float(nw[i]) if i < len(nw) and np.isfinite(nw[i]) else None
        out_nw.append(round(nw_v, 8) if nw_v is not None else None)
        _, side, arrow, _ = arrow_on_bar(
            closes, stamps, i, h=h, window=window, repaint=repaint
        )
        out_arrow.append(arrow if arrow else None)
        if c > 0:
            out_range.append(round((hi - lo) / c * 100.0, 4))
            open_p = float(closes[i - 1]) if i > 0 else c
            out_body.append(round((c - open_p) / c * 100.0, 4))
        else:
            out_range.append(None)
            out_body.append(None)
        if btc_closes is not None and len(btc_closes) > i and i > 0:
            b0 = float(btc_closes[i - 1])
            b1 = float(btc_closes[i])
            c0 = float(closes[i - 1])
            if abs(b0) > 1e-12 and abs(c0) > 1e-12:
                rs = (c / c0 - 1.0) - (b1 / b0 - 1.0)
                out_rs_btc.append(round(rs * 100.0, 4))
            else:
                out_rs_btc.append(None)
        else:
            out_rs_btc.append(None)

    i_last = len(closes) - 1
    kd_cross, k_vs_d = classify_kd_cross(
        out_k[-2] if len(out_k) >= 2 else None,
        out_d[-2] if len(out_d) >= 2 else None,
        out_k[-1] if out_k else None,
        out_d[-1] if out_d else None,
    )
    ret_n = _pct_ret(closes, min(n_bars, len(closes) - 1))
    ret_btc_n = (
        _pct_ret(btc_closes, min(n_bars, len(btc_closes) - 1))
        if btc_closes and len(btc_closes) > n_bars
        else None
    )

    return {
        "symbol": symbol,
        "interval": interval,
        "bars": n_bars,
        "bar_ts": out_ts,
        "close": out_c,
        "high": out_h,
        "low": out_l,
        "volume": out_vol,
        "volume_vs_avg20": out_vol_r,
        "rsi14": out_rsi,
        "stoch_k": out_k,
        "stoch_d": out_d,
        "ema20": out_e20,
        "ema60": out_e60,
        "ema200": out_e200,
        "nw_out": out_nw,
        "nw_arrow": out_arrow,
        "range_pct": out_range,
        "body_pct": out_body,
        "rs_vs_btc_bar_pct": out_rs_btc,
        "last": {
            "bar_ts": out_ts[-1] if out_ts else None,
            "kd_cross": kd_cross,
            "k_vs_d": k_vs_d,
            "ret_last_bar_pct": _pct_ret(closes, 1),
            "ret_n_bars_pct": ret_n,
            "ret_btc_n_bars_pct": ret_btc_n,
            "rel_strength_n_bars_pct": (
                round(ret_n - ret_btc_n, 4)
                if ret_n is not None and ret_btc_n is not None
                else None
            ),
        },
    }


def _pct_ret(closes: list[float], bars_back: int) -> float | None:
    if bars_back < 1 or len(closes) <= bars_back:
        return None
    a = float(closes[-1 - bars_back])
    b = float(closes[-1])
    if abs(a) < 1e-12:
        return None
    return round((b / a - 1.0) * 100.0, 4)


def tf_series_v4(
    http: Any,
    symbol: str,
    interval: str,
    *,
    now_ms: int,
    n_bars: int,
    btc_pack_closed: tuple | None = None,
) -> dict[str, Any]:
    limit = config.em6_bybit_nw_kline_limit()
    pack = fetch_klines_ohlcv(http, symbol, interval=interval, limit=limit)
    if pack is None:
        return {"interval": interval, "symbol": symbol, "error": "no_klines"}
    closed = _closed_ohlcv(pack, interval, now_ms)
    if closed is None:
        return {"interval": interval, "symbol": symbol, "error": "insufficient_bars"}
    c, ts, h, l, v = closed
    btc_c: list[float] | None = None
    if btc_pack_closed is not None:
        btc_c = btc_pack_closed[0]
        if len(btc_c) != len(c):
            m = min(len(btc_c), len(c))
            btc_c = btc_c[-m:]
            c, ts, h, l, v = c[-m:], ts[-m:], h[-m:], l[-m:], v[-m:]
    return series_last_n_bars(
        symbol=symbol,
        interval=interval,
        closes=c,
        stamps=ts,
        highs=h,
        lows=l,
        vols=v,
        n_bars=n_bars,
        btc_closes=btc_c,
    )


def market_and_btc_v4(http: Any, *, now_ms: int, n_bars: int) -> dict[str, Any]:
    from signal_engine.live.em6_bybit.entry_research import (
        alt_market_snapshot,
        exchange_microstructure,
    )

    out: dict[str, Any] = {
        "captured_ms": now_ms,
        "btc_symbol": BTC_SYMBOL,
        "btc_micro": exchange_microstructure(http, BTC_SYMBOL),
        "alt_market": alt_market_snapshot(http, now_ms=now_ms, sample=40),
    }
    fundings: list[float] = []
    for sym in top_linear_usdt_symbols(http, limit=30, min_turnover_usdt=5_000_000):
        t = exchange_microstructure(http, sym)
        fr = t.get("funding_rate")
        if fr is not None:
            try:
                fundings.append(float(fr))
            except (TypeError, ValueError):
                pass
    if fundings:
        out["top30_mean_funding"] = round(sum(fundings) / len(fundings), 6)
        out["top30_max_funding"] = round(max(fundings), 6)
        out["top30_min_funding"] = round(min(fundings), 6)
    return out


def build_entry_context_v4(
    http: Any,
    *,
    symbol: str,
    side: str,
    now_ms: int | None = None,
    entry_json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Полный v4: рынок + BTC + символ на 5 TF × n баров."""
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    n_bars = entry_context_v4_bar_count()
    limit = config.em6_bybit_nw_kline_limit()

    btc_by_tf: dict[str, Any] = {}
    btc_closed_cache: dict[str, tuple] = {}
    for iv in V4_INTERVALS:
        pack = fetch_klines_ohlcv(http, BTC_SYMBOL, interval=iv, limit=limit)
        if pack is None:
            btc_by_tf[iv] = {"error": "no_klines"}
            continue
        closed = _closed_ohlcv(pack, iv, now_ms)
        if closed is None:
            btc_by_tf[iv] = {"error": "insufficient_bars"}
            continue
        btc_closed_cache[iv] = closed
        c, ts, h, l, v = closed
        btc_by_tf[iv] = series_last_n_bars(
            symbol=BTC_SYMBOL,
            interval=iv,
            closes=c,
            stamps=ts,
            highs=h,
            lows=l,
            vols=v,
            n_bars=n_bars,
            btc_closes=None,
        )

    symbol_by_tf: dict[str, Any] = {}
    for iv in V4_INTERVALS:
        btc_closed = btc_closed_cache.get(iv)
        symbol_by_tf[iv] = tf_series_v4(
            http,
            symbol,
            iv,
            now_ms=now_ms,
            n_bars=n_bars,
            btc_pack_closed=btc_closed,
        )

    ej = dict(entry_json or {})
    return {
        "schema": ENTRY_CONTEXT_V4_SCHEMA,
        "captured_ms": now_ms,
        "symbol": symbol,
        "side": side,
        "bars_per_tf": n_bars,
        "intervals": list(V4_INTERVALS),
        "entry_rules_version": config.em6_bybit_entry_rules_version(),
        "market": market_and_btc_v4(http, now_ms=now_ms, n_bars=n_bars),
        "btc_by_tf": btc_by_tf,
        "symbol_by_tf": symbol_by_tf,
        "nb1_entry_audit": ej.get("nb1_entry_audit"),
        "nw_entry_filters": ej.get("nw_entry_filters"),
    }