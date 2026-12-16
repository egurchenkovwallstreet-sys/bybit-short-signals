"""Правила подписи этапа SL в таблице NW Bybit."""

from __future__ import annotations

import unittest
from unittest import mock

import config
from signal_engine.live.em6_bybit.stops import em6_bybit_stop_rule_text


class TestEm6BybitStopRule(unittest.TestCase):
    def setUp(self) -> None:
        self._nw = mock.patch.object(config, "em6_bybit_use_nw_smoother", return_value=True)
        self._nw.start()

    def tearDown(self) -> None:
        self._nw.stop()

    def test_hard_stop_stage(self) -> None:
        t = em6_bybit_stop_rule_text(
            gap_roe=0.0, max_roe=5.0, trailing_active=False
        )
        self.assertEqual(t, f"Hard SL −{config.em6_bybit_hard_stop_roe():.0f}%")

    def test_be_plus_stage(self) -> None:
        t = em6_bybit_stop_rule_text(
            gap_roe=0.0,
            max_roe=22.0,
            trailing_active=False,
            be_armed=True,
        )
        self.assertEqual(t, "SL +3%")

    def test_be_plus_stage_second_lock(self) -> None:
        t = em6_bybit_stop_rule_text(
            gap_roe=0.0,
            max_roe=30.0,
            trailing_active=False,
            be_armed=True,
        )
        self.assertEqual(t, "SL +10%")

    def test_between_be_and_trail_arm(self) -> None:
        t = em6_bybit_stop_rule_text(
            gap_roe=0.0,
            max_roe=12.0,
            trailing_active=False,
            be_armed=False,
        )
        self.assertEqual(t, f"Hard SL −{config.em6_bybit_hard_stop_roe():.0f}%")

    def test_trail_active(self) -> None:
        t = em6_bybit_stop_rule_text(
            gap_roe=15.0,
            max_roe=55.0,
            trailing_active=True,
        )
        self.assertEqual(t, "Трейл 15%")

    def test_trail_target_before_exchange_trail(self) -> None:
        t = em6_bybit_stop_rule_text(
            gap_roe=0.0,
            max_roe=70.0,
            trailing_active=False,
            be_armed=False,
        )
        self.assertEqual(t, "Трейл 15% (цель)")

    def test_trail_stoch(self) -> None:
        t = em6_bybit_stop_rule_text(
            gap_roe=10.0,
            max_roe=55.0,
            trailing_active=True,
            stoch_trail_armed=True,
        )
        self.assertEqual(t, "Трейл 10%")


if __name__ == "__main__":
    unittest.main()