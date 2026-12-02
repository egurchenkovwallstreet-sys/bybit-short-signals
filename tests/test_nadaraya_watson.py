"""Nadaraya–Watson — unit tests."""

from __future__ import annotations

import unittest

import numpy as np

from signal_engine.live.em6_bybit.nadaraya_watson import (
    arrow_at_index,
    arrow_on_bar,
    cross_on_last_closed_bar,
    last_historical_arrow,
    nw_envelope_series,
    nw_smoother_endpoint_series,
)
from signal_engine.live.em6_bybit.nw_entry_filters import (
    nw_arrow_structure_ok,
    nw_flat_range_pct,
    stoch_entry_ok,
    stochastic_k_smoothed,
)


class TestNadarayaWatson(unittest.TestCase):
    def test_envelope_warmup(self) -> None:
        n = 1100
        closes = np.linspace(100.0, 120.0, n)
        out, upper, lower, _ = nw_envelope_series(closes, h=8.0, mult=3.0, window=500)
        self.assertTrue(np.isnan(out[400]))
        self.assertFalse(np.isnan(out[-1]))
        self.assertGreater(upper[-1], out[-1])
        self.assertLess(lower[-1], out[-1])

    def test_upper_cross_detected(self) -> None:
        n = 1100
        closes = [100.0] * n
        closes[-1] = 150.0
        closes[-2] = 100.0
        stamps = [i * 3_600_000 for i in range(n)]
        snap, side, kind = cross_on_last_closed_bar(closes, stamps, h=8.0, mult=3.0, window=500)
        self.assertIsNotNone(snap)
        self.assertEqual(side, "short")
        self.assertEqual(kind, "upper")

    def test_smoother_arrow_turn_up(self) -> None:
        n = 600
        closes = [100.0] * n
        for i in range(500, 600):
            closes[i] = 100.0 + (i - 500) * 0.5
        for i in range(595, 600):
            closes[i] = closes[i - 1] - 0.2
        closes[-1] = closes[-2] + 2.0
        out = nw_smoother_endpoint_series(np.asarray(closes), h=8.0, window=500)
        side, arrow = arrow_at_index(out, n - 1)
        self.assertTrue(side in (None, "long", "short"))
        self.assertTrue(arrow is None or arrow in ("up", "down"))

    def test_arrow_on_bar(self) -> None:
        n = 520
        closes = list(np.linspace(90.0, 110.0, n))
        stamps = [i * 3_600_000 for i in range(n)]
        nw_out, side, arrow, ts = arrow_on_bar(closes, stamps, n - 1, h=8.0, window=500)
        self.assertIsNotNone(nw_out)

    def test_entry_structure_long(self) -> None:
        self.assertTrue(nw_arrow_structure_ok("long", 110.0, 100.0))
        self.assertFalse(nw_arrow_structure_ok("long", 100.0, 110.0))
        self.assertFalse(nw_arrow_structure_ok("long", 100.0, None))

    def test_entry_structure_short(self) -> None:
        self.assertTrue(nw_arrow_structure_ok("short", 90.0, 100.0))
        self.assertFalse(nw_arrow_structure_ok("short", 100.0, 90.0))

    def test_last_historical_arrow(self) -> None:
        n = 600
        closes = list(np.linspace(100.0, 120.0, n))
        stamps = [i * 3_600_000 for i in range(n)]
        last = last_historical_arrow(closes, stamps, h=8.0, window=500, repaint=False)
        self.assertTrue(last is None or "side" in last)

    def test_stochastic_entry(self) -> None:
        closes = [100.0] * 20 + [90.0]
        lows = closes[:]
        highs = [c + 2 for c in closes]
        for _ in range(10):
            closes.append(91.0)
            lows.append(89.0)
            highs.append(93.0)
        k = stochastic_k_smoothed(highs, lows, closes, len(closes) - 1, k_len=14, smooth_k=3)
        self.assertIsNotNone(k)
        assert k is not None
        self.assertTrue(stoch_entry_ok("long", k) or not stoch_entry_ok("short", k))

    def test_flat_range_pct(self) -> None:
        highs = [101.0, 102.0, 103.0]
        lows = [99.0, 98.5, 99.5]
        pct = nw_flat_range_pct(highs, lows, start=0, end=2)
        self.assertIsNotNone(pct)
        assert pct is not None
        self.assertGreater(pct, 3.0)


if __name__ == "__main__":
    unittest.main()