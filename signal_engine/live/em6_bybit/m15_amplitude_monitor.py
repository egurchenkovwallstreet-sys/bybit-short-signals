"""Мониторинг M15: расширение / сужение по телу свечи и объёму внутри окна — только UI."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import config
from signal_engine.live.em6_bybit.m15_volume_stair_watch import fetch_klines_ohlcv
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

AmpRegime = Literal["expand", "contract"]


def bar_body_pct(
    open_px: float, close_px: float, high_px: float, low_px: float
) -> float:
    mid = (float(high_px) + float(low_px)) / 2.0
    if mid <= 0:
        mid = abs(float(close_px)) or 1.0
    return abs(float(close_px) - float(open_px)) / mid * 100.0


def window_mean_body_pct(
    opens: list[float],
    closes: list[float],
    highs: list[float],
    lows: list[float],
    *,
    start: int,
    end: int,
) -> float:
    if end < start:
        return 0.0
    total = 0.0
    n = 0
    for i in range(start, end + 1):
        total += bar_body_pct(opens[i], closes[i], highs[i], lows[i])
        n += 1
    return total / n if n else 0.0


def amplitude_price_move_side(
    closes: list[float],
    bar_index: int,
    *,
    interval: str = "15",
) -> tuple[Side | None, dict[str, Any]]:
    """Явное движение цены за amp_move lookback (дефолт 10h, ≥15%)."""
    iv = interval
    lookback = config.em6_bybit_m15_amplitude_move_lookback_bars(iv)
    min_pct = config.em6_bybit_m15_amplitude_move_min_pct()
    hours = config.em6_bybit_m15_amplitude_move_lookback_hours()
    meta: dict[str, Any] = {
        "amp_move_lookback_hours": hours,
        "amp_move_lookback_bars": lookback,
        "amp_move_min_pct": min_pct,
        "amp_move_interval": iv,
    }
    j = bar_index - lookback
    if j < 0 or bar_index >= len(closes):
        meta["amp_move_reason"] = "warmup"
        return None, meta
    c_now = float(closes[bar_index])
    c_old = float(closes[j])
    if c_old <= 0:
        meta["amp_move_reason"] = "warmup"
        return None, meta
    pct = (c_now - c_old) / c_old * 100.0
    meta.update(
        {
            "price_move_pct": round(pct, 4),
            "price_move_lookback_hours": hours,
            "amp_move_pct": round(pct, 4),
            "amp_move_close_now": round(c_now, 8),
            "amp_move_close_ref": round(c_old, 8),
        }
    )
    if pct >= min_pct - 1e-12:
        meta["amp_move_trend"] = "up"
        return "long", meta
    if pct <= -min_pct + 1e-12:
        meta["amp_move_trend"] = "down"
        return "short", meta
    meta["amp_move_reason"] = "move_too_small"
    return None, meta


def window_volume_sum(volumes: list[float], *, start: int, end: int) -> float:
    if end < start:
        return 0.0
    return sum(float(volumes[i]) for i in range(start, end + 1))


def m15_amplitude_regime_at_bar(
    opens: list[float],
    highs: list[float],
    lows: list[float],
    closes: list[float],
    volumes: list[float],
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

    body_cur = window_mean_body_pct(
        opens, closes, highs, lows, start=cur_start, end=i
    )
    body_prev = window_mean_body_pct(
        opens, closes, highs, lows, start=prev_start, end=prev_end
    )
    vol_cur = window_volume_sum(volumes, start=cur_start, end=i)
    vol_prev = window_volume_sum(volumes, start=prev_start, end=prev_end)

    eps_body = 0.02
    eps_vol = 1e-9
    body_ratio = float(body_cur) / max(float(body_prev), eps_body)
    vol_ratio = float(vol_cur) / max(float(vol_prev), eps_vol)

    expand_thr = config.em6_bybit_m15_amplitude_expand_ratio()
    contract_thr = config.em6_bybit_m15_amplitude_contract_ratio()
    meta: dict[str, Any] = {
        "amp_metric": "body_and_volume",
        "amp_body_mean_cur_pct": round(body_cur, 4),
        "amp_body_mean_prev_pct": round(body_prev, 4),
        "amp_body_ratio": round(body_ratio, 4),
        "amp_vol_cur": round(vol_cur, 4),
        "amp_vol_prev": round(vol_prev, 4),
        "amp_vol_ratio": round(vol_ratio, 4),
        "amp_lookback_bars": lookback,
        "amp_lookback_hours": config.em6_bybit_flat_lookback_hours(),
        "amp_expand_ratio_min": expand_thr,
        "amp_contract_ratio_max": contract_thr,
    }

    if body_ratio + 1e-9 >= expand_thr and vol_ratio + 1e-9 >= expand_thr:
        combo = min(body_ratio, vol_ratio)
        meta["amp_regime"] = "expand"
        meta["amp_ratio"] = round(combo, 4)
        meta["amp_reason"] = "ok"
        return "expand", meta

    if body_ratio <= contract_thr + 1e-9 and vol_ratio <= contract_thr + 1e-9:
        combo = max(body_ratio, vol_ratio)
        meta["amp_regime"] = "contract"
        meta["amp_ratio"] = round(combo, 4)
        meta["amp_reason"] = "ok"
        return "contract", meta

    if body_ratio + 1e-9 >= expand_thr and vol_ratio + 1e-9 < expand_thr:
        meta["amp_reason"] = "body_only_expand"
    elif vol_ratio + 1e-9 >= expand_thr and body_ratio + 1e-9 < expand_thr:
        meta["amp_reason"] = "vol_only_expand"
    elif body_ratio <= contract_thr + 1e-9 and vol_ratio > contract_thr + 1e-9:
        meta["amp_reason"] = "body_only_contract"
    elif vol_ratio <= contract_thr + 1e-9 and body_ratio > contract_thr + 1e-9:
        meta["amp_reason"] = "vol_only_contract"
    else:
        meta["amp_reason"] = "neutral"
    meta["amp_ratio"] = round(min(body_ratio, vol_ratio), 4)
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
    move_lb = config.em6_bybit_m15_amplitude_move_lookback_bars(iv)
    need = max(32, 2 * lookback + 4, move_lb + 8)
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
    o_list = [b.open for b in closed]
    h_list = [b.high for b in closed]
    l_list = [b.low for b in closed]
    c_list = [b.close for b in closed]
    v_list = [b.volume for b in closed]
    i_last = len(c_list) - 1
    regime, amp_meta = m15_amplitude_regime_at_bar(
        o_list, h_list, l_list, c_list, v_list, i_last, interval=iv
    )
    if regime is None:
        return None
    move_side, move_meta = amplitude_price_move_side(c_list, i_last, interval=iv)
    if regime == "expand":
        if move_side not in ("long", "short"):
            return None
        side: Side = move_side
    else:
        pct = float(move_meta.get("amp_move_pct") or move_meta.get("price_move_pct") or 0)
        side = move_side if move_side in ("long", "short") else ("long" if pct >= 0 else "short")
    amp_meta["amp_bar_start_ts"] = int(closed[max(0, i_last - lookback + 1)].timestamp)
    amp_meta["amp_bar_end_ts"] = int(closed[i_last].timestamp)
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