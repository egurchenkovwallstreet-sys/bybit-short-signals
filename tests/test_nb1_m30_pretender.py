from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.nb1_m30_pretender import m30_stoch_watch_side


class TestNb1M30Pretender(unittest.TestCase):
    def test_zones(self) -> None:
        self.assertEqual(m30_stoch_watch_side(24.0), "long")
        self.assertEqual(m30_stoch_watch_side(76.0), "short")
        self.assertIsNone(m30_stoch_watch_side(50.0))


if __name__ == "__main__":
    unittest.main()