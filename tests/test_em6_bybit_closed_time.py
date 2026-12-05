"""Время закрытия: updatedTime с Bybit, не createdTime."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.broker import Em6BybitBroker


class TestEm6BybitClosedTime(unittest.TestCase):
    def test_parse_uses_updated_time_as_close(self) -> None:
        broker = Em6BybitBroker.__new__(Em6BybitBroker)
        raw = {
            "symbol": "BTCUSDT",
            "side": "Sell",
            "avgEntryPrice": "100",
            "avgExitPrice": "99",
            "closedPnl": "1",
            "qty": "0.1",
            "leverage": "10",
            "createdTime": "1700000000000",
            "updatedTime": "1700003600000",
        }
        row = broker._parse_closed_pnl_row(raw)
        self.assertEqual(row["closed_at"], 1700003600000)
        self.assertEqual(row["side"], "long")

    def test_parse_buy_close_is_short_position(self) -> None:
        broker = Em6BybitBroker.__new__(Em6BybitBroker)
        raw = {
            "symbol": "IRYSUSDT",
            "side": "Buy",
            "avgEntryPrice": "0.01",
            "avgExitPrice": "0.0101",
            "closedPnl": "-0.5",
            "qty": "50000",
            "leverage": "10",
            "updatedTime": "1700003600000",
        }
        row = broker._parse_closed_pnl_row(raw)
        self.assertEqual(row["side"], "short")

    def test_event_ms_helper(self) -> None:
        self.assertEqual(
            Em6BybitBroker._closed_pnl_event_ms(
                {"createdTime": 100, "updatedTime": 200}
            ),
            200,
        )


if __name__ == "__main__":
    unittest.main()