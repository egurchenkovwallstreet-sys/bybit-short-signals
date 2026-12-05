"""EM6 entry research: stoch zones and arrow lag fields."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.entry_research import _stoch_zone_label


class TestEm6EntryResearch(unittest.TestCase):
    def test_stoch_zones(self) -> None:
        self.assertEqual(_stoch_zone_label(20.0), "long")
        self.assertEqual(_stoch_zone_label(25.0), "long")
        self.assertEqual(_stoch_zone_label(30.0), "neutral")
        self.assertEqual(_stoch_zone_label(50.0), "neutral")
        self.assertEqual(_stoch_zone_label(70.0), "neutral")
        self.assertEqual(_stoch_zone_label(75.0), "short")
        self.assertEqual(_stoch_zone_label(85.0), "short")
        self.assertEqual(_stoch_zone_label(None), "unknown")


if __name__ == "__main__":
    unittest.main()