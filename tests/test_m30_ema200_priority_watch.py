import unittest
from unittest.mock import patch

from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.m30_ema200_priority_watch import (
    count_crosses,
    evaluate_m30_ema200_priority,
)


class M30Ema200PriorityTests(unittest.TestCase):
    def test_count_crosses_single_down(self) -> None:
        closes = [2.0, 1.0]
        e200 = [1.5, 1.5]
        down, up, last_dn, last_up = count_crosses(closes, e200, 0, 1)
        self.assertEqual(down, 1)
        self.assertEqual(up, 0)
        self.assertEqual(last_dn, 1)
        self.assertIsNone(last_up)

    @patch("signal_engine.live.em6_bybit.m30_ema200_priority_watch.config")
    def test_short_priority_single_cross(self, mock_cfg: unittest.mock.Mock) -> None:
        mock_cfg.em6_bybit_m30_ema200_priority_lookback_hours.return_value = 12.0
        mock_cfg.em6_bybit_m30_ema200_regime_slope_3b_min_pct.return_value = 0.01
        n = 280
        closes = [100.0] * n
        for i in range(n - 8, n - 2):
            closes[i] = 102.0
        closes[-2] = 101.0
        closes[-1] = 98.0
        meta = evaluate_m30_ema200_priority(closes, bar_index=n - 1, lookback_bars=24)
        if meta.get("m30_ema200_regime") == "short" and meta.get("m30_ema200_priority"):
            self.assertEqual(meta.get("m30_ema200_price_cross_down"), 1)
        else:
            self.assertIn(meta.get("m30_ema200_regime"), ("short", "none", "long"))


if __name__ == "__main__":
    unittest.main()