"""НВ2: лимит отрыва close 4h от EMA200 на вход."""
from __future__ import annotations

import unittest
from unittest import mock

import config
from signal_engine.live.em6_bybit.nb2_entry import (
    nv2_htf_ema200_stretch_blocks_entry,
    nv2_htf_stretch_in_trade_dir_pct,
)


class TestNv2Ema200Stretch(unittest.TestCase):
    def setUp(self) -> None:
        mock.patch.object(
            config, "em6_nb2_max_ema200_4h_stretch_pct", return_value=20.0
        ).start()

    def tearDown(self) -> None:
        mock.patch.stopall()

    def test_long_blocks_over_20(self) -> None:
        self.assertFalse(
            nv2_htf_ema200_stretch_blocks_entry(side="long", dist_pct=19.9)
        )
        self.assertTrue(
            nv2_htf_ema200_stretch_blocks_entry(side="long", dist_pct=20.1)
        )

    def test_short_blocks_deep_below(self) -> None:
        self.assertEqual(nv2_htf_stretch_in_trade_dir_pct(side="short", dist_pct=-15), 15)
        self.assertTrue(
            nv2_htf_ema200_stretch_blocks_entry(side="short", dist_pct=-25.0)
        )


if __name__ == "__main__":
    unittest.main()