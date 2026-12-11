import unittest
from unittest.mock import patch

from signal_engine.live.em6_bybit.m30_ema20_entry_veto import ema20_veto_blocked


class M30Ema20EntryVetoTests(unittest.TestCase):
    @patch("signal_engine.live.em6_bybit.m30_ema20_entry_veto.config")
    def test_short_blocks_when_close_at_or_above_ema20(self, mock_cfg):
        mock_cfg.em6_bybit_nb1_m30_ema20_veto_enabled.return_value = True
        closes = [100.0] * 19 + [105.0]
        blocked, meta = ema20_veto_blocked("short", closes)
        self.assertTrue(blocked)
        self.assertFalse(meta["m30_ema20_veto_pass"])
        self.assertEqual(meta["nb1_reason"], "m30_ema20_veto")

        closes2 = [100.0] * 19 + [99.0]
        blocked2, meta2 = ema20_veto_blocked("short", closes2)
        self.assertFalse(blocked2)
        self.assertTrue(meta2["m30_ema20_veto_pass"])

    @patch("signal_engine.live.em6_bybit.m30_ema20_entry_veto.config")
    def test_long_blocks_when_close_at_or_below_ema20(self, mock_cfg):
        mock_cfg.em6_bybit_nb1_m30_ema20_veto_enabled.return_value = True
        closes = [100.0] * 19 + [95.0]
        blocked, meta = ema20_veto_blocked("long", closes)
        self.assertTrue(blocked)
        self.assertFalse(meta["m30_ema20_veto_pass"])

        closes2 = [100.0] * 19 + [101.0]
        blocked2, meta2 = ema20_veto_blocked("long", closes2)
        self.assertFalse(blocked2)
        self.assertTrue(meta2["m30_ema20_veto_pass"])

    @patch("signal_engine.live.em6_bybit.m30_ema20_entry_veto.config")
    def test_disabled_never_blocks(self, mock_cfg):
        mock_cfg.em6_bybit_nb1_m30_ema20_veto_enabled.return_value = False
        closes = [100.0] * 19 + [200.0]
        blocked, meta = ema20_veto_blocked("short", closes)
        self.assertFalse(blocked)
        self.assertTrue(meta["m30_ema20_veto_pass"])


if __name__ == "__main__":
    unittest.main()