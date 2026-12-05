import unittest

from signal_engine.live.em6_bybit.nw_entry_filters import quad_stoch_side


class TestQuadStochSide(unittest.TestCase):
    def test_long_zone_all_four(self) -> None:
        self.assertEqual(quad_stoch_side(25.0, 20.0, 24.0, 15.0), "long")

    def test_short_zone_all_four(self) -> None:
        self.assertEqual(quad_stoch_side(75.0, 80.0, 76.0, 90.0), "short")

    def test_mixed_zones(self) -> None:
        self.assertIsNone(quad_stoch_side(25.0, 50.0, 20.0, 20.0))
        self.assertIsNone(quad_stoch_side(75.0, 80.0, 50.0, 80.0))

    def test_missing_h4(self) -> None:
        self.assertIsNone(quad_stoch_side(25.0, 20.0, 24.0, None))


if __name__ == "__main__":
    unittest.main()