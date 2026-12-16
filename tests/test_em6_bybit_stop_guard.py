from __future__ import annotations

import unittest
from unittest import mock

import config
from signal_engine.live.em6_bybit.stop_guard import (
    exchange_stop_guard_violation,
    nw_stop_guard_expectation,
)


class TestStopGuard(unittest.TestCase):
    def setUp(self) -> None:
        self._nw = mock.patch.object(config, "em6_bybit_use_nw_smoother", return_value=True)
        self._nw.start()

    def tearDown(self) -> None:
        self._nw.stop()

    def test_pre_be_requires_hard_sl(self) -> None:
        exp = nw_stop_guard_expectation(
            side="short",
            entry=0.25,
            margin=50.0,
            qty=2000.0,
            leverage=10,
            max_roe=5.0,
            be_plus_armed=False,
            be_plus_stop_price=0.0,
        )
        self.assertEqual(exp.mode, "hard_sl")
        self.assertFalse(exp.allow_trailing)
        ok, reason = exchange_stop_guard_violation(
            side="short",
            entry=0.25,
            margin=50.0,
            qty=2000.0,
            leverage=10,
            max_roe=5.0,
            be_plus_armed=False,
            be_plus_stop_price=0.0,
            exchange_pos={"stop_loss": 0, "trailing_stop": 0},
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "no_exchange_stop")

    def test_trail_forbidden_when_be_plus_hold(self) -> None:
        floor = 0.24
        ok, reason = exchange_stop_guard_violation(
            side="short",
            entry=0.25,
            margin=50.0,
            qty=2000.0,
            leverage=10,
            max_roe=30.0,
            be_plus_armed=True,
            be_plus_stop_price=floor,
            exchange_pos={"stop_loss": floor, "trailing_stop": 0.01},
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "trail_forbidden_in_phase")

    def test_sl_weaker_than_hard_cap(self) -> None:
        exp = nw_stop_guard_expectation(
            side="short",
            entry=0.25,
            margin=50.0,
            qty=2000.0,
            leverage=10,
            max_roe=5.0,
            be_plus_armed=False,
            be_plus_stop_price=0.0,
        )
        ok, reason = exchange_stop_guard_violation(
            side="short",
            entry=0.25,
            margin=50.0,
            qty=2000.0,
            leverage=10,
            max_roe=5.0,
            be_plus_armed=False,
            be_plus_stop_price=0.0,
            exchange_pos={
                "stop_loss": exp.hard_cap_price * 1.02,
                "trailing_stop": 0,
            },
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "sl_weaker_than_hard_cap")

    def test_short_be_plus_expects_sl_at_floor(self) -> None:
        floor = 0.24
        exp = nw_stop_guard_expectation(
            side="short",
            entry=0.25,
            margin=50.0,
            qty=2000.0,
            leverage=10,
            max_roe=30.0,
            be_plus_armed=True,
            be_plus_stop_price=floor,
        )
        self.assertAlmostEqual(exp.fixed_sl_price, floor)
        ok, reason = exchange_stop_guard_violation(
            side="short",
            entry=0.25,
            margin=50.0,
            qty=2000.0,
            leverage=10,
            max_roe=30.0,
            be_plus_armed=True,
            be_plus_stop_price=floor,
            exchange_pos={
                "stop_loss": exp.hard_cap_price,
                "take_profit": 0,
                "trailing_stop": 0,
            },
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "sl_weaker_than_be_plus")

    def test_be_plus_not_armed_after_peak(self) -> None:
        exp = nw_stop_guard_expectation(
            side="short",
            entry=0.25,
            margin=50.0,
            qty=2000.0,
            leverage=10,
            max_roe=30.0,
            be_plus_armed=False,
            be_plus_stop_price=0.0,
        )
        ok, reason = exchange_stop_guard_violation(
            side="short",
            entry=0.25,
            margin=50.0,
            qty=2000.0,
            leverage=10,
            max_roe=30.0,
            be_plus_armed=False,
            be_plus_stop_price=0.0,
            exchange_pos={
                "stop_loss": exp.hard_cap_price,
                "trailing_stop": 0,
            },
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "be_plus_not_armed")


if __name__ == "__main__":
    unittest.main()