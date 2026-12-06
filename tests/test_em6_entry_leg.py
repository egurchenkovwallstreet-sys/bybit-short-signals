from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.entry_leg import (
    arm_leg_in_entry_json,
    entry_leg_changed,
)


class TestEm6EntryLeg(unittest.TestCase):
    def test_detects_re_entry_avg(self) -> None:
        self.assertTrue(
            entry_leg_changed(
                exchange_entry=62.011,
                live_entry=61.054,
                leg_entry=61.054,
            )
        )
        self.assertFalse(
            entry_leg_changed(
                exchange_entry=62.01,
                live_entry=62.0,
                leg_entry=62.0,
            )
        )

    def test_arm_sets_anchor(self) -> None:
        ej = arm_leg_in_entry_json({"entry_fill_ms": 1}, 62.011)
        self.assertEqual(ej["leg_entry_price"], 62.011)


if __name__ == "__main__":
    unittest.main()