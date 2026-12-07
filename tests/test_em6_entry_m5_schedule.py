"""NW smoother: entry scan after M3/M5 close (+ settle)."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from signal_engine.live.em6_bybit.em6_scan_schedule import (
    entry_arrow_bar_open_ms,
    smoother_entry_arrow_bar_open_ms,
    smoother_entry_scan_due,
)


class TestEm6EntryArrowSchedule(unittest.TestCase):
    def _ms(self, hour: int, minute: int, second: int = 0) -> int:
        dt = datetime(2026, 3, 20, hour, minute, second, tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)

    def test_m3_too_soon_after_close_returns_none(self) -> None:
        self.assertIsNone(smoother_entry_arrow_bar_open_ms(self._ms(10, 0, 0)))

    def test_m3_after_settle_returns_last_closed_open_ms(self) -> None:
        t = self._ms(10, 0, 3)
        bar_open = smoother_entry_arrow_bar_open_ms(t)
        self.assertEqual(bar_open, self._ms(9, 57, 0))

    def test_m5_after_settle(self) -> None:
        self.assertEqual(
            entry_arrow_bar_open_ms(self._ms(10, 5, 3), "5"),
            self._ms(10, 0, 0),
        )

    def test_scan_due_on_m3_or_m5(self) -> None:
        last: dict[str, int] = {}
        due, slot = smoother_entry_scan_due(self._ms(10, 0, 3), last)
        self.assertTrue(due)
        self.assertIn("3:", slot)
        last = {
            "3": self._ms(9, 57, 0),
            "5": self._ms(9, 55, 0),
        }
        due2, _ = smoother_entry_scan_due(self._ms(10, 0, 3), last)
        self.assertFalse(due2)
        due3, slot3 = smoother_entry_scan_due(self._ms(10, 5, 3), last)
        self.assertTrue(due3)
        self.assertIn("5:", slot3)


if __name__ == "__main__":
    unittest.main()