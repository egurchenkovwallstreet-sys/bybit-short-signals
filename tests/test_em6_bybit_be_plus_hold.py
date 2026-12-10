"""BE+ hold zone: no exchange trailing between BE+ arm and trail arm ROE."""

from __future__ import annotations

import unittest
from unittest import mock

import config
from signal_engine.live.em6_bybit.strategy import Em6BybitStrategy, LiveOpen


class TestEm6BePlusHoldZone(unittest.TestCase):
    def setUp(self) -> None:
        self._nw = mock.patch.object(config, "em6_bybit_use_nw_smoother", return_value=True)
        self._nw.start()

    def tearDown(self) -> None:
        self._nw.stop()

    def _live(self) -> LiveOpen:
        return LiveOpen(
            id=1,
            symbol="BTRUSDT",
            side="long",
            entry_price=0.045,
            qty=1000.0,
            margin=50.0,
            leverage=10,
            stop_price=0.046,
            best_price=0.046,
            worst_price=0.044,
            opened_at=0,
            be_plus_armed=True,
            be_plus_stop_price=0.046,
        )

    def test_hold_zone_when_be_armed_below_trail_arm(self) -> None:
        live = self._live()
        self.assertTrue(Em6BybitStrategy._nw_in_be_plus_hold_zone(live, 35.0))
        self.assertFalse(
            Em6BybitStrategy._nw_in_be_plus_hold_zone(
                live, config.em6_bybit_smoother_trail_arm_roe()
            )
        )

    def test_trailing_redirected_to_fixed_sl_in_hold_zone(self) -> None:
        strat = Em6BybitStrategy.__new__(Em6BybitStrategy)
        strat.broker = mock.MagicMock()
        strat.broker.set_stop_loss.return_value = {
            "retCode": 0,
            "exchange_confirmed": True,
        }
        live = self._live()
        strat._set_exchange_trailing(live, 0.046, 10.0, max_roe=35.0)
        strat.broker.set_stop_loss.assert_called_once()
        strat.broker.set_trailing_stop_roe.assert_not_called()

    def test_long_sl_weaker_than_floor(self) -> None:
        strat = Em6BybitStrategy.__new__(Em6BybitStrategy)
        live = self._live()
        floor = 0.046032
        self.assertTrue(
            strat._exchange_sl_weaker_than_be_plus_floor(live, 0.046, floor, 1e-9)
        )
        self.assertFalse(
            strat._exchange_sl_weaker_than_be_plus_floor(live, 0.04604, floor, 1e-9)
        )


if __name__ == "__main__":
    unittest.main()