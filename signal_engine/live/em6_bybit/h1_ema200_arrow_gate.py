"""H1 EMA200: выше — только long NW-стрелки, ниже — только short."""

from __future__ import annotations

from typing import Any

from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

H1_INTERVAL = "60"
H1_EMA_LEN = 200
H1_MIN_BARS = H1_EMA_LEN + 2
# Фильтр стрелок на графике — только эти TF; M15/M5/… — все стрелки NW.
H1_EMA200_ARROW_CHART_INTERVALS = frozenset({"30", "60"})


def h1_ema200_arrow_allowed_side(closes: list[float]) -> tuple[Side | None, dict[str, Any]]:
    """Последняя закрытая 1h: close > EMA200 → long; close < EMA200 → short."""
    meta: dict[str, Any] = {"h1_ema200_tf": H1_INTERVAL}
    if len(closes) < H1_MIN_BARS:
        meta["nb1_reason"] = "h1_ema200_warmup"
        return None, meta
    e200 = ema(closes, H1_EMA_LEN)
    cur = e200[-1]
    if cur is None:
        meta["nb1_reason"] = "h1_ema200_warmup"
        return None, meta
    close = float(closes[-1])
    f200 = float(cur)
    meta.update(
        {
            "close_h1": round(close, 8),
            "ema200_h1": round(f200, 8),
        }
    )
    if close > f200 + 1e-12:
        meta["h1_ema200_regime"] = "long_only"
        return "long", meta
    if close < f200 - 1e-12:
        meta["h1_ema200_regime"] = "short_only"
        return "short", meta
    meta["nb1_reason"] = "h1_ema200_on_line"
    meta["h1_ema200_regime"] = "none"
    return None, meta


def h1_ema200_permits_arrow_side(
    side: Side,
    closes_h1: list[float],
) -> tuple[bool, dict[str, Any]]:
    allowed, meta = h1_ema200_arrow_allowed_side(closes_h1)
    if allowed is None:
        return False, meta
    if side != allowed:
        meta["nb1_reason"] = (
            "h1_ema200_blocks_short"
            if side == "short"
            else "h1_ema200_blocks_long"
        )
        return False, meta
    meta["h1_ema200_ok"] = True
    return True, meta


def h1_ema200_permits_from_http(
    http: Any,
    symbol: str,
    side: Side,
    now_ms: int,
    *,
    limit: int = 260,
) -> tuple[bool, dict[str, Any]]:
    pack = fetch_klines_ohlc(http, symbol, interval=H1_INTERVAL, limit=max(limit, H1_MIN_BARS))
    if pack is None:
        return False, {"nb1_reason": "no_klines_h1"}
    closes, stamps, _, _ = pack
    bars = [Bar(stamps[i], closes[i], closes[i], closes[i], closes[i], 0.0) for i in range(len(closes))]
    closed = closed_bars(bars, H1_INTERVAL, now_ms)
    if len(closed) < H1_MIN_BARS:
        return False, {"nb1_reason": "h1_ema200_warmup"}
    c_list = [b.close for b in closed]
    return h1_ema200_permits_arrow_side(side, c_list)


def filter_nw_arrows_by_h1_ema200(
    arrows: list[dict[str, Any]],
    allowed: Side | None,
) -> list[dict[str, Any]]:
    if allowed is None:
        return []
    return [a for a in arrows if str(a.get("side")) == allowed]


def h1_ema200_regime_at_ms(
    closes_h1: list[float],
    stamps_h1: list[int],
    at_ms: int,
) -> Side | None:
    """Режим на момент at_ms: последняя закрытая 1h к этому времени."""
    if len(closes_h1) != len(stamps_h1) or not closes_h1:
        return None
    bars = [
        Bar(stamps_h1[i], closes_h1[i], closes_h1[i], closes_h1[i], closes_h1[i], 0.0)
        for i in range(len(closes_h1))
    ]
    closed = closed_bars(bars, H1_INTERVAL, int(at_ms))
    if len(closed) < H1_MIN_BARS:
        return None
    c_list = [b.close for b in closed]
    allowed, _ = h1_ema200_arrow_allowed_side(c_list)
    return allowed


def filter_nw_arrows_by_h1_ema200_history(
    arrows: list[dict[str, Any]],
    closes_h1: list[float],
    stamps_h1: list[int],
    chart_interval: str,
) -> list[dict[str, Any]]:
    """Long-стрелка только там, где на 1h close > EMA200; short — где ниже."""
    from signal_engine.live.em6_bybit.rest_nw_universe import _bar_step_ms

    step = _bar_step_ms(chart_interval)
    kept: list[dict[str, Any]] = []
    for a in arrows:
        side = str(a.get("side") or "")
        bar_ts = int(a.get("bar_ts") or 0)
        if side not in ("long", "short") or bar_ts <= 0:
            continue
        regime = h1_ema200_regime_at_ms(closes_h1, stamps_h1, bar_ts + step)
        if regime is not None and side == regime:
            kept.append(a)
    return kept


def apply_h1_ema200_to_chart_pack(
    pack: dict[str, Any],
    closes_h1: list[float],
    stamps_h1: list[int],
    chart_interval: str,
    *,
    now_ms: int | None = None,
) -> dict[str, Any]:
    out = dict(pack)
    arrows = list(out.get("arrows") or [])
    out["arrows"] = filter_nw_arrows_by_h1_ema200_history(
        arrows, closes_h1, stamps_h1, chart_interval
    )
    bars = [
        Bar(stamps_h1[i], closes_h1[i], closes_h1[i], closes_h1[i], closes_h1[i], 0.0)
        for i in range(len(closes_h1))
    ]
    at = (
        int(now_ms)
        if now_ms is not None
        else (int(stamps_h1[-1]) + 3_600_000 if stamps_h1 else 0)
    )
    closed = closed_bars(bars, H1_INTERVAL, at)
    c_now = [b.close for b in closed] if len(closed) >= H1_MIN_BARS else []
    allowed_now, meta = (
        h1_ema200_arrow_allowed_side(c_now) if c_now else (None, {"nb1_reason": "h1_ema200_warmup"})
    )
    out["h1_ema200"] = meta
    out["h1_ema200_allowed_side"] = allowed_now
    out["h1_ema200_filter"] = "per_bar_history"
    return out