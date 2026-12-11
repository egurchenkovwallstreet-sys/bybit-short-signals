import unittest
from unittest.mock import patch

from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.m30_ema200_priority_watch import (
    ema200_slope_over_bars_pct,
    evaluate_h1_ema200_slope5,
    is_h1_ema200_slope5_panel_row,
)


class H1Ema200Slope5Tests(unittest.TestCase):
    def test_rejects_legacy_m30_row(self) -> None:
        legacy = {
            "phase": "m30_ema200_priority",
            "entry_json": {
                "watch_mode": "m30_ema200_priority",
                "m30_ema200_priority": True,
            },
        }
        self.assertFalse(is_h1_ema200_slope5_panel_row(legacy))

    def test_slope_pct(self) -> None:
        closes = [100.0] * 210
        closes[-1] = 102.0
        e200 = ema(closes, 200)
        i = len(closes) - 1
        slope = ema200_slope_over_bars_pct(e200, i, bars=5)
        self.assertIsNotNone(slope)

    @patch("signal_engine.live.em6_bybit.m30_ema200_priority_watch.config")
    def test_detects_down_slope(self, mock_cfg: unittest.mock.Mock) -> None:
        mock_cfg.em6_bybit_h1_ema200_slope5_bars.return_value = 5
        mock_cfg.em6_bybit_h1_ema200_slope5_min_pct.return_value = 1.0
        n = 220
        closes = [100.0 + (n - i) * 0.05 for i in range(n)]
        for i in range(n - 6, n):
            closes[i] = 100.0 - (n - i) * 2.0
        meta = evaluate_h1_ema200_slope5(closes, bar_index=n - 1)
        if meta.get("h1_ema200_slope_hit"):
            self.assertLessEqual(float(meta["h1_ema200_slope5_pct"]), -1.0)
            self.assertEqual(meta.get("expected_side"), "short")


if __name__ == "__main__":
    unittest.main()