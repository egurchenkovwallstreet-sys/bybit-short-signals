"""pick_open_entry_fill_ms: последний вход бота / биржи."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.entry_time import pick_open_entry_fill_ms


class TestPickOpenEntryFill(unittest.TestCase):
    def test_freshest_fill_wins_over_stale_journal(self) -> None:
        t = pick_open_entry_fill_ms(
            journal_fill_ms=1_760_000_000_000,
            link_fill_ms=1_764_800_000_000,
            exchange_fill_ms=1_764_100_000_000,
            bot_managed=True,
        )
        self.assertEqual(t, 1_764_800_000_000)

    def test_exchange_newer_than_journal(self) -> None:
        t = pick_open_entry_fill_ms(
            journal_fill_ms=1_760_000_000_000,
            link_fill_ms=0,
            exchange_fill_ms=1_764_000_000_000,
            bot_managed=False,
        )
        self.assertEqual(t, 1_764_000_000_000)


if __name__ == "__main__":
    unittest.main()