from __future__ import annotations

import unittest

import numpy as np

from signal_engine.live.em6_bybit.m30_nw_break_entry import m30_nw_break_side_at_bar


class TestM30NwBreakEntry(unittest.TestCase):
    def test_short_break(self) -> None:
        closes = [102.0, 101.5, 98.0]
        out = np.array([100.0, 100.0, 100.0], dtype=float)
        self.assertEqual(m30_nw_break_side_at_bar(closes, out, 2), "short")

    def test_long_break(self) -> None:
        closes = [98.0, 98.5, 102.0]
        out = np.array([100.0, 100.0, 100.0], dtype=float)
        self.assertEqual(m30_nw_break_side_at_bar(closes, out, 2), "long")

    def test_no_break_same_side(self) -> None:
        closes = [102.0, 103.0, 104.0]
        out = np.array([100.0, 100.0, 100.0], dtype=float)
        self.assertIsNone(m30_nw_break_side_at_bar(closes, out, 2))


if __name__ == "__main__":
    unittest.main()