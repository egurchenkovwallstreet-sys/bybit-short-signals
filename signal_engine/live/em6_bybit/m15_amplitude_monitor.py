"""Мониторинг M15: расширение / сужение диапазона (high-low) vs предыдущее окно — только UI."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import config
from signal_engine.live.em6_bybit.m15_volume_stair_watch import fetch_klines_ohlcv
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.nw_entry_filters import nw_flat_range_pct
from signal_engine.live.em6_bybit.price_move_pretender import price_move_side
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

AmpRegime = Literal["expand", "contract"]


def m15_amplitude_regime_at_bar(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    bar_index: int,
    *,
    interval: str = "15",
) -> tuple[AmpRegime | None, dict[str, Any]]:
    lookback = config.em6_bybit_flat_lookback_bars(interval)
    i = bar_index
    need = 2 * lookback
    if i < need - 1:
        return None, {
            "amp_reason": "warmup",
            "amp_bars_need": need,
            "amp_bars_have": i + 1,
        }
    prev_end = i - lookback
    prev_start = prev_end - lookback + 1
    cur_start = i - lookback + 1
    range_cur = nw_flat_range_pct(highs, lows, start=cur_start, end=i)
    range_prev = nw_flat_range_pct(highs, lows, start=prev_start, end=prev_end)
    if range_cur is None or range_prev is None:
        return None, {"amp_reason": "nan"}
    eps = 0.05
    denom = max(float(range_prev), eps)
    ratio = float(range_cur) / denom
    expand_thr = config.em6_bybit_m15_amplitude_expand_ratio()
    contract_thr = config.em6_bybit_m15_amplitude_contract_ratio()
    meta: dict[str, Any] = {
        "amp_range_cur_pct": round(float(range_cur), 4),
        "amp_range_prev_pct": round(float(range_prev), 4),
        "amp_ratio": round(ratio, 4),
        "amp_lookback_bars": lookback,
        "amp_lookback_hours": config.em6_bybit_flat_lookback_hours(),
        "amp_expand_ratio_min": expand_thr,
        "amp_contract_ratio_max": contract_thr,
    }
    if ratio + 1e-9 >= expand_thr:
        meta["amp_regime"] = "expand"
        meta["amp_reason"] = "ok"
        return "expand", meta
    if ratio <= contract_thr + 1e-9:
        meta["amp_regime"] = "contract"
        meta["amp_reason"] = "ok"
        return "contract", meta
    meta["amp_reason"] = "neutral"
    return None, meta


def amplitude_candidate_view(
    symbol: str,
    *,
    side: Side,
    regime: AmpRegime,
    close: float,
    amp_meta: dict[str, Any],
    move_meta: dict[str, Any],
    now_ms: int,
) -> dict[str, Any]:
    ratio = float(amp_meta.get("amp_ratio") or 0)
    arrow = "▲" if side == "long" else "▼"
    tag = "↑" if regime == "expand" else "↓"
    stretch = f"AMP{tag}·{arrow}·×{ratio:.2f}"
    ej: dict[str, Any] = {
        "watch_mode": "m15_amplitude",
        "amp_regime": regime,
        "nb1_ok": False,
        "expected_side": side,
        "strategy_line": "nb1",
        **amp_meta,
        **{k: v for k, v in move_meta.items() if k.startswith("price_move")},
    }
    phase = (
        "m15_amplitude_expand" if regime == "expand" else "m15_amplitude_contract"
    )
    return {
        "symbol": symbol,
        "side": side,
        "phase": phase,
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


def scan_m15_amplitude_symbol(
    http: Any,
    symbol: str,
    now_ms: int,
) -> dict[str, Any] | None:
    if not config.em6_bybit_m15_amplitude_monitor_enabled():
        return None
    iv = "15"
    lookback = config.em6_bybit_flat_lookback_bars(iv)
    need = max(32, 2 * lookback + 4)
    pack = fetch_klines_ohlcv(http, symbol, interval=iv, limit=need)
    if pack is None:
        return None
    closes, stamps, highs, lows, opens, volumes = pack
    bars = [
        Bar(stamps[i], opens[i], highs[i], lows[i], closes[i], volumes[i])
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, iv, now_ms)
    if len(closed) < 2 * lookback:
        return None
    h_list = [b.high for b in closed]
    l_list = [b.low for b in closed]
    c_list = [b.close for b in closed]
    i_last = len(c_list) - 1
    regime, amp_meta = m15_amplitude_regime_at_bar(
        h_list, l_list, c_list, i_last, interval=iv
    )
    if regime is None:
        return None
    move_side, move_meta = price_move_side(c_list, i_last, interval=iv)
    side: Side = move_side if move_side in ("long", "short") else "long"
    amp_meta["amp_bar_start_ts"] = int(stamps[max(0, i_last - lookback + 1)])
    amp_meta["amp_bar_end_ts"] = int(stamps[i_last])
    return amplitude_candidate_view(
        symbol,
        side=side,
        regime=regime,
        close=float(c_list[i_last]),
        amp_meta=amp_meta,
        move_meta=move_meta,
        now_ms=now_ms,
    )


def scan_m15_amplitude_universe(
    http: Any,
    *,
    now_ms: int | None = None,
    symbols: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not config.em6_bybit_m15_amplitude_monitor_enabled():
        return [], []
    ts = int(now_ms if now_ms is not None else time.time() * 1000)
    t0 = time.time()
    expand_hits: list[dict[str, Any]] = []
    contract_hits: list[dict[str, Any]] = []
    for sym in symbols:
        try:
            row = scan_m15_amplitude_symbol(http, sym, ts)
            if not row:
                continue
            ej = row.get("entry_json") or {}
            if ej.get("amp_regime") == "expand":
                expand_hits.append(row)
            elif ej.get("amp_regime") == "contract":
                contract_hits.append(row)
        except Exception:
            log.debug("m15 amplitude skip %s", sym, exc_info=True)

    def _ratio(r: dict[str, Any]) -> float:
        return float((r.get("entry_json") or {}).get("amp_ratio") or 0)

    expand_hits.sort(key=_ratio, reverse=True)
    contract_hits.sort(key=_ratio)
    log.info(
        "em6 m15 amplitude scan: expand=%s contract=%s / %s symbols in %.1fs",
        len(expand_hits),
        len(contract_hits),
        len(symbols),
        time.time() - t0,
    )
    return expand_hits, contract_hits