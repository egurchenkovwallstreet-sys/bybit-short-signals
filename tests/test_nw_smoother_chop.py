from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from signal_engine.live.em6_bybit.nw_smoother_chop import (
    count_nw_smoother_price_crosses,
    nb1_nw_chop_blocked,
)


class TestNwSmootherChop(unittest.TestCase):
    @patch("signal_engine.live.em6_bybit.nw_smoother_chop.config")
    @patch("signal_engine.live.em6_bybit.nw_smoother_chop.nw_smoother_line")
    def test_counts_sign_changes(self, mock_line: MagicMock, mock_cfg: MagicMock) -> None:
        mock_cfg.em6_bybit_entry_interval.return_value = "15"
        mock_cfg.em6_bybit_nb1_nw_cross_lookback_hours.return_value = 12.0
        mock_cfg.em6_bybit_nb1_nw_cross_max_count.return_value = 5
        mock_cfg.em6_bybit_nw_smoother_min_bars.return_value = 10
        mock_cfg.em6_bybit_nw_bandwidth.return_value = 9.0
        mock_cfg.em6_bybit_nw_window.return_value = 500
        mock_cfg.em6_bybit_nw_entry_repaint.return_value = False

        n = 60
        closes = [101.0 if i % 2 == 0 else 99.0 for i in range(n)]
        out = np.array([100.0] * n, dtype=float)
        mock_line.return_value = out

        count, meta = count_nw_smoother_price_crosses(closes, n - 1, interval="15")
        self.assertIsNotNone(count)
        self.assertGreater(count or 0, 0)
        self.assertIn("nw_cross_count", meta)

    @patch("signal_engine.live.em6_bybit.nw_smoother_chop.count_nw_smoother_price_crosses")
    @patch("signal_engine.live.em6_bybit.nw_smoother_chop.config")
    def test_blocked_when_over_max(self, mock_cfg: MagicMock, mock_count: MagicMock) -> None:
        mock_cfg.em6_bybit_nb1_nw_cross_max_count.return_value = 4
        mock_count.return_value = (5, {"nw_cross_count": 5})
        blocked, meta = nb1_nw_chop_blocked([100.0] * 100, 99, interval="15")
        self.assertTrue(blocked)
        self.assertEqual(meta.get("nb1_reason"), "nw_chop")

    @patch("signal_engine.live.em6_bybit.nw_smoother_chop.count_nw_smoother_price_crosses")
    @patch("signal_engine.live.em6_bybit.nw_smoother_chop.config")
    def test_ok_at_max_crosses(self, mock_cfg: MagicMock, mock_count: MagicMock) -> None:
        mock_cfg.em6_bybit_nb1_nw_cross_max_count.return_value = 4
        mock_count.return_value = (4, {"nw_cross_count": 4})
        blocked, _ = nb1_nw_chop_blocked([100.0] * 100, 99, interval="15")
        self.assertFalse(blocked)

    @patch("signal_engine.live.em6_bybit.nw_smoother_chop.config")
    @patch("signal_engine.live.em6_bybit.nw_smoother_chop.nw_smoother_line")
    def test_excludes_signal_cross_from_count(
        self, mock_line: MagicMock, mock_cfg: MagicMock
    ) -> None:
        mock_cfg.em6_bybit_entry_interval.return_value = "15"
        mock_cfg.em6_bybit_nb1_nw_cross_lookback_hours.return_value = 6.0
        mock_cfg.em6_bybit_nb1_nw_cross_max_count.return_value = 2
        mock_cfg.em6_bybit_nw_smoother_min_bars.return_value = 2
        mock_cfg.em6_bybit_nw_bandwidth.return_value = 9.0
        mock_cfg.em6_bybit_nw_window.return_value = 500
        mock_cfg.em6_bybit_nw_entry_repaint.return_value = False

        # NW flat 100; oscillate 99/101 → crosses at each flip; end above (short signal)
        n = 30
        closes = [99.0, 101.0, 99.0, 101.0, 99.0, 101.0, 99.0, 101.0]
        closes = (closes * (n // len(closes) + 1))[:n]
        closes[-1] = 101.0
        out = np.array([100.0] * n, dtype=float)
        mock_line.return_value = out

        count, meta = count_nw_smoother_price_crosses(
            closes, n - 1, interval="15", side="short"
        )
        self.assertIsNotNone(count)
        self.assertGreater(meta.get("nw_cross_total", 0), meta.get("nw_cross_count", 0))
        blocked, _ = nb1_nw_chop_blocked(
            closes, n - 1, interval="15", side="short"
        )
        self.assertEqual(blocked, (count or 0) > 2)


if __name__ == "__main__":
    unittest.main()