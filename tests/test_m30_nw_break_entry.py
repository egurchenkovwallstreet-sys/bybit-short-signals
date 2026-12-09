from __future__ import annotations

import unittest

import numpy as np

from signal_engine.live.em6_bybit.m30_nw_break_entry import (
    m30_nw_break_side_at_bar,
    m30_nw_position_side_at_bar,
)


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

    def test_break_allowed_without_required_side_filter(self) -> None:
        closes = [102.0, 101.5, 98.0]
        out = np.array([100.0, 100.0, 100.0], dtype=float)
        brk = m30_nw_break_side_at_bar(closes, out, 2)
        self.assertEqual(brk, "short")
        required_watch_side = "long"
        self.assertIsNotNone(brk)
        self.assertNotEqual(brk, required_watch_side)

    def test_position_short_above_nw(self) -> None:
        n = 80
        closes = [100.0] * (n - 1) + [105.0]
        with unittest.mock.patch(
            "signal_engine.live.em6_bybit.m30_nw_break_entry.config"
        ) as mock_cfg:
            mock_cfg.em6_bybit_nw_smoother_min_bars.return_value = 20
            mock_cfg.em6_bybit_nw_bandwidth.return_value = 8.0
            mock_cfg.em6_bybit_nw_window.return_value = 100
            mock_cfg.em6_bybit_nw_entry_repaint.return_value = True
            side, meta = m30_nw_position_side_at_bar(closes, len(closes) - 1)
        self.assertEqual(side, "short")
        self.assertGreater(float(meta["m30_nw_stretch_pct"]), 0)


if __name__ == "__main__":
    unittest.main()