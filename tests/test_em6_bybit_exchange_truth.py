"""EMA6 Bybit: журнал не расходится с биржей (managed open id)."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.strategy import Em6BybitStrategy


class TestEm6BybitExchangeTruth(unittest.TestCase):
    def test_exchange_sync_managed_for_stops(self) -> None:
        self.assertTrue(
            Em6BybitStrategy._is_bot_managed_open(
                "exchange_sync",
                bot_opened_ms=1_700_000_000_000,
                exchange_opened_ms=1_700_000_000_000,
            )
        )

    def test_e6b_still_managed(self) -> None:
        self.assertTrue(
            Em6BybitStrategy._is_bot_managed_open("e6b-abc", bot_opened_ms=0)
        )

    def test_opened_at_row_prefers_journal_not_exchange(self) -> None:
        ex = 1_700_000_000_000
        bot = ex + 12 * 3_600_000
        oid = "exchange_sync"
        oa, ox = Em6BybitStrategy._opened_at_for_row(
            exchange_ms=ex, bot_ms=bot, entry_order_id=oid
        )
        self.assertEqual(oa, bot)
        self.assertEqual(ox, ex)


    def test_display_trail_ignores_stale_lock_without_exchange_trail(self) -> None:
        from signal_engine.live.em6_bybit.stops import em6_bybit_display_trail_fields

        pos = {
            "mark_price": 1.0,
            "trailing_stop": 0.0,
        }
        fields = em6_bybit_display_trail_fields(
            pos, max_roe=2.0, locked_trail_gap_roe=50.0
        )
        self.assertAlmostEqual(fields["trail_roe_pct"], 0.0)


if __name__ == "__main__":
    unittest.main()