"""EM6 entry research: stoch zones and arrow lag fields."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.entry_research import (
    ENTRY_RESEARCH_SCHEMA_VERSION,
    STOCH_INTERVALS,
    _pct_return,
    _stoch_zone_label,
    research_tf_intervals,
)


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

    def test_research_intervals_include_m5(self) -> None:
        tfs = research_tf_intervals()
        self.assertEqual(tfs, STOCH_INTERVALS)
        self.assertIn("5", tfs)
        self.assertEqual(ENTRY_RESEARCH_SCHEMA_VERSION, 2)

    def test_pct_return(self) -> None:
        self.assertAlmostEqual(_pct_return([100.0, 110.0], 1), 10.0)
        self.assertIsNone(_pct_return([100.0], 1))


if __name__ == "__main__":
    unittest.main()