"""Обязательный nb1_entry_audit в entry_json журнала."""
from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.entry_snapshot import (
    journal_has_required_nb1_snapshot,
)


class TestJournalNb1Snapshot(unittest.TestCase):
    def test_rejects_empty(self) -> None:
        self.assertFalse(journal_has_required_nb1_snapshot(None))
        self.assertFalse(journal_has_required_nb1_snapshot({}))
        self.assertFalse(journal_has_required_nb1_snapshot({"signal_bar_ts": 1}))
        self.assertFalse(
            journal_has_required_nb1_snapshot({"nb1_entry_audit": {"schema": 3}})
        )

    def test_accepts_audit_and_bar(self) -> None:
        self.assertTrue(
            journal_has_required_nb1_snapshot(
                {
                    "signal_bar_ts": 1700000000000,
                    "nb1_entry_audit": {"schema": 3, "captured_ms": 1},
                }
            )
        )


if __name__ == "__main__":
    unittest.main()