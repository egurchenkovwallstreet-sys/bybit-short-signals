"""NW smoother: entry scan triggered right after each entry_arrow bar close (default M5)."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from signal_engine.live.em6_bybit.em6_scan_schedule import smoother_entry_arrow_bar_open_ms


class TestEm6EntryArrowSchedule(unittest.TestCase):
    def _ms(self, hour: int, minute: int, second: int = 0) -> int:
        dt = datetime(2026, 3, 20, hour, minute, second, tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)

    def test_too_soon_after_close_returns_none(self) -> None:
        # 10:00:01 — бар 09:55–10:00 только что закрылся (M5)
        self.assertIsNone(smoother_entry_arrow_bar_open_ms(self._ms(10, 0, 1)))

    def test_after_settle_returns_last_closed_open_ms(self) -> None:
        t = self._ms(10, 0, 3)
        bar_open = smoother_entry_arrow_bar_open_ms(t)
        self.assertEqual(bar_open, self._ms(9, 55, 0))

    def test_mid_bar_same_key(self) -> None:
        a = smoother_entry_arrow_bar_open_ms(self._ms(10, 2, 0))
        b = smoother_entry_arrow_bar_open_ms(self._ms(10, 2, 30))
        self.assertEqual(a, self._ms(9, 55, 0))
        self.assertEqual(b, a)

    def test_next_bar_boundary(self) -> None:
        self.assertEqual(
            smoother_entry_arrow_bar_open_ms(self._ms(10, 5, 3)),
            self._ms(10, 0, 0),
        )


if __name__ == "__main__":
    unittest.main()