"""1h тренд-линии по двум экстремумам за 48h: фиксируются, новые пачка раз в 24h."""

from __future__ import annotations

import json
from typing import Any

from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

WINDOW_HOURS = 48
GENERATION_INTERVAL_MS = 24 * 3_600_000
# Минимум закрытых 1h между двумя экстремумами (строго между, не включая сами свечи).
MIN_BARS_BETWEEN_EXTREMES = 10
META_PREFIX = "h1_extreme_trend_lines:"
META_GEN_PREFIX = "h1_extreme_trend_gen_ms:"


def _bar_dicts_to_bars(candles: list[dict[str, Any]]) -> list[Bar]:
    out: list[Bar] = []
    for c in candles:
        ts = int(c.get("timestamp") or 0)
        if ts <= 0:
            continue
        cl = float(c.get("close") or 0)
        hi = float(c.get("high") or cl)
        lo = float(c.get("low") or cl)
        out.append(Bar(ts, cl, hi, lo, cl, 0.0))
    return out


def _bars_between_ok(idx_a: int, idx_b: int, min_between: int) -> bool:
    if idx_a > idx_b:
        idx_a, idx_b = idx_b, idx_a
    return (idx_b - idx_a - 1) >= min_between


def _top_two_by_key(
    bars: list[Bar],
    *,
    high: bool,
    min_bars_between: int = MIN_BARS_BETWEEN_EXTREMES,
) -> tuple[Bar, Bar] | None:
    """Две свечи с max high (или min low) за окно, с зазором ≥ min_bars_between."""
    if len(bars) < 2:
        return None
    indexed = list(enumerate(bars))
    if high:
        ranked = sorted(indexed, key=lambda ib: ib[1].high, reverse=True)
    else:
        ranked = sorted(indexed, key=lambda ib: ib[1].low)
    first_idx: int | None = None
    first_bar: Bar | None = None
    for idx_a, ba in ranked:
        if first_bar is None:
            first_idx, first_bar = idx_a, ba
            continue
        assert first_idx is not None and first_bar is not None
        if ba.timestamp == first_bar.timestamp:
            continue
        if _bars_between_ok(first_idx, idx_a, min_bars_between):
            pair = (first_bar, ba) if first_bar.timestamp <= ba.timestamp else (ba, first_bar)
            return pair
    return None


def build_batch_from_1h_candles(
    candles: list[dict[str, Any]],
    *,
    now_ms: int,
    batch_ms: int | None = None,
) -> dict[str, Any] | None:
    """Две линии: через 2 max high и 2 min low закрытых 1h за 48h."""
    bars = _bar_dicts_to_bars(candles)
    closed = closed_bars(bars, "60", now_ms)
    if len(closed) < 2:
        return None
    window_ms = WINDOW_HOURS * 3_600_000
    cut = now_ms - window_ms
    window = [b for b in closed if b.timestamp >= cut]
    if len(window) < 2:
        window = closed[-WINDOW_HOURS:] if len(closed) >= WINDOW_HOURS else closed
    highs = _top_two_by_key(window, high=True)
    lows = _top_two_by_key(window, high=False)
    if highs is None or lows is None:
        return None
    h1, h2 = highs
    l1, l2 = lows
    stamp = int(batch_ms if batch_ms is not None else now_ms)
    w0 = int(window[0].timestamp)
    w1 = int(window[-1].timestamp)
    return {
        "batch_ms": stamp,
        "window_hours": WINDOW_HOURS,
        "window_start_ms": w0,
        "window_end_ms": w1,
        "min_bars_between": MIN_BARS_BETWEEN_EXTREMES,
        "high_line": {
            "t1_ms": int(h1.timestamp),
            "p1": float(h1.high),
            "t2_ms": int(h2.timestamp),
            "p2": float(h2.high),
        },
        "low_line": {
            "t1_ms": int(l1.timestamp),
            "p1": float(l1.low),
            "t2_ms": int(l2.timestamp),
            "p2": float(l2.low),
        },
    }


def load_batches(meta_value: str | None) -> list[dict[str, Any]]:
    if not meta_value:
        return []
    try:
        data = json.loads(meta_value)
    except (TypeError, ValueError):
        return []
    if isinstance(data, list):
        return [b for b in data if isinstance(b, dict)]
    if isinstance(data, dict) and isinstance(data.get("batches"), list):
        return [b for b in data["batches"] if isinstance(b, dict)]
    return []


def append_batch(
    batches: list[dict[str, Any]], batch: dict[str, Any]
) -> list[dict[str, Any]]:
    bid = int(batch.get("batch_ms") or 0)
    if bid > 0 and any(int(b.get("batch_ms") or 0) == bid for b in batches):
        return batches
    return [*batches, batch]


def maybe_append_daily_batch(
    conn: Any,
    store: Any,
    symbol: str,
    candles_1h: list[dict[str, Any]],
    *,
    now_ms: int,
) -> list[dict[str, Any]]:
    sym = symbol.strip().upper()
    meta_key = f"{META_PREFIX}{sym}"
    gen_key = f"{META_GEN_PREFIX}{sym}"
    raw = store.get_meta(conn, meta_key)
    batches = load_batches(raw)
    last_gen = store.get_meta(conn, gen_key)
    last_ms = int(last_gen) if last_gen and str(last_gen).isdigit() else 0
    if last_ms > 0 and now_ms - last_ms < GENERATION_INTERVAL_MS:
        return batches
    batch = build_batch_from_1h_candles(candles_1h, now_ms=now_ms, batch_ms=now_ms)
    if batch is None:
        return batches
    batches = append_batch(batches, batch)
    store.set_meta(conn, meta_key, json.dumps(batches, ensure_ascii=False))
    store.set_meta(conn, gen_key, str(now_ms))
    return batches