"""1h extreme trend lines — two highs / two lows, frozen batches."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.h1_extreme_trend_lines import (
    MIN_BARS_BETWEEN_EXTREMES,
    append_batch,
    build_batch_from_1h_candles,
)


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

    def test_build_batch_picks_two_extremes(self) -> None:
        candles = self._candles(50)
        now_ms = candles[-1]["timestamp"] + 3_600_000
        batch = build_batch_from_1h_candles(candles, now_ms=now_ms)
        self.assertIsNotNone(batch)
        assert batch is not None
        self.assertEqual(batch["window_hours"], 48)
        hl = batch["high_line"]
        ll = batch["low_line"]
        self.assertNotEqual(hl["t1_ms"], hl["t2_ms"])
        self.assertGreater(hl["p1"], 0)
        self.assertGreater(ll["p1"], 0)

    def test_highs_skip_neighbors_require_gap(self) -> None:
        candles = self._candles(50)
        candles[6]["high"] = candles[5]["high"] + 1
        now_ms = candles[-1]["timestamp"] + 3_600_000
        batch = build_batch_from_1h_candles(candles, now_ms=now_ms)
        self.assertIsNotNone(batch)
        assert batch is not None
        hl = batch["high_line"]
        idx = {c["timestamp"]: i for i, c in enumerate(candles)}
        i1 = idx[hl["t1_ms"]]
        i2 = idx[hl["t2_ms"]]
        gap = abs(i2 - i1) - 1
        self.assertGreaterEqual(gap, MIN_BARS_BETWEEN_EXTREMES)

    def test_append_batch_dedup(self) -> None:
        b = {"batch_ms": 123, "high_line": {}, "low_line": {}}
        self.assertEqual(len(append_batch([], b)), 1)
        self.assertEqual(len(append_batch([b], b)), 1)


if __name__ == "__main__":
    unittest.main()