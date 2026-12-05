"""NB3 watch: M3+M5+M15 stoch zones 20/80."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.nb3_watch import nb3_stoch_side


class TestNb3StochWatch(unittest.TestCase):
    def test_long_all_three_at_or_below_20(self) -> None:
        self.assertEqual(nb3_stoch_side(18, 20, 15), "long")
        self.assertEqual(nb3_stoch_side(20, 19, 18, long_max=20, short_min=80), "long")

    def test_short_all_three_at_or_above_80(self) -> None:
        self.assertEqual(nb3_stoch_side(82, 80, 91), "short")
        self.assertEqual(nb3_stoch_side(80, 85, 80, long_max=20, short_min=80), "short")

    def test_mixed_zones_rejected(self) -> None:
        self.assertIsNone(nb3_stoch_side(19, 50, 81))
        self.assertIsNone(nb3_stoch_side(25, 10, 10))
        self.assertIsNone(nb3_stoch_side(90, 90, 70))
        self.assertIsNone(nb3_stoch_side(None, 10, 10))


if __name__ == "__main__":
    unittest.main()