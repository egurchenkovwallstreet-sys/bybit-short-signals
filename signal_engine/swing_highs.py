"""Pivot-максимумы и цепочка понижающихся вершин (только закрытые свечи)."""

from __future__ import annotations

from dataclasses import dataclass

import config
from signal_engine.state import Bar

_INTERVAL_MS = {
    "1": 60_000,
    "3": 180_000,
    "5": 300_000,
    "15": 900_000,
    "30": 1_800_000,
    "60": 3_600_000,
    "240": 14_400_000,
    "D": 86_400_000,
}


def closed_bars(bars: list[Bar], interval: str, now_ms: int) -> list[Bar]:
    if not bars:
        return []
    step = _INTERVAL_MS.get(interval, 3_600_000)
    if len(bars) == 1:
        return bars if bars[0].timestamp + step <= now_ms else []
    out = [b for b in bars if b.timestamp + step <= now_ms]
    return out if out else bars[:-1]


def _bars_as_dicts(bars: list[Bar]) -> list[dict]:
    return [{"t": b.timestamp, "h": b.high, "l": b.low, "c": b.close} for b in bars]


def pivot_highs(bars: list[Bar], wing: int = 3) -> list[dict]:
    """Локальные максимумы по high (wing соседей с каждой стороны)."""
    return [
        {"time": p["time"], "price": p["price"]}
        for p in pivot_highs_indexed(bars, wing)
    ]


def pivot_highs_indexed(bars: list[Bar], wing: int = 3) -> list[dict]:
    rows = _bars_as_dicts(bars)
    n = wing
    if n < 1 or len(rows) < n * 2 + 1:
        return []
    out: list[dict] = []
    for i in range(n, len(rows) - n):
        high = float(rows[i]["h"])
        left = [float(rows[j]["h"]) for j in range(i - n, i)]
        right = [float(rows[j]["h"]) for j in range(i + 1, i + n + 1)]
        if high > max(left) and high > max(right):
            out.append({"time": int(rows[i]["t"]), "price": high, "bar_index": i})
    return out


def pivot_highs_asymmetric_indexed(
    bars: list[Bar],
    left: int = 7,
    right: int = 2,
) -> list[dict]:
    """Локальный maximum: high строго выше high `left` свечей слева и `right` справа."""
    rows = _bars_as_dicts(bars)
    if left < 1 or right < 1 or len(rows) < left + right + 1:
        return []
    out: list[dict] = []
    for i in range(left, len(rows) - right):
        high = float(rows[i]["h"])
        left_highs = [float(rows[j]["h"]) for j in range(i - left, i)]
        right_highs = [float(rows[j]["h"]) for j in range(i + 1, i + right + 1)]
        if high > max(left_highs) and high > max(right_highs):
            out.append({"time": int(rows[i]["t"]), "price": high, "bar_index": i})
    return out


def pivot_highs_asymmetric(bars: list[Bar], left: int = 7, right: int = 2) -> list[dict]:
    return [
        {"time": p["time"], "price": p["price"]}
        for p in pivot_highs_asymmetric_indexed(bars, left, right)
    ]


def pivot_lows_asymmetric_indexed(
    bars: list[Bar],
    left: int = 7,
    right: int = 2,
) -> list[dict]:
    """Локальный minimum: low строго ниже low `left` свечей слева и `right` справа."""
    rows = _bars_as_dicts(bars)
    if left < 1 or right < 1 or len(rows) < left + right + 1:
        return []
    out: list[dict] = []
    for i in range(left, len(rows) - right):
        low = float(rows[i]["l"])
        left_lows = [float(rows[j]["l"]) for j in range(i - left, i)]
        right_lows = [float(rows[j]["l"]) for j in range(i + 1, i + right + 1)]
        if low < min(left_lows) and low < min(right_lows):
            out.append({"time": int(rows[i]["t"]), "price": low, "bar_index": i})
    return out


def pivot_lows_asymmetric(bars: list[Bar], left: int = 7, right: int = 2) -> list[dict]:
    return [
        {"time": p["time"], "price": p["price"]}
        for p in pivot_lows_asymmetric_indexed(bars, left, right)
    ]


def _pivot_price_equal(a: float, b: float) -> bool:
    return abs(float(a) - float(b)) <= 1e-12


def _peak_left_strength(
    rows: list[dict],
    i: int,
    left_min: int,
    left_max: int,
    *,
    skip_bar: int | None = None,
) -> int:
    high = float(rows[i]["h"])
    cap = min(left_max, i)
    for k in range(cap, left_min - 1, -1):
        left_highs = [
            float(rows[j]["h"])
            for j in range(i - k, i)
            if skip_bar is None or j != skip_bar
        ]
        if left_highs and high > max(left_highs):
            return k
    return 0


def _is_plateau_peak_second(rows: list[dict], i: int) -> bool:
    """Вторая свеча пары подряд с одинаковым high (не третья+ в плато)."""
    if i < 1:
        return False
    high = float(rows[i]["h"])
    if not _pivot_price_equal(high, rows[i - 1]["h"]):
        return False
    return i < 2 or not _pivot_price_equal(high, rows[i - 2]["h"])


def _trough_left_strength(
    rows: list[dict],
    i: int,
    left_min: int,
    left_max: int,
    *,
    skip_bar: int | None = None,
) -> int:
    low = float(rows[i]["l"])
    cap = min(left_max, i)
    for k in range(cap, left_min - 1, -1):
        left_lows = [
            float(rows[j]["l"])
            for j in range(i - k, i)
            if skip_bar is None or j != skip_bar
        ]
        if left_lows and low < min(left_lows):
            return k
    return 0


def _is_plateau_trough_second(rows: list[dict], i: int) -> bool:
    if i < 1:
        return False
    low = float(rows[i]["l"])
    if not _pivot_price_equal(low, rows[i - 1]["l"]):
        return False
    return i < 2 or not _pivot_price_equal(low, rows[i - 2]["l"])


def pivot_highs_floating_left_indexed(
    bars: list[Bar],
    left_min: int = 7,
    left_max: int = 20,
    right: int = 2,
) -> list[dict]:
    """High выше high `right` справа; слева — макс. K in [left_min..left_max], где high выше всех K свечей.

    Плато: две подряд свечи с одинаковым high — pivot на второй, если следующие `right` ниже;
    сосед слева с тем же high в окне L не учитывается.
    """
    rows = _bars_as_dicts(bars)
    if left_min < 1 or left_max < left_min or right < 1 or len(rows) < left_min + right + 1:
        return []
    out: list[dict] = []
    for i in range(left_min, len(rows) - right):
        high = float(rows[i]["h"])
        right_highs = [float(rows[j]["h"]) for j in range(i + 1, i + right + 1)]
        if high <= max(right_highs):
            continue
        left_strength = _peak_left_strength(rows, i, left_min, left_max)
        if left_strength < left_min and _is_plateau_peak_second(rows, i):
            left_strength = _peak_left_strength(rows, i, left_min, left_max, skip_bar=i - 1)
        if left_strength < left_min:
            continue
        out.append(
            {
                "time": int(rows[i]["t"]),
                "price": high,
                "bar_index": i,
                "left_strength": left_strength,
            }
        )
    return out


def pivot_highs_floating_left(
    bars: list[Bar],
    left_min: int = 7,
    left_max: int = 20,
    right: int = 2,
) -> list[dict]:
    return [
        {
            "time": p["time"],
            "price": p["price"],
            "left_strength": p.get("left_strength", left_min),
            "bar_index": int(p["bar_index"]),
        }
        for p in pivot_highs_floating_left_indexed(bars, left_min, left_max, right)
    ]


def _pivot_strength_rank(p: dict, kind: str) -> tuple[int, float]:
    """Сначала left_strength, затем экстремум цены (legacy rank)."""
    ls = int(p.get("left_strength") or 0)
    price = float(p["price"])
    if kind == "peak":
        return (ls, price)
    return (ls, -price)


def _pivot_extreme_gap_rank(p: dict, kind: str) -> tuple[float, int]:
    """В кластере (< min_gap): сначала экстремум цены, при равенстве — left_strength."""
    ls = int(p.get("left_strength") or 0)
    price = float(p["price"])
    if kind == "peak":
        return (price, ls)
    return (-price, ls)


def _filter_pivots_min_bar_gap_impl(
    pivots: list[dict], min_gap: int, *, kind: str
) -> tuple[list[dict], list[dict]]:
    """kept + pivot, вытеснённые в кластере (< min_gap) соседом с лучшим экстремумом."""
    if min_gap < 1 or not pivots:
        return list(pivots), []
    ordered = sorted(pivots, key=lambda p: int(p.get("bar_index", 0)))
    kept: list[dict] = []
    replaced: list[dict] = []
    for p in ordered:
        bi = int(p.get("bar_index", 0))
        if not kept:
            kept.append(p)
            continue
        last = kept[-1]
        if bi - int(last.get("bar_index", 0)) < min_gap:
            if _pivot_extreme_gap_rank(p, kind) > _pivot_extreme_gap_rank(last, kind):
                replaced.append(last)
                kept[-1] = p
        else:
            kept.append(p)
    return kept, replaced


def filter_pivots_min_bar_gap(pivots: list[dict], min_gap: int, *, kind: str) -> list[dict]:
    """Pivot одного типа не ближе min_gap свечей; в кластере — max high / min low, затем L."""
    kept, _ = _filter_pivots_min_bar_gap_impl(pivots, min_gap, kind=kind)
    return kept


def pivot_gap_replaced(pivots: list[dict], min_gap: int, *, kind: str) -> list[dict]:
    """В кластере проигравший pivot (заменён более сильным)."""
    _, replaced = _filter_pivots_min_bar_gap_impl(pivots, min_gap, kind=kind)
    return replaced


def filter_pivots_min_bar_gap_split(
    pivots: list[dict], min_gap: int, *, kind: str
) -> tuple[list[dict], list[dict]]:
    """Отфильтрованные pivot и вытесненные в кластере (< min_gap)."""
    return _filter_pivots_min_bar_gap_impl(pivots, min_gap, kind=kind)


def pivot_lows_floating_left_indexed(
    bars: list[Bar],
    left_min: int = 7,
    left_max: int = 20,
    right: int = 2,
) -> list[dict]:
    rows = _bars_as_dicts(bars)
    if left_min < 1 or left_max < left_min or right < 1 or len(rows) < left_min + right + 1:
        return []
    out: list[dict] = []
    for i in range(left_min, len(rows) - right):
        low = float(rows[i]["l"])
        right_lows = [float(rows[j]["l"]) for j in range(i + 1, i + right + 1)]
        if low >= min(right_lows):
            continue
        left_strength = _trough_left_strength(rows, i, left_min, left_max)
        if left_strength < left_min and _is_plateau_trough_second(rows, i):
            left_strength = _trough_left_strength(rows, i, left_min, left_max, skip_bar=i - 1)
        if left_strength < left_min:
            continue
        out.append(
            {
                "time": int(rows[i]["t"]),
                "price": low,
                "bar_index": i,
                "left_strength": left_strength,
            }
        )
    return out


def pivot_lows_floating_left(
    bars: list[Bar],
    left_min: int = 7,
    left_max: int = 20,
    right: int = 2,
) -> list[dict]:
    return [
        {
            "time": p["time"],
            "price": p["price"],
            "left_strength": p.get("left_strength", left_min),
            "bar_index": int(p["bar_index"]),
        }
        for p in pivot_lows_floating_left_indexed(bars, left_min, left_max, right)
    ]


def loose_pivot_highs_indexed(bars: list[Bar]) -> list[dict]:
    """Мягче: high не ниже соседей слева/справа (wing=1, допуск равенства)."""
    rows = _bars_as_dicts(bars)
    if len(rows) < 5:
        return []
    out: list[dict] = []
    for i in range(1, len(rows) - 1):
        high = float(rows[i]["h"])
        if high >= float(rows[i - 1]["h"]) and high >= float(rows[i + 1]["h"]):
            if out and out[-1]["bar_index"] == i - 1 and out[-1]["price"] == high:
                continue
            out.append({"time": int(rows[i]["t"]), "price": high, "bar_index": i})
    merged: list[dict] = []
    for p in out:
        if merged and p["bar_index"] - merged[-1]["bar_index"] <= 1:
            if p["price"] >= merged[-1]["price"]:
                merged[-1] = p
            continue
        merged.append(p)
    return merged


@dataclass(frozen=True)
class TwoPeakMatch:
    kind: str  # lower_high | double_top | marginal_hh
    interval: str
    first_price: float
    second_price: float
    bars_between: int
    first_time: int
    second_time: int


def _peak_pair_kind(first_price: float, second_price: float) -> str | None:
    if first_price <= 0:
        return None
    tol = config.X2_RETRACE_PEAK_EQUAL_TOLERANCE_PCT / 100.0
    max_above = config.X2_RETRACE_MAX_SECOND_PEAK_ABOVE_PCT / 100.0
    diff = (second_price - first_price) / first_price
    if diff > max_above:
        return None
    if abs(diff) <= tol:
        return "double_top"
    if second_price < first_price:
        return "lower_high"
    if diff <= max_above:
        return "marginal_hh"
    return None


def _peaks_for_segment(segment: list[Bar], wing: int) -> list[dict]:
    peaks = pivot_highs_indexed(segment, wing)
    if len(peaks) >= 2:
        return peaks
    loose = loose_pivot_highs_indexed(segment)
    return loose if len(loose) >= 2 else peaks


def _segment_for_peaks(bars: list[Bar], pump_start_ts: int, interval: str, now_ms: int) -> list[Bar]:
    closed = closed_bars(bars, interval, now_ms)
    lookback_ms = config.X2_RETRACE_LOOKBACK_DAYS * 24 * 3600 * 1000
    window_start = now_ms - lookback_ms
    start = min(pump_start_ts, window_start)
    return [b for b in closed if b.timestamp >= start]


def _match_from_peaks(
    peaks: list[dict],
    interval: str,
    min_between: int,
) -> TwoPeakMatch | None:
    best: TwoPeakMatch | None = None
    best_score = -1.0
    for a in range(len(peaks) - 1):
        for b in range(a + 1, len(peaks)):
            p1, p2 = peaks[a], peaks[b]
            between = int(p2["bar_index"]) - int(p1["bar_index"]) - 1
            if between < min_between:
                continue
            kind = _peak_pair_kind(float(p1["price"]), float(p2["price"]))
            if kind is None:
                continue
            score = float(p1["price"]) + float(p2["price"]) + between * 0.001
            if score >= best_score:
                best_score = score
                best = TwoPeakMatch(
                    kind=kind,
                    interval=interval,
                    first_price=float(p1["price"]),
                    second_price=float(p2["price"]),
                    bars_between=between,
                    first_time=int(p1["time"]),
                    second_time=int(p2["time"]),
                )
    return best


def find_two_peak_match(
    bars: list[Bar],
    pump_start_ts: int,
    interval: str,
    now_ms: int,
    wing: int | None = None,
) -> TwoPeakMatch | None:
    segment = _segment_for_peaks(bars, pump_start_ts, interval, now_ms)
    if len(segment) < config.X2_RETRACE_MIN_BARS:
        return None
    min_between = config.X2_RETRACE_MIN_BARS_BETWEEN_PEAKS
    wings = [wing if wing is not None else config.X2_RETRACE_PIVOT_WING]
    if wings[0] > 1:
        wings.append(1)
    for w in wings:
        peaks = _peaks_for_segment(segment, w)
        found = _match_from_peaks(peaks, interval, min_between)
        if found is not None:
            return found
    return None


def find_two_peak_htf(
    bars_1h: list[Bar],
    bars_4h: list[Bar],
    pump_start_ts: int,
    now_ms: int,
) -> TwoPeakMatch | None:
    for interval, bars in (("240", bars_4h), ("60", bars_1h)):
        match = find_two_peak_match(bars, pump_start_ts, interval, now_ms)
        if match is not None:
            return match
    return None


def lower_high_chain_count(bars: list[Bar], pump_start_ts: int, interval: str, now_ms: int, wing: int = 3) -> int:
    """Число понижающихся pivot-high после абсолютного максимума с начала пампа."""
    segment = [b for b in closed_bars(bars, interval, now_ms) if b.timestamp >= pump_start_ts]
    peaks = pivot_highs(segment, wing)
    if len(peaks) < 2:
        return 0
    anchor_i = max(range(len(peaks)), key=lambda i: peaks[i]["price"])
    prev = peaks[anchor_i]["price"]
    chain = 0
    for peak in peaks[anchor_i + 1 :]:
        if peak["price"] < prev:
            chain += 1
            prev = peak["price"]
    return chain


def absolute_high_since(bars: list[Bar], pump_start_ts: int, interval: str, now_ms: int) -> tuple[float, int] | None:
    segment = [b for b in closed_bars(bars, interval, now_ms) if b.timestamp >= pump_start_ts]
    if not segment:
        return None
    best = max(segment, key=lambda b: b.high)
    return best.high, best.timestamp
