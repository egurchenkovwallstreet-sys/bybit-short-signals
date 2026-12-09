from __future__ import annotations

import unittest
from unittest.mock import patch

from signal_engine.live.em6_bybit.nb1_opposite_pretender import (
    flip_action_window_ok,
    is_m30_break_entry,
    opposite_pretender_side,
)


class TestNb1OppositePretender(unittest.TestCase):
    def test_opposite_side(self) -> None:
        self.assertEqual(opposite_pretender_side("long"), "short")
        self.assertEqual(opposite_pretender_side("short"), "long")

    def test_is_m30_break_entry(self) -> None:
        self.assertTrue(
            is_m30_break_entry({"entry_logic": "nb1_m30_nw_break_direction"})
        )
        self.assertFalse(is_m30_break_entry({"entry_logic": "legacy"}))

    @patch("signal_engine.live.em6_bybit.nb1_opposite_pretender.config")
    def test_flip_window(self, mock_cfg: unittest.mock.MagicMock) -> None:
        mock_cfg.em6_bybit_arrow_bar_ms_for.return_value = 1_800_000
        mock_cfg.em6_bybit_entry_m5_settle_ms.return_value = 10_000
        mock_cfg.em6_bybit_flip_action_deadline_ms.return_value = 10_000
        bar_ts = 1_000_000
        bar_close = bar_ts + 1_800_000
        start = bar_close + 10_000
        self.assertTrue(flip_action_window_ok(bar_ts, start, "30"))
        self.assertTrue(flip_action_window_ok(bar_ts, start + 9_000, "30"))
        self.assertFalse(flip_action_window_ok(bar_ts, start - 1, "30"))
        self.assertFalse(flip_action_window_ok(bar_ts, start + 10_001, "30"))


if __name__ == "__main__":
    unittest.main()