"""Triple stoch block: M15+M30+1h zones."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.nw_entry_filters import triple_stoch_side


class TestEm6TripleStoch(unittest.TestCase):
    def test_all_long(self) -> None:
        self.assertEqual(triple_stoch_side(25.0, 20.0, 28.0), "long")

    def test_all_short(self) -> None:
        self.assertEqual(triple_stoch_side(75.0, 80.0, 72.0), "short")

    def test_mixed_none(self) -> None:
        self.assertIsNone(triple_stoch_side(25.0, 50.0, 20.0))
        self.assertIsNone(triple_stoch_side(75.0, 80.0, 50.0))
        self.assertIsNone(triple_stoch_side(None, 20.0, 20.0))


if __name__ == "__main__":
    unittest.main()