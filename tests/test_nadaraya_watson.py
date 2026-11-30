"""Nadaraya–Watson Envelope (endpoint) — unit tests."""

from __future__ import annotations

import unittest

import numpy as np

from signal_engine.live.em6_bybit.nadaraya_watson import (
    cross_on_last_closed_bar,
    nw_envelope_series,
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

    def test_no_cross_flat(self) -> None:
        n = 1100
        closes = [100.0] * n
        stamps = [i * 3_600_000 for i in range(n)]
        snap, side, kind = cross_on_last_closed_bar(closes, stamps, h=8.0, mult=3.0, window=500)
        self.assertIsNotNone(snap)
        self.assertIsNone(side)
        self.assertIsNone(kind)


if __name__ == "__main__":
    unittest.main()