from __future__ import annotations

import unittest
from unittest.mock import patch

from signal_engine.live.em6_bybit.m15_volume_stair_watch import m15_volume_stair_at_bar


class TestM15VolumeStair(unittest.TestCase):
    @patch("signal_engine.live.em6_bybit.m15_volume_stair_watch.config")
    def test_four_bar_long_chain(self, mock_cfg) -> None:
        mock_cfg.em6_bybit_m15_volume_stair_min_bars.return_value = 4
        mock_cfg.em6_bybit_m15_volume_stair_step_pct.return_value = 10.0
        opens = [100.0, 101.0, 102.0, 103.0, 104.0, 105.0]
        closes = [101.0, 102.0, 103.0, 104.0, 105.0, 106.0]
        volumes = [100.0, 111.0, 123.0, 136.0, 150.0, 165.0]
        side, meta = m15_volume_stair_at_bar(opens, closes, volumes, 5)
        self.assertEqual(side, "long")
        self.assertGreaterEqual(meta.get("vol_stair_bars"), 4)
        self.assertEqual(meta.get("vol_stair_reason"), "ok")

    @patch("signal_engine.live.em6_bybit.m15_volume_stair_watch.config")
    def test_volume_step_too_small(self, mock_cfg) -> None:
        mock_cfg.em6_bybit_m15_volume_stair_min_bars.return_value = 4
        mock_cfg.em6_bybit_m15_volume_stair_step_pct.return_value = 10.0
        opens = [10.0] * 6
        closes = [11.0] * 6
        volumes = [100.0, 105.0, 110.0, 115.0, 120.0, 125.0]
        side, meta = m15_volume_stair_at_bar(opens, closes, volumes, 5)
        self.assertIsNone(side)
        self.assertEqual(meta.get("vol_stair_reason"), "chain_too_short")

    @patch("signal_engine.live.em6_bybit.m15_volume_stair_watch.config")
    def test_mixed_direction_breaks(self, mock_cfg) -> None:
        mock_cfg.em6_bybit_m15_volume_stair_min_bars.return_value = 4
        mock_cfg.em6_bybit_m15_volume_stair_step_pct.return_value = 10.0
        opens = [10.0, 10.0, 10.0, 10.0, 10.0, 12.0]
        closes = [11.0, 11.0, 11.0, 11.0, 11.0, 9.0]
        volumes = [100.0, 120.0, 140.0, 160.0, 180.0, 200.0]
        side, _ = m15_volume_stair_at_bar(opens, closes, volumes, 5)
        self.assertIsNone(side)


if __name__ == "__main__":
    unittest.main()