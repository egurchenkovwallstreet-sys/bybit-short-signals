"""Unified watch delegates without duplicate universe."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from signal_engine.live.em6_bybit.unified_watch import UnifiedWatchScanResult


class TestUnifiedWatch(unittest.TestCase):
    @patch("signal_engine.live.em6_bybit.unified_watch.watch_universe_symbols")
    @patch("signal_engine.live.em6_bybit.unified_watch.config")
    def test_empty_universe(self, mock_cfg: MagicMock, mock_syms: MagicMock) -> None:
        mock_cfg.em6_bybit_nw_universe_top.return_value = 500
        mock_cfg.em6_bybit_entry_interval.return_value = "15"
        mock_cfg.em6_bybit_entry_arrow_interval.return_value = "5"
        mock_cfg.em6_bybit_htf_interval.return_value = "240"
        mock_cfg.em6_bybit_watch_min_turnover_usdt.return_value = 1_000_000
        mock_cfg.em6_nb3_enabled.return_value = True
        mock_cfg.em6_nb3_stoch_long_max.return_value = 20.0
        mock_cfg.em6_nb3_stoch_short_min.return_value = 80.0
        mock_cfg.em6_bybit_nw_kline_limit.return_value = 200
        mock_cfg.em6_bybit_nb1_price_move_lookback_hours.return_value = 6.0
        mock_cfg.em6_bybit_nb1_price_move_min_pct.return_value = 2.0
        mock_cfg.em6_bybit_stoch_k_len.return_value = 14
        mock_cfg.em6_bybit_watch_enrich_research.return_value = False
        mock_syms.return_value = []

        from signal_engine.live.em6_bybit.unified_watch import scan_unified_watch_universe

        res = scan_unified_watch_universe(MagicMock(), now_ms=1_700_000_000_000)
        self.assertIsInstance(res, UnifiedWatchScanResult)
        self.assertEqual(res.nb1_watch, [])
        self.assertEqual(res.nb3_watch, [])


if __name__ == "__main__":
    unittest.main()