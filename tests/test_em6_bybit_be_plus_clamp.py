"""BE+ clamp: пол +1% net не ослабляется при откате (шорт)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from signal_engine.live.em6_bybit.broker import Em6BybitBroker


class TestBePlusClamp(unittest.TestCase):
    def test_short_profit_lock_not_loosened_at_pullback(self) -> None:
        b = Em6BybitBroker()
        entry = 0.09514
        floor = 0.09494032
        with patch.object(b, "_instrument", return_value=(0.0001, 0.00001)):
            at_pullback = b.clamp_stop_for_exchange(
                "TAUSDT",
                "short",
                floor,
                0.095,
                entry_price=entry,
            )
            self.assertAlmostEqual(at_pullback, floor, places=5)
            in_profit = b.clamp_stop_for_exchange(
                "TAUSDT",
                "short",
                floor,
                0.090,
                entry_price=entry,
            )
            self.assertAlmostEqual(in_profit, floor, places=5)

    def test_long_profit_lock_not_loosened(self) -> None:
        b = Em6BybitBroker()
        entry = 100.0
        floor = 100.11
        with patch.object(b, "_instrument", return_value=(0.01, 0.01)):
            at_pullback = b.clamp_stop_for_exchange(
                "BTCUSDT",
                "long",
                floor,
                100.05,
                entry_price=entry,
            )
            self.assertAlmostEqual(at_pullback, floor, places=2)


if __name__ == "__main__":
    unittest.main()