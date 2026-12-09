from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from signal_engine.live.em6_bybit.m30_ema200_pretender import m30_ema200_slope_side


class TestM30Ema200Pretender(unittest.TestCase):
    @patch("signal_engine.live.em6_bybit.m30_ema200_pretender.config")
    def test_long_slope(self, mock_cfg: MagicMock) -> None:
        mock_cfg.em6_bybit_m30_ema200_slope_lookback_bars.return_value = 10
        mock_cfg.em6_bybit_m30_ema200_slope_min_pct.return_value = 20.0
        base = [100.0] * 210
        ramp = [100.0 + (j + 1) * 40.0 for j in range(45)]
        closes = base + ramp
        side, meta = m30_ema200_slope_side(closes)
        self.assertEqual(side, "long")
        self.assertEqual(meta["m30_ema200_slope_trend"], "up")
        self.assertGreaterEqual(meta["m30_ema200_slope_pct"], 20.0)

    @patch("signal_engine.live.em6_bybit.m30_ema200_pretender.config")
    def test_short_slope(self, mock_cfg: MagicMock) -> None:
        mock_cfg.em6_bybit_m30_ema200_slope_lookback_bars.return_value = 10
        mock_cfg.em6_bybit_m30_ema200_slope_min_pct.return_value = 20.0
        base = [400.0] * 210
        ramp = [400.0 - (j + 1) * 35.0 for j in range(45)]
        closes = base + ramp
        side, meta = m30_ema200_slope_side(closes)
        self.assertEqual(side, "short")
        self.assertLessEqual(meta["m30_ema200_slope_pct"], -20.0)

    def test_flat_rejected(self) -> None:
        closes = [100.0] * 220
        side, meta = m30_ema200_slope_side(closes)
        self.assertIsNone(side)
        self.assertEqual(meta["nb1_reason"], "m30_ema200_slope_flat")


if __name__ == "__main__":
    unittest.main()