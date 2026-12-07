import unittest

from signal_engine.live.em6_bybit.nb1_m15_pretender import (
    m15_stoch_watch_side,
    nb1_m15_pretender_ok,
)
from signal_engine.live.em6_bybit.stoch_htf_cross import classify_kd_cross


class Nb1M15PretenderTests(unittest.TestCase):
    def test_stoch_side(self) -> None:
        self.assertEqual(m15_stoch_watch_side(15.0), "long")
        self.assertEqual(m15_stoch_watch_side(85.0), "short")
        self.assertIsNone(m15_stoch_watch_side(50.0))

    def test_long_stack(self) -> None:
        closes = [100.0 + i * 0.05 for i in range(250)]
        ok, meta = nb1_m15_pretender_ok("long", closes)
        self.assertTrue(ok)
        self.assertTrue(meta["nb1_ok"])

    def test_m5_cross_long(self) -> None:
        cross, _ = classify_kd_cross(20.0, 25.0, 30.0, 25.0)
        self.assertEqual(cross, "up")


if __name__ == "__main__":
    unittest.main()