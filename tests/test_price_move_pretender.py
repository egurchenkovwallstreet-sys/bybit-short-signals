from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from signal_engine.live.em6_bybit.price_move_pretender import price_move_side


class TestPriceMovePretender(unittest.TestCase):
    @patch("signal_engine.live.em6_bybit.price_move_pretender.config")
    def test_long_move(self, mock_cfg: MagicMock) -> None:
        mock_cfg.em6_bybit_entry_interval.return_value = "15"
        mock_cfg.em6_bybit_nb1_price_move_lookback_hours.return_value = 6.0
        mock_cfg.em6_bybit_nb1_price_move_min_pct.return_value = 2.0
        closes = [100.0] * 24 + [103.0]
        side, meta = price_move_side(closes, len(closes) - 1, interval="15")
        self.assertEqual(side, "long")
        self.assertGreaterEqual(meta["price_move_pct"], 2.0)

    @patch("signal_engine.live.em6_bybit.price_move_pretender.config")
    def test_short_move(self, mock_cfg: MagicMock) -> None:
        mock_cfg.em6_bybit_entry_interval.return_value = "15"
        mock_cfg.em6_bybit_nb1_price_move_lookback_hours.return_value = 6.0
        mock_cfg.em6_bybit_nb1_price_move_min_pct.return_value = 2.0
        closes = [100.0] * 24 + [97.0]
        side, meta = price_move_side(closes, len(closes) - 1, interval="15")
        self.assertEqual(side, "short")
        self.assertLessEqual(meta["price_move_pct"], -2.0)

    @patch("signal_engine.live.em6_bybit.price_move_pretender.config")
    def test_small_move_rejected(self, mock_cfg: MagicMock) -> None:
        mock_cfg.em6_bybit_entry_interval.return_value = "15"
        mock_cfg.em6_bybit_nb1_price_move_lookback_hours.return_value = 6.0
        mock_cfg.em6_bybit_nb1_price_move_min_pct.return_value = 2.0
        closes = [100.0] * 24 + [101.0]
        side, meta = price_move_side(closes, len(closes) - 1, interval="15")
        self.assertIsNone(side)
        self.assertEqual(meta["nb1_reason"], "price_move_flat")


if __name__ == "__main__":
    unittest.main()