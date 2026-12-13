"""BE+ stop price and exchange clamp (NW Bybit)."""

from __future__ import annotations

import unittest
from unittest import mock

import config
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.stops import em6_bybit_be_plus_stop_price
from signal_engine.paper.position import long_roe_pct, roe_pct


class TestEm6BePlusStop(unittest.TestCase):
    def setUp(self) -> None:
        self._nw = mock.patch.object(config, "em6_bybit_use_nw_smoother", return_value=True)
        self._nw.start()

    def tearDown(self) -> None:
        self._nw.stop()

    def test_be_plus_net_roe_default_ten(self) -> None:
        self.assertAlmostEqual(config.em6_bybit_be_plus_net_roe(), 10.0)

    def test_be_plus_stop_uses_actual_qty_leverage(self) -> None:
        entry = 1.0
        margin = 50.0
        qty = 480.0
        lev = int(round(qty * entry / margin))
        fee = qty * entry * config.PAPER_FEE_RATE_TAKER
        short_px = em6_bybit_be_plus_stop_price(
            "short",
            entry,
            margin,
            qty=qty,
            leverage=lev,
            entry_fee=fee,
            net_roe=2.0,
        )
        gross = roe_pct(entry, short_px, lev)
        self.assertGreater(gross, 1.5)

    def test_be_plus_long_clamp_not_weakened(self) -> None:
        broker = Em6BybitBroker.__new__(Em6BybitBroker)

        def fake_instrument(_sym: str) -> tuple[float, float]:
            return 0.0001, 0.0001

        broker._instrument = fake_instrument  # type: ignore[method-assign]
        entry = 1.0
        floor = 1.002
        mark = 1.0015
        out = broker.clamp_stop_for_exchange(
            "BTCUSDT",
            "long",
            floor,
            mark,
            entry_price=entry,
        )
        self.assertGreaterEqual(out, floor - 1e-12)

    def test_short_be_plus_tp_not_clamped_to_mark(self) -> None:
        broker = Em6BybitBroker.__new__(Em6BybitBroker)

        def fake_instrument(_sym: str) -> tuple[float, float]:
            return 0.0001, 0.0001

        broker._instrument = fake_instrument  # type: ignore[method-assign]
        mark = 0.234
        floor = 0.238228
        out = broker.clamp_take_profit_for_exchange(
            "MNTUSDT", "short", floor, mark
        )
        self.assertAlmostEqual(out, floor, places=4)

    def test_short_tp_below_mark_unchanged(self) -> None:
        broker = Em6BybitBroker.__new__(Em6BybitBroker)

        def fake_instrument(_sym: str) -> tuple[float, float]:
            return 0.0001, 0.0001

        broker._instrument = fake_instrument  # type: ignore[method-assign]
        mark = 0.24
        tp = 0.235
        out = broker.clamp_take_profit_for_exchange("MNTUSDT", "short", tp, mark)
        self.assertLessEqual(out, mark)


if __name__ == "__main__":
    unittest.main()