import unittest

from signal_engine.live.em6_bybit.nb1_m30_pretender import (
    m30_stoch_k_vs_d_ok,
    m30_stoch_watch_side,
    nb1_m30_pretender_ok,
)


class Nb1M30PretenderTests(unittest.TestCase):
    def test_stoch_side(self) -> None:
        self.assertEqual(m30_stoch_watch_side(15.0), "long")
        self.assertEqual(m30_stoch_watch_side(85.0), "short")
        self.assertIsNone(m30_stoch_watch_side(50.0))

    def test_long_stack(self) -> None:
        closes = [100.0 + i * 0.05 for i in range(250)]
        ok, meta = nb1_m30_pretender_ok("long", closes)
        self.assertTrue(ok)
        self.assertTrue(meta["nb1_ok"])

    def test_short_stack(self) -> None:
        closes = [200.0 - i * 0.05 for i in range(250)]
        ok, meta = nb1_m30_pretender_ok("short", closes)
        self.assertTrue(ok)
        self.assertTrue(meta["nb1_ok"])

    def test_k_vs_d_entry(self) -> None:
        self.assertTrue(m30_stoch_k_vs_d_ok("long", 25.0, 20.0))
        self.assertFalse(m30_stoch_k_vs_d_ok("long", 18.0, 20.0))
        self.assertTrue(m30_stoch_k_vs_d_ok("short", 75.0, 82.0))
        self.assertFalse(m30_stoch_k_vs_d_ok("short", 85.0, 82.0))


if __name__ == "__main__":
    unittest.main()