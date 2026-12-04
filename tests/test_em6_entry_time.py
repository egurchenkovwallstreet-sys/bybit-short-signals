from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.entry_time import display_entry_ms_for_open


class TestEm6EntryTime(unittest.TestCase):
    def test_journal_wins_over_stale_exchange(self) -> None:
        ex = 1_760_000_000_000
        eng = {"opened_at": 1_796_382_360_000, "entry_json": {}}
        self.assertEqual(display_entry_ms_for_open(ex, eng), 1_796_382_360_000)

    def test_entry_fill_ms_priority(self) -> None:
        eng = {
            "opened_at": 100,
            "entry_json": {"entry_fill_ms": 1_796_382_360_000},
        }
        self.assertEqual(display_entry_ms_for_open(1, eng), 1_796_382_360_000)


if __name__ == "__main__":
    unittest.main()