"""EMA6 Bybit: подтверждение SL/трейла на бирже после set_trading_stop."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.broker import (
    Em6BybitBroker,
    api_response_ok,
    stop_command_ok,
    trail_command_ok,
)


class TestEm6BybitStopConfirm(unittest.TestCase):
    def test_api_response_ok(self) -> None:
        self.assertTrue(api_response_ok({"retCode": 0}))
        self.assertTrue(api_response_ok({"retCode": "0"}))
        self.assertTrue(api_response_ok({}))
        self.assertFalse(api_response_ok({"retCode": 10001}))
        self.assertFalse(api_response_ok(None))

    def test_stop_command_ok_requires_confirm(self) -> None:
        self.assertFalse(stop_command_ok({"retCode": 0}))
        self.assertTrue(
            stop_command_ok({"retCode": 0, "exchange_confirmed": True})
        )
        self.assertFalse(
            stop_command_ok({"retCode": 0, "exchange_confirmed": False})
        )
        self.assertFalse(
            stop_command_ok({"retCode": 1, "exchange_confirmed": True})
        )

    def test_trail_command_ok_requires_trailing_on_exchange(self) -> None:
        base = {"retCode": 0, "exchange_confirmed": True}
        self.assertFalse(trail_command_ok(base))
        self.assertFalse(
            trail_command_ok(
                {**base, "position_confirm": {"trailing_stop": 0, "stop_loss": 1.0}}
            )
        )
        self.assertTrue(
            trail_command_ok(
                {**base, "position_confirm": {"trailing_stop": 0.05}}
            )
        )

    def test_price_on_tick(self) -> None:
        tick = 0.0001
        self.assertTrue(Em6BybitBroker._price_on_tick(1.0, 1.00005, tick))
        self.assertFalse(Em6BybitBroker._price_on_tick(1.0, 1.001, tick))


if __name__ == "__main__":
    unittest.main()