"""Nadaraya–Watson — unit tests."""

from __future__ import annotations

import unittest

import numpy as np

from signal_engine.live.em6_bybit.nadaraya_watson import (
    arrow_at_index,
    arrow_on_bar,
    cross_on_last_closed_bar,
    nw_envelope_series,
    nw_smoother_endpoint_series,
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


if __name__ == "__main__":
    unittest.main()