"""NW smoother: entry scan after M15 close (+ settle)."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from signal_engine.live.em6_bybit.em6_scan_schedule import (
    entry_arrow_bar_open_ms,
    smoother_entry_arrow_bar_open_ms,
    smoother_entry_scan_due,
    smoother_entry_scans_due,
)


class TestEm6EntryArrowSchedule(unittest.TestCase):
    def _ms(self, hour: int, minute: int, second: int = 0) -> int:
        dt = datetime(2026, 3, 20, hour, minute, second, tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)

    def test_m15_too_soon_after_close_returns_none(self) -> None:
        self.assertIsNone(smoother_entry_arrow_bar_open_ms(self._ms(10, 15, 5)))

    def test_m15_after_settle_returns_last_closed_open_ms(self) -> None:
        t = self._ms(10, 15, 12)
        bar_open = smoother_entry_arrow_bar_open_ms(t)
        self.assertEqual(bar_open, self._ms(10, 0, 0))

    def test_m15_after_settle(self) -> None:
        self.assertEqual(
            entry_arrow_bar_open_ms(self._ms(10, 15, 12), "15"),
            self._ms(10, 0, 0),
        )

    def test_scan_due_on_m15_only(self) -> None:
        last: dict[str, int] = {}
        due_list = smoother_entry_scans_due(self._ms(10, 15, 12), last)
        self.assertEqual([iv for iv, _ in due_list], ["15"])
        last = {"15": self._ms(10, 0, 0)}
        self.assertEqual(smoother_entry_scans_due(self._ms(10, 15, 12), last), [])
        due15 = smoother_entry_scans_due(self._ms(10, 30, 12), last)
        self.assertEqual([iv for iv, _ in due15], ["15"])
        ok, slot = smoother_entry_scan_due(self._ms(10, 30, 12), last)
        self.assertTrue(ok)
        self.assertIn("15:", slot)


if __name__ == "__main__":
    unittest.main()