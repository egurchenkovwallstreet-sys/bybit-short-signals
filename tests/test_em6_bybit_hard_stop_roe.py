"""Hard SL −30% ROE от фактической маржи (не фиктивное плечо из конфига)."""

from __future__ import annotations

import unittest

import config
from signal_engine.live.em6_bybit.stops import hard_stop_price
from signal_engine.paper.position import roe_pct


class TestEm6HardStopRoe(unittest.TestCase):
    def test_hard_stop_uses_position_margin_not_config_lev(self) -> None:
        entry = 0.01168
        qty = 42800.0
        margin = 100.7
        lev_exchange = 5
        stop = hard_stop_price(
            "short",
            entry,
            margin,
            qty,
            stop_roe=30.0,
            leverage=lev_exchange,
        )
        gross_roe = roe_pct(entry, stop, lev_exchange)
        self.assertAlmostEqual(gross_roe, -30.0, delta=1.2)

    def test_wrong_margin_gives_wrong_stop(self) -> None:
        """Старая ошибка: margin=notional/10 при 5× на бирже."""
        entry = 0.01168
        qty = 42800.0
        margin_wrong = qty * entry / int(config.em6_bybit_leverage())
        stop_wrong = hard_stop_price(
            "short", entry, margin_wrong, qty, stop_roe=30.0, leverage=10
        )
        margin_real = 100.7
        stop_ok = hard_stop_price(
            "short", entry, margin_real, qty, stop_roe=30.0, leverage=5
        )
        self.assertGreater(stop_ok, stop_wrong)


if __name__ == "__main__":
    unittest.main()