from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.nb1_m30_pretender import (
    m30_ema100_entry_ok,
    m30_stoch_watch_side,
)


class TestNb1M30Pretender(unittest.TestCase):
    def test_zones(self) -> None:
        self.assertEqual(m30_stoch_watch_side(24.0), "long")
        self.assertEqual(m30_stoch_watch_side(76.0), "short")
        self.assertIsNone(m30_stoch_watch_side(50.0))

    def test_ema100_long(self) -> None:
        closes = [100.0 + i * 0.5 for i in range(120)]
        ok, meta = m30_ema100_entry_ok("long", closes)
        self.assertTrue(ok)
        self.assertGreater(meta["close_m30"], meta["ema100_m30"])

    def test_ema100_short_reject_flat_trend(self) -> None:
        closes = [100.0] * 120
        ok, _ = m30_ema100_entry_ok("short", closes)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()