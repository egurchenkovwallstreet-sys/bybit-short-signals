"""Пауза входа после убытка по −30% ROE (hard stop)."""

from __future__ import annotations

import unittest
from unittest import mock

import config
from signal_engine.live.em6_bybit.strategy import Em6BybitStrategy, LiveOpen


class TestEm6HardStopCooldown(unittest.TestCase):
    def setUp(self) -> None:
        self._nw = mock.patch.object(config, "em6_bybit_use_nw_smoother", return_value=True)
        self._nw.start()

    def tearDown(self) -> None:
        self._nw.stop()

    def test_hard_stop_loss_detected(self) -> None:
        strat = Em6BybitStrategy.__new__(Em6BybitStrategy)
        live = LiveOpen(
            id=1,
            symbol="BTVUSDT",
            side="long",
            entry_price=1.0,
            qty=500.0,
            margin=50.0,
            leverage=10,
            stop_price=0.9,
            best_price=1.003,
            worst_price=0.97,
            opened_at=0,
        )
        row = {"max_roe": 3.0, "min_roe": -28.0}
        self.assertTrue(
            strat._is_hard_stop_loss_close(
                live, row, pnl=-12.0, roe_val=-24.0, margin=50.0
            )
        )
        self.assertFalse(
            strat._is_hard_stop_loss_close(
                None,
                {"max_roe": 12.0, "min_roe": -28.0},
                pnl=-12.0,
                roe_val=-24.0,
                margin=50.0,
            )
        )

    def test_reentry_blocked_for_30_min(self) -> None:
        strat = Em6BybitStrategy.__new__(Em6BybitStrategy)
        strat._watch = {}
        strat._hard_stop_reentry_until = {}
        now = 1_000_000
        with mock.patch.object(
            config, "em6_bybit_initial_stop_cooldown_ms", return_value=30 * 60 * 1000
        ):
            strat._apply_hard_stop_reentry_cooldown("BTVUSDT", now, "long")
        self.assertTrue(strat._hard_stop_reentry_blocked("BTVUSDT", now + 1))
        self.assertFalse(
            strat._hard_stop_reentry_blocked("BTVUSDT", now + 30 * 60 * 1000 + 1)
        )


if __name__ == "__main__":
    unittest.main()