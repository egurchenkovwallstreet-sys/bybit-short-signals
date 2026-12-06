"""Полный снимок условий входа NB1 для entry_json и entry_research."""

from __future__ import annotations

import time
from typing import Any

import config
from signal_engine.live.em6_bybit.history import resolve_stats_since_ms
from signal_engine.live.em6_bybit.nb1_pretender import (
    ema20_60_side_ok,
    verify_nb1_pretender_http,
)
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.rest_nw_universe import (
    fetch_klines_ohlc,
    htf_confirms_last_arrow,
)
from signal_engine.live.em6_bybit.stoch_htf_cross import stoch_kd_cross_on_closed_bars
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars


def _ema_tf_snapshot(
    http: Any,
    symbol: str,
    interval: str,
    side: Side,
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
    if len(closed) < 62:
        return {"interval": interval, "error": "warmup"}
    c_list = [b.close for b in closed]
    ok, ema = ema20_60_side_ok(side, c_list)
    return {
        "interval": interval,
        "bar_ts": int(closed[-1].timestamp),
        "ema_side_ok": ok,
        **ema,
    }


def _kd_tf_snapshot(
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
    if len(closed) < config.em6_bybit_stoch_k_len() + 2:
        return {"interval": interval, "error": "warmup"}
    h_list = [b.high for b in closed]
    l_list = [b.low for b in closed]
    c_list = [b.close for b in closed]
    return {
        "interval": interval,
        **stoch_kd_cross_on_closed_bars(
            h_list, l_list, c_list, bar_ts=int(closed[-1].timestamp)
        ),
    }


def build_nb1_entry_audit(
    http: Any,
    *,
    symbol: str,
    side: str,
    now_ms: int | None = None,
    entry_json: dict[str, Any] | None = None,
    watch_entry_filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Снимок в момент открытия: правила претендента + M5 + версия."""
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    trade_side: Side = "long" if side == "long" else "short"
    ej = dict(entry_json or {})
    nw = dict(ej.get("nw_entry_filters") or {})
    pret_ok, pret_open = verify_nb1_pretender_http(http, symbol, trade_side, now_ms)
    htf_iv = config.em6_bybit_htf_interval()
    htf_nw: dict[str, Any] = {"interval": htf_iv}
    pack = fetch_klines_ohlc(http, symbol, interval=htf_iv, limit=config.em6_bybit_nw_kline_limit())
    if pack is not None:
        htf_closes, htf_stamps, _, _ = pack
        ok, meta = htf_confirms_last_arrow(htf_closes, htf_stamps, trade_side)
        htf_nw = {"interval": htf_iv, "htf_ok": ok, **meta}
    arrow_iv = str(
        ej.get("signal_tf")
        or nw.get("arrow_tf")
        or config.em6_bybit_entry_arrow_interval()
    )
    audit: dict[str, Any] = {
        "schema": 1,
        "captured_ms": now_ms,
        "entry_rules_version": config.em6_bybit_entry_rules_version(),
        "stats_since_ms": resolve_stats_since_ms(),
        "pretender_rules_at_open_ok": pret_ok,
        "pretender_rules_at_open": pret_open,
        "pretender_rules_at_signal": dict(nw),
        "watch_list_at_open": dict(watch_entry_filters or {}),
        "flat_lookback_hours": config.em6_bybit_flat_lookback_hours(),
        "flat_max_range_pct": config.em6_bybit_flat_max_range_pct(),
        "htf_interval": htf_iv,
        "htf_nw_at_open": htf_nw,
        "ema_at_open": {
            "m15": _ema_tf_snapshot(http, symbol, "15", trade_side, now_ms=now_ms),
            "h1": _ema_tf_snapshot(http, symbol, htf_iv, trade_side, now_ms=now_ms),
        },
        "stoch_kd_at_open": {
            "m15": _kd_tf_snapshot(http, symbol, "15", now_ms=now_ms),
            htf_iv: _kd_tf_snapshot(http, symbol, htf_iv, now_ms=now_ms),
        },
        "m5_entry": {
            "arrow_tf": arrow_iv,
            "signal_bar_ts": ej.get("signal_bar_ts"),
            "arrow": ej.get("arrow"),
            "entry_arrow_bars_ago": nw.get("entry_arrow_bars_ago"),
            "nw_out": ej.get("nw_out"),
            "close": ej.get("close"),
        },
    }
    return audit


def attach_nb1_entry_audit_to_json(
    http: Any,
    entry_json: dict[str, Any],
    *,
    symbol: str,
    side: str,
    now_ms: int,
    watch_entry_filters: dict[str, Any] | None = None,
) -> None:
    """Пишет nb1_entry_audit в entry_json и дублирует ключевые поля для аналитики."""
    audit = build_nb1_entry_audit(
        http,
        symbol=symbol,
        side=side,
        now_ms=now_ms,
        entry_json=entry_json,
        watch_entry_filters=watch_entry_filters,
    )
    entry_json["nb1_entry_audit"] = audit
    nw = entry_json.setdefault("nw_entry_filters", {})
    if isinstance(nw, dict):
        for key in (
            "flat_range_pct",
            "flat_max_range_pct",
            "flat_lookback_hours",
            "flat_bars_used",
            "htf_ok",
            "htf_interval",
            "htf_last_side",
            "stoch_d",
            "stoch_k",
            "ema_m15",
            "ema_1h",
            "stoch_kd_m15",
            "stoch_kd_1h",
            "nb1_pretender_ok",
            "entry_arrow_bars_ago",
            "arrow_tf",
        ):
            if key in audit.get("pretender_rules_at_signal", {}):
                nw.setdefault(key, audit["pretender_rules_at_signal"][key])
            elif key.startswith("flat_") and audit.get("pretender_rules_at_open"):
                nw.setdefault(key, audit["pretender_rules_at_open"].get(key))
    if audit.get("watch_list_at_open"):
        entry_json["watch_entry_filters"] = audit["watch_list_at_open"]