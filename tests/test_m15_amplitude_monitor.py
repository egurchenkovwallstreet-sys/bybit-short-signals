from __future__ import annotations

import unittest
from unittest.mock import patch

from signal_engine.live.em6_bybit.m15_amplitude_monitor import (
    amplitude_price_move_side,
    bar_body_pct,
    m15_amplitude_regime_at_bar,
)


class TestM15AmplitudeMonitor(unittest.TestCase):
    def test_body_pct_ignores_wicks(self) -> None:
        # длинные тени, узкое тело
        b = bar_body_pct(100.0, 100.5, 110.0, 90.0)
        self.assertAlmostEqual(b, 0.5 / 100.0 * 100.0, places=2)

    @patch("signal_engine.live.em6_bybit.m15_amplitude_monitor.config")
    def test_expand_requires_body_and_volume(self, mock_cfg) -> None:
        mock_cfg.em6_bybit_flat_lookback_bars.return_value = 4
        mock_cfg.em6_bybit_flat_lookback_hours.return_value = 1.0
        mock_cfg.em6_bybit_m15_amplitude_expand_ratio.return_value = 1.25
        mock_cfg.em6_bybit_m15_amplitude_contract_ratio.return_value = 0.80
        # prev: малые тела, vol 100; cur: тела ×2, vol ×2
        opens = [10.0] * 8
        closes_prev = [10.2, 10.2, 10.2, 10.2, 10.4, 10.4, 10.4, 10.4]
        highs = [11.0] * 8
        lows = [9.0] * 8
        volumes = [25.0, 25.0, 25.0, 25.0, 50.0, 50.0, 50.0, 50.0]
        closes = closes_prev
        regime, meta = m15_amplitude_regime_at_bar(
            opens, highs, lows, closes, volumes, 7, interval="15"
        )
        self.assertEqual(regime, "expand")
        self.assertGreaterEqual(meta["amp_body_ratio"], 1.25)
        self.assertGreaterEqual(meta["amp_vol_ratio"], 1.25)

    @patch("signal_engine.live.em6_bybit.m15_amplitude_monitor.config")
    def test_no_expand_if_only_volume_up(self, mock_cfg) -> None:
        mock_cfg.em6_bybit_flat_lookback_bars.return_value = 4
        mock_cfg.em6_bybit_flat_lookback_hours.return_value = 1.0
        mock_cfg.em6_bybit_m15_amplitude_expand_ratio.return_value = 1.25
        mock_cfg.em6_bybit_m15_amplitude_contract_ratio.return_value = 0.80
        opens = [10.0] * 8
        closes = [10.2] * 8
        highs = [11.0] * 8
        lows = [9.0] * 8
        volumes = [25.0, 25.0, 25.0, 25.0, 80.0, 80.0, 80.0, 80.0]
        regime, meta = m15_amplitude_regime_at_bar(
            opens, highs, lows, closes, volumes, 7, interval="15"
        )
        self.assertIsNone(regime)
        self.assertEqual(meta.get("amp_reason"), "vol_only_expand")

    @patch("signal_engine.live.em6_bybit.m15_amplitude_monitor.config")
    def test_contract_body_and_volume(self, mock_cfg) -> None:
        mock_cfg.em6_bybit_flat_lookback_bars.return_value = 4
        mock_cfg.em6_bybit_flat_lookback_hours.return_value = 1.0
        mock_cfg.em6_bybit_m15_amplitude_expand_ratio.return_value = 1.25
        mock_cfg.em6_bybit_m15_amplitude_contract_ratio.return_value = 0.80
        opens = [10.0] * 8
        closes = [
            10.8,
            10.8,
            10.8,
            10.8,
            10.1,
            10.1,
            10.1,
            10.1,
        ]
        highs = [11.0] * 8
        lows = [9.0] * 8
        volumes = [100.0, 100.0, 100.0, 100.0, 50.0, 50.0, 50.0, 50.0]
        regime, meta = m15_amplitude_regime_at_bar(
            opens, highs, lows, closes, volumes, 7, interval="15"
        )
        self.assertEqual(regime, "contract")
        self.assertLessEqual(meta["amp_body_ratio"], 0.80)
        self.assertLessEqual(meta["amp_vol_ratio"], 0.80)


    @patch("signal_engine.live.em6_bybit.m15_amplitude_monitor.config")
    def test_price_move_long_threshold(self, mock_cfg) -> None:
        mock_cfg.em6_bybit_m15_amplitude_move_lookback_hours.return_value = 10.0
        mock_cfg.em6_bybit_m15_amplitude_move_min_pct.return_value = 15.0
        mock_cfg.em6_bybit_m15_amplitude_move_lookback_bars.return_value = 4
        closes = [100.0, 100.0, 100.0, 100.0, 116.0]
        side, meta = amplitude_price_move_side(closes, 4, interval="15")
        self.assertEqual(side, "long")
        self.assertGreaterEqual(meta["amp_move_pct"], 15.0)


if __name__ == "__main__":
    unittest.main()