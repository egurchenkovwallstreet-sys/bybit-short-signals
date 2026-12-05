"""1h extreme trend lines — swing highs/lows, segment between two points."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.h1_extreme_trend_lines import (
    LINE_ALGO,
    MIN_CANDLES_BETWEEN_EXTREMES,
    WINDOW_BARS,
    append_batch,
    build_batch_from_1h_candles,
    pick_two_trend_extremes,
)
from signal_engine.state import Bar


class TestH1ExtremeTrendLines(unittest.TestCase):
    def _candles(self, n: int, *, base: float = 100.0) -> list[dict]:
        out = []
        t0 = 1_700_000_000_000
        for i in range(n):
            h = base + i * 0.1
            if i == 5:
                h = base + 50
            if i == 20:
                h = base + 40
            lo = base + i * 0.05
            if i == 8:
                lo = base - 30
            if i == 25:
                lo = base - 20
            ts = t0 + i * 3_600_000
            out.append(
                {
                    "timestamp": ts,
                    "open": base,
                    "high": h,
                    "low": lo,
                    "close": base + i * 0.08,
                }
            )
        return out

    def test_build_batch_swing_algo(self) -> None:
        candles = self._candles(90)
        now_ms = candles[-1]["timestamp"] + 3_600_000
        batch = build_batch_from_1h_candles(candles, now_ms=now_ms)
        self.assertIsNotNone(batch)
        assert batch is not None
        self.assertEqual(batch["window_bars"], WINDOW_BARS)
        self.assertEqual(batch["line_algo"], LINE_ALGO)
        hl = batch["high_line"]
        ll = batch["low_line"]
        self.assertNotEqual(hl["t1_ms"], hl["t2_ms"])
        self.assertGreater(hl["p1"], 0)
        self.assertGreater(ll["p1"], 0)
        self.assertIn("window_start_ms", batch)
        self.assertGreater(max(hl["p1"], hl["p2"]), min(hl["p1"], hl["p2"]))

    def test_skips_adjacent_highs(self) -> None:
        bars = []
        t0 = 1_700_000_000_000
        for i in range(48):
            hi = 100.0
            lo = 99.0
            if i in (10, 11):
                hi = 200.0
            elif i == 30:
                hi = 180.0
            bars.append(Bar(t0 + i * 3_600_000, 100.0, hi, lo, 100.0, 0.0))
        pair = pick_two_trend_extremes(bars, high=True)
        self.assertIsNotNone(pair)
        assert pair is not None
        ts = sorted(b.timestamp for b in pair)
        gap_candles = (ts[1] - ts[0]) // 3_600_000 - 1
        self.assertGreaterEqual(gap_candles, MIN_CANDLES_BETWEEN_EXTREMES)
        highs = sorted((pair[0].high, pair[1].high), reverse=True)
        self.assertEqual(highs[0], 200.0)
        self.assertEqual(highs[1], 180.0)

    def test_swing_ignores_isolated_wick(self) -> None:
        """Глубокий one-bar low без swing — не должен тянуть линию с левого края."""
        bars = []
        t0 = 1_700_000_000_000
        for i in range(40):
            hi = 110.0
            lo = 100.0
            if i in (1, 3):
                lo = 49.0
            if i == 2:
                lo = 50.0
            if i == 22:
                lo = 94.0
            if i == 35:
                lo = 93.0
            bars.append(Bar(t0 + i * 3_600_000, 105.0, hi, lo, 105.0, 0.0))
        pair = pick_two_trend_extremes(bars, high=False)
        self.assertIsNotNone(pair)
        assert pair is not None
        lows = sorted(b.low for b in pair)
        self.assertAlmostEqual(lows[0], 93.0, places=2)
        self.assertAlmostEqual(lows[1], 94.0, places=2)

    def test_append_batch_dedup(self) -> None:
        b = {"batch_ms": 123, "high_line": {}, "low_line": {}}
        self.assertEqual(len(append_batch([], b)), 1)
        self.assertEqual(len(append_batch([b], b)), 1)


if __name__ == "__main__":
    unittest.main()