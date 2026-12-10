from __future__ import annotations

import unittest
from unittest.mock import patch

from signal_engine.live.em6_bybit.m15_amplitude_monitor import (
    m15_amplitude_regime_at_bar,
)


class TestM15AmplitudeMonitor(unittest.TestCase):
    @patch("signal_engine.live.em6_bybit.m15_amplitude_monitor.config")
    def test_expand_when_current_range_wider(self, mock_cfg) -> None:
        mock_cfg.em6_bybit_flat_lookback_bars.return_value = 4
        mock_cfg.em6_bybit_flat_lookback_hours.return_value = 1.0
        mock_cfg.em6_bybit_m15_amplitude_expand_ratio.return_value = 1.25
        mock_cfg.em6_bybit_m15_amplitude_contract_ratio.return_value = 0.80
        # prev window bars 0-3: range ~2%; cur window bars 4-7: range ~5%
        highs = [101.0, 101.5, 102.0, 101.0, 105.0, 106.0, 107.0, 104.0]
        lows = [99.0, 99.5, 100.0, 99.0, 100.0, 100.5, 101.0, 99.5]
        closes = [100.0] * 8
        regime, meta = m15_amplitude_regime_at_bar(highs, lows, closes, 7)
        self.assertEqual(regime, "expand")
        self.assertGreaterEqual(meta["amp_ratio"], 1.25)

    @patch("signal_engine.live.em6_bybit.m15_amplitude_monitor.config")
    def test_contract_when_current_range_narrower(self, mock_cfg) -> None:
        mock_cfg.em6_bybit_flat_lookback_bars.return_value = 4
        mock_cfg.em6_bybit_flat_lookback_hours.return_value = 1.0
        mock_cfg.em6_bybit_m15_amplitude_expand_ratio.return_value = 1.25
        mock_cfg.em6_bybit_m15_amplitude_contract_ratio.return_value = 0.80
        highs = [105.0, 106.0, 107.0, 104.0, 101.0, 101.2, 101.1, 100.9]
        lows = [100.0, 100.5, 101.0, 99.5, 99.8, 99.9, 99.85, 99.7]
        closes = [102.0] * 8
        regime, meta = m15_amplitude_regime_at_bar(highs, lows, closes, 7)
        self.assertEqual(regime, "contract")
        self.assertLessEqual(meta["amp_ratio"], 0.80)

    @patch("signal_engine.live.em6_bybit.m15_amplitude_monitor.config")
    def test_neutral_between_thresholds(self, mock_cfg) -> None:
        mock_cfg.em6_bybit_flat_lookback_bars.return_value = 4
        mock_cfg.em6_bybit_flat_lookback_hours.return_value = 1.0
        mock_cfg.em6_bybit_m15_amplitude_expand_ratio.return_value = 1.25
        mock_cfg.em6_bybit_m15_amplitude_contract_ratio.return_value = 0.80
        highs = [101.0, 101.5, 102.0, 101.0, 101.2, 101.4, 101.1, 101.3]
        lows = [99.0, 99.5, 100.0, 99.0, 99.1, 99.3, 99.0, 99.2]
        closes = [100.0] * 8
        regime, meta = m15_amplitude_regime_at_bar(highs, lows, closes, 7)
        self.assertIsNone(regime)
        self.assertEqual(meta.get("amp_reason"), "neutral")


if __name__ == "__main__":
    unittest.main()