"""Снимок входа NB1: стох/NW по TF (M5…4h), BTC, биржа, альт-рынок, доходности."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import numpy as np

import config
from signal_engine.live.em6_bybit.nadaraya_watson import (
    Side,
    arrows_in_series,
    last_historical_arrow,
    nw_smoother_line,
)
from signal_engine.live.em6_bybit.nw_entry_filters import (
    stoch_meta_last_closed,
    stoch_watch_side,
)
from signal_engine.live.em6_bybit.rest_nw_universe import (
    _bar_step_ms,
    fetch_klines_ohlc,
    top_linear_usdt_symbols,
)
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

ENTRY_RESEARCH_SCHEMA_VERSION = 3
BTC_SYMBOL = "BTCUSDT"

# Стох + NW на претендентах и в полном снимке входа — один набор TF.
STOCH_INTERVALS = ("5", "15", "30", "60", "240")


def research_tf_intervals() -> tuple[str, ...]:
    return STOCH_INTERVALS


def _stoch_zone_label(stoch_d: float | None) -> str:
    if stoch_d is None or not np.isfinite(stoch_d):
        return "unknown"
    if stoch_d <= config.em6_bybit_stoch_long_max() + 1e-9:
        return "long"
    if stoch_d + 1e-9 >= config.em6_bybit_stoch_short_min():
        return "short"
    return "neutral"


def _pct_return(closes: list[float], bars_back: int) -> float | None:
    if bars_back < 1 or len(closes) <= bars_back:
        return None
    a = float(closes[-1 - bars_back])
    b = float(closes[-1])
    if not np.isfinite(a) or abs(a) < 1e-12 or not np.isfinite(b):
        return None
    return round((b / a - 1.0) * 100.0, 4)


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
    from signal_engine.live.em6_bybit.stoch_htf_cross import stoch_kd_cross_on_closed_bars

    kd = stoch_kd_cross_on_closed_bars(
        h_list, l_list, c_list, bar_ts=int(closed[-1].timestamp)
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
        "ret_last_bar_pct": _pct_return(c_list, 1),
        "stoch_k_prev": kd.get("stoch_k_prev"),
        "stoch_d_prev": kd.get("stoch_d_prev"),
        "kd_cross": kd.get("kd_cross"),
        "k_vs_d": kd.get("k_vs_d"),
    }


def nw_last_snapshot(
    http: Any,
    symbol: str,
    interval: str,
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
    min_need = config.em6_bybit_nw_smoother_min_bars()
    if len(closed) < min_need:
        return {"interval": interval, "error": "insufficient_bars"}
    c_list = [b.close for b in closed]
    t_list = [b.timestamp for b in closed]
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    repaint = config.em6_bybit_nw_entry_repaint()
    last = last_historical_arrow(c_list, t_list, h=h, window=window, repaint=repaint)
    out_line = nw_smoother_line(
        np.asarray(c_list, dtype=float), h=h, window=window, repaint=repaint
    )
    i_last = len(c_list) - 1
    nw_cur = float(out_line[i_last]) if len(out_line) > i_last else None
    step = _bar_step_ms(interval)
    row: dict[str, Any] = {
        "interval": interval,
        "bar_ts": int(t_list[i_last]),
        "bar_close_ms": int(t_list[i_last]) + step,
        "close": round(float(c_list[i_last]), 8),
        "nw_out": round(nw_cur, 8) if nw_cur is not None and np.isfinite(nw_cur) else None,
    }
    if last:
        row.update(
            {
                "last_arrow_side": last.get("side"),
                "last_arrow": last.get("arrow"),
                "last_arrow_bar_ts": int(last["bar_ts"]),
                "last_arrow_nw_out": round(float(last["out"]), 8),
                "last_arrow_bars_ago": i_last
                - t_list.index(int(last["bar_ts"]))
                if int(last["bar_ts"]) in t_list
                else None,
            }
        )
    else:
        row["last_arrow_side"] = None
    return row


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


def _ticker_row(http: Any, symbol: str) -> dict[str, Any] | None:
    try:
        resp = http.get_tickers(category="linear", symbol=symbol)
    except Exception:
        log.debug("entry research ticker %s", symbol, exc_info=True)
        return None
    lst = (resp.get("result") or {}).get("list") or []
    return lst[0] if lst else None


def exchange_microstructure(http: Any, symbol: str) -> dict[str, Any]:
    t = _ticker_row(http, symbol)
    out: dict[str, Any] = {"symbol": symbol}
    if not t:
        out["error"] = "no_ticker"
        return out
    for key, src, cast in (
        ("last_price", "lastPrice", float),
        ("mark_price", "markPrice", float),
        ("index_price", "indexPrice", float),
        ("turnover24h", "turnover24h", float),
        ("volume24h", "volume24h", float),
        ("open_interest", "openInterest", float),
        ("funding_rate", "fundingRate", float),
    ):
        raw = t.get(src)
        if raw is None or raw == "":
            continue
        try:
            out[key] = cast(raw)
        except (TypeError, ValueError):
            pass
    p24 = t.get("price24hPcnt")
    if p24 is not None and p24 != "":
        try:
            out["price24h_pcnt"] = round(float(p24) * 100.0, 4)
        except (TypeError, ValueError):
            pass
    try:
        resp = http.get_open_interest(
            category="linear",
            symbol=symbol,
            intervalTime="5min",
            limit=2,
        )
        oi_rows = list(reversed((resp.get("result") or {}).get("list") or []))
        if len(oi_rows) >= 2:
            a = float(oi_rows[-2].get("openInterest") or 0)
            b = float(oi_rows[-1].get("openInterest") or 0)
            if abs(a) > 1e-12:
                out["oi_change_5m_pct"] = round((b / a - 1.0) * 100.0, 4)
    except Exception:
        log.debug("entry research oi %s", symbol, exc_info=True)
    buy_vol = 0.0
    sell_vol = 0.0
    try:
        resp = http.get_public_trade_history(
            category="linear", symbol=symbol, limit=200
        )
        for tr in (resp.get("result") or {}).get("list") or []:
            side = str(tr.get("side") or "").lower()
            vol = float(tr.get("size") or 0)
            if side == "buy":
                buy_vol += vol
            elif side == "sell":
                sell_vol += vol
    except Exception:
        log.debug("entry research trades %s", symbol, exc_info=True)
    tot = buy_vol + sell_vol
    if tot > 0:
        out["taker_buy_vol"] = round(buy_vol, 6)
        out["taker_sell_vol"] = round(sell_vol, 6)
        out["taker_buy_ratio"] = round(buy_vol / tot, 4)
    return out


def symbol_price_returns(http: Any, symbol: str, *, now_ms: int) -> dict[str, Any]:
    out: dict[str, Any] = {"symbol": symbol}
    for iv, label in (("60", "1h"), ("240", "4h")):
        pack = fetch_klines_ohlc(http, symbol, interval=iv, limit=5)
        if pack is None:
            continue
        closes = pack[0]
        r = _pct_return(closes, 1)
        if r is not None:
            out[f"ret_{label}_pct"] = r
    pack_d = fetch_klines_ohlc(http, symbol, interval="D", limit=4)
    if pack_d is not None:
        closes = pack_d[0]
        r1 = _pct_return(closes, 1)
        r2 = _pct_return(closes, 2)
        if r1 is not None:
            out["ret_1d_pct"] = r1
        if r2 is not None:
            out["ret_2d_pct"] = r2
    return out


def btc_research_block(
    http: Any,
    trade_side: Side,
    *,
    now_ms: int,
) -> dict[str, Any]:
    stoch: dict[str, Any] = {}
    nw_last: dict[str, Any] = {}
    returns: dict[str, Any] = {}
    for iv in STOCH_INTERVALS:
        stoch[iv] = stoch_snapshot(
            http, BTC_SYMBOL, iv, trade_side, now_ms=now_ms
        )
        nw_last[iv] = nw_last_snapshot(http, BTC_SYMBOL, iv, now_ms=now_ms)
        closes = None
        pack = fetch_klines_ohlc(http, BTC_SYMBOL, interval=iv, limit=3)
        if pack is not None:
            closes = pack[0]
            r = _pct_return(closes, 1)
            if r is not None:
                returns[iv] = r
    return {
        "symbol": BTC_SYMBOL,
        "stoch_by_tf": stoch,
        "nw_by_tf": nw_last,
        "ret_last_bar_by_tf": returns,
    }


def alt_market_snapshot(
    http: Any,
    *,
    now_ms: int,
    sample: int = 40,
) -> dict[str, Any]:
    syms = [
        s
        for s in top_linear_usdt_symbols(http, limit=sample + 5)
        if s != BTC_SYMBOL
    ][:sample]
    rets: list[float] = []
    up = 0
    p24: list[float] = []
    for sym in syms:
        pack = fetch_klines_ohlc(http, sym, interval="60", limit=3)
        if pack is not None:
            closes = pack[0]
            bars = [
                Bar(pack[1][i], closes[i], pack[2][i], pack[3][i], closes[i], 0.0)
                for i in range(len(closes))
            ]
            closed = closed_bars(bars, "60", now_ms)
            if len(closed) >= 2:
                c_list = [b.close for b in closed]
                r = _pct_return(c_list, 1)
                if r is not None:
                    rets.append(r)
                    if r > 0:
                        up += 1
        t = _ticker_row(http, sym)
        if t and t.get("price24hPcnt") not in (None, ""):
            try:
                p24.append(float(t["price24hPcnt"]) * 100.0)
            except (TypeError, ValueError):
                pass
    out: dict[str, Any] = {
        "universe_sample": len(syms),
        "alt_ret_1h_sample": len(rets),
    }
    if rets:
        out["pct_symbols_up_1h"] = round(100.0 * up / len(rets), 2)
        out["mean_alt_ret_1h_pct"] = round(sum(rets) / len(rets), 4)
    if p24:
        out["mean_alt_price24h_pcnt"] = round(sum(p24) / len(p24), 4)
        out["pct_symbols_up_24h"] = round(
            100.0 * sum(1 for x in p24 if x > 0) / len(p24), 2
        )
    return out


def enrich_candidate_entry_filters(
    http: Any,
    symbol: str,
    side: Side,
    entry_filters: dict[str, Any],
    *,
    now_ms: int,
) -> dict[str, Any]:
    """Стох + последняя NW по M5/M15/M30/1h/4h на карточке претендента."""
    filt = dict(entry_filters or {})
    stoch_map: dict[str, Any] = {}
    nw_map: dict[str, Any] = {}
    for iv in STOCH_INTERVALS:
        if iv == "15" and filt.get("stoch_d") is not None:
            stoch_map[iv] = {
                "interval": iv,
                "stoch_k": filt.get("stoch_k"),
                "stoch_d": filt.get("stoch_d"),
                "zone": _stoch_zone_label(
                    float(filt["stoch_d"])
                    if filt.get("stoch_d") is not None
                    else None
                ),
            }
        else:
            stoch_map[iv] = stoch_snapshot(
                http, symbol, iv, side, now_ms=now_ms
            )
        nw_map[iv] = nw_last_snapshot(http, symbol, iv, now_ms=now_ms)
    filt["research_tf_stoch"] = stoch_map
    filt["research_tf_nw"] = nw_map
    filt["research_tf_captured_ms"] = now_ms
    filt["research_schema_version"] = ENTRY_RESEARCH_SCHEMA_VERSION
    return filt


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
    nw_by_tf: dict[str, Any] = {}
    for iv in STOCH_INTERVALS:
        stoch_by_tf[iv] = stoch_snapshot(
            http, symbol, iv, trade_side, now_ms=now_ms
        )
        nw_by_tf[iv] = nw_last_snapshot(http, symbol, iv, now_ms=now_ms)

    max_arrows = max(50, int(config.EM6_BYBIT_ENTRY_RESEARCH_MAX_ARROWS))
    arrows_by_tf: dict[str, list[dict[str, Any]]] = {}
    for iv in STOCH_INTERVALS:
        arrows_by_tf[iv] = nw_arrows_on_interval(
            http, symbol, iv, now_ms=now_ms, max_arrows=max_arrows
        )

    context = {
        "schema_version": ENTRY_RESEARCH_SCHEMA_VERSION,
        "btc": btc_research_block(http, trade_side, now_ms=now_ms),
        "symbol_returns": symbol_price_returns(http, symbol, now_ms=now_ms),
        "exchange": exchange_microstructure(http, symbol),
        "alt_market": alt_market_snapshot(http, now_ms=now_ms),
        "nw_by_tf": nw_by_tf,
    }
    if config.em6_bybit_use_nw_smoother() and str(ej.get("entry_mode") or "").startswith(
        "nw_smoother"
    ):
        if ej.get("nb1_entry_audit"):
            context["nb1_entry_audit"] = ej.get("nb1_entry_audit")
        else:
            try:
                from signal_engine.live.em6_bybit.nb1_entry_audit import (
                    build_nb1_entry_audit,
                )

                context["nb1_entry_audit"] = build_nb1_entry_audit(
                    http,
                    symbol=symbol,
                    side=side,
                    now_ms=now_ms,
                    entry_json=ej,
                    watch_entry_filters=ej.get("watch_entry_filters"),
                )
            except Exception:
                log.exception("entry research nb1 audit %s", symbol)
        from signal_engine.live.em6_bybit.nb1_entry_audit import (
            _ema_tf_snapshot,
            _kd_tf_snapshot,
        )

        context["ema_by_tf"] = {
            "15": _ema_tf_snapshot(http, symbol, "15", trade_side, now_ms=now_ms),
            config.em6_bybit_htf_interval(): _ema_tf_snapshot(
                http,
                symbol,
                config.em6_bybit_htf_interval(),
                trade_side,
                now_ms=now_ms,
            ),
        }
        context["stoch_kd_extended"] = {
            "15": _kd_tf_snapshot(http, symbol, "15", now_ms=now_ms),
            config.em6_bybit_htf_interval(): _kd_tf_snapshot(
                http, symbol, config.em6_bybit_htf_interval(), now_ms=now_ms
            ),
        }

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
        "context_json": context,
        "entry_json": ej,
    }