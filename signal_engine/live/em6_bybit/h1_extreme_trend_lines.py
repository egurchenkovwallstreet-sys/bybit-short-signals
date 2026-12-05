"""1h тренд-линии по двум экстремумам за 80 свечей; новая пачка раз в 24h."""

from __future__ import annotations

import json
from typing import Any

from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

WINDOW_BARS = 80
GENERATION_INTERVAL_MS = 24 * 3_600_000
# Между двумя экстремумами — не меньше N свечей (не соседние пики).
MIN_CANDLES_BETWEEN_EXTREMES = 10
SWING_PIVOT_BARS = 2
LINE_ALGO = "swing_segment_v1"
LINE_LOW_ALGO = "swing_chrono_v1"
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


def _swing_candidates(
    window: list[Bar], *, high: bool, pivot: int = SWING_PIVOT_BARS
) -> list[tuple[int, Bar]]:
    """Локальные экстремумы: пик/впадина строже соседей в радиусе pivot."""
    n = len(window)
    if n < pivot * 2 + 1:
        return []
    out: list[tuple[int, Bar]] = []
    for i in range(pivot, n - pivot):
        b = window[i]
        val = b.high if high else b.low
        ok = True
        for j in range(1, pivot + 1):
            if high:
                if not (val > window[i - j].high and val > window[i + j].high):
                    ok = False
                    break
            elif not (val < window[i - j].low and val < window[i + j].low):
                ok = False
                break
        if ok:
            out.append((i, b))
    return out


def _pick_two_separated_from_candidates(
    candidates: list[tuple[int, Bar]],
    window: list[Bar],
    *,
    high: bool,
    min_between: int = MIN_CANDLES_BETWEEN_EXTREMES,
) -> tuple[Bar, Bar] | None:
    min_gap = int(min_between) + 1
    if len(candidates) < 2:
        return None
    keyed = (lambda b: b.high) if high else (lambda b: b.low)
    ranked = sorted(candidates, key=lambda ix: keyed(ix[1]), reverse=high)
    first_i: int | None = None
    for idx, bar in ranked:
        if first_i is None:
            first_i = idx
            continue
        if abs(idx - first_i) >= min_gap:
            lo_i, hi_i = (first_i, idx) if first_i < idx else (idx, first_i)
            return window[lo_i], window[hi_i]
    return None


def _pick_two_separated_extremes(
    window: list[Bar],
    *,
    high: bool,
    min_between: int = MIN_CANDLES_BETWEEN_EXTREMES,
) -> tuple[Bar, Bar] | None:
    """Fallback: две свечи с max high / min low в окне."""
    return _pick_two_separated_from_candidates(
        list(enumerate(window)), window, high=high, min_between=min_between
    )


def pick_two_trend_extremes(
    window: list[Bar],
    *,
    high: bool,
    min_between: int = MIN_CANDLES_BETWEEN_EXTREMES,
) -> tuple[Bar, Bar] | None:
    swings = _swing_candidates(window, high=high)
    pair = _pick_two_separated_from_candidates(
        swings, window, high=high, min_between=min_between
    )
    if pair is not None:
        return pair
    return _pick_two_separated_extremes(window, high=high, min_between=min_between)


def pick_two_low_line_extremes(
    window: list[Bar],
    *,
    min_between: int = MIN_CANDLES_BETWEEN_EXTREMES,
) -> tuple[Bar, Bar] | None:
    """Нижняя линия: ранняя и поздняя swing-впадины (как видимая опора), не 2 min wick."""
    min_gap = int(min_between) + 1
    swings = sorted(_swing_candidates(window, high=False), key=lambda ix: ix[0])
    if len(swings) >= 2:
        ia, ba = swings[0]
        ib, bb = swings[-1]
        if ib - ia >= min_gap:
            return ba, bb
        for left in range(len(swings)):
            for right in range(len(swings) - 1, left, -1):
                i0, b0 = swings[left]
                i1, b1 = swings[right]
                if i1 - i0 >= min_gap:
                    return b0, b1
    return pick_two_trend_extremes(window, high=False, min_between=min_between)


def build_batch_from_1h_candles(
    candles: list[dict[str, Any]],
    *,
    now_ms: int,
    batch_ms: int | None = None,
) -> dict[str, Any] | None:
    """Две прямые: локальные swing high/low за WINDOW_BARS (отрезок между точками)."""
    bars = _bar_dicts_to_bars(candles)
    closed = closed_bars(bars, "60", now_ms)
    if len(closed) < 2:
        return None
    window_ms = WINDOW_BARS * 3_600_000
    cut = now_ms - window_ms
    window = [b for b in closed if b.timestamp >= cut]
    if len(window) < 2:
        window = (
            closed[-WINDOW_BARS:] if len(closed) >= WINDOW_BARS else closed
        )
    highs = pick_two_trend_extremes(window, high=True)
    lows = pick_two_low_line_extremes(window)
    if highs is None or lows is None:
        return None
    h1, h2 = highs
    l1, l2 = lows
    stamp = int(batch_ms if batch_ms is not None else now_ms)
    return {
        "batch_ms": stamp,
        "window_bars": WINDOW_BARS,
        "window_hours": WINDOW_BARS,
        "window_start_ms": int(window[0].timestamp),
        "window_end_ms": int(window[-1].timestamp),
        "min_candles_between": MIN_CANDLES_BETWEEN_EXTREMES,
        "line_algo": LINE_ALGO,
        "line_low_algo": LINE_LOW_ALGO,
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
    last_batch = batches[-1] if batches and isinstance(batches[-1], dict) else None
    needs_schema_refresh = bool(
        last_batch
        and (
            "window_start_ms" not in last_batch
            or int(last_batch.get("window_bars") or last_batch.get("window_hours") or 0)
            != WINDOW_BARS
            or last_batch.get("line_algo") != LINE_ALGO
            or last_batch.get("line_low_algo") != LINE_LOW_ALGO
        )
    )
    if (
        last_ms > 0
        and now_ms - last_ms < GENERATION_INTERVAL_MS
        and not needs_schema_refresh
    ):
        return batches
    batch = build_batch_from_1h_candles(candles_1h, now_ms=now_ms, batch_ms=now_ms)
    if batch is None:
        return batches
    batches = append_batch(batches, batch)
    store.set_meta(conn, meta_key, json.dumps(batches, ensure_ascii=False))
    store.set_meta(conn, gen_key, str(now_ms))
    return batches