"""EMA6 Bybit: журнал не расходится с биржей (managed open id)."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.strategy import Em6BybitStrategy


class TestEm6BybitExchangeTruth(unittest.TestCase):
    def test_exchange_sync_is_managed(self) -> None:
        ex_ms = 1_700_000_000_000
        self.assertTrue(
            Em6BybitStrategy._is_bot_managed_open(
                "exchange_sync",
                bot_opened_ms=ex_ms,
                exchange_opened_ms=ex_ms,
            )
        )

    def test_e6b_still_managed(self) -> None:
        self.assertTrue(
            Em6BybitStrategy._is_bot_managed_open("e6b-abc", bot_opened_ms=0)
        )


if __name__ == "__main__":
    unittest.main()