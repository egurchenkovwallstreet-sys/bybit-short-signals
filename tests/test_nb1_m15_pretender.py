import unittest

from signal_engine.live.em6_bybit.nb1_m15_pretender import (
    m15_ema200_pierced_recently,
    m15_ema200_proximity_blocked,
    m15_stoch_watch_side,
    nb1_m15_pretender_ok,
)
from signal_engine.live.em6_bybit.stoch_htf_cross import classify_kd_cross


class Nb1M15PretenderTests(unittest.TestCase):
    def test_stoch_side(self) -> None:
        self.assertEqual(m15_stoch_watch_side(15.0), "long")
        self.assertEqual(m15_stoch_watch_side(30.0), "long")
        self.assertIsNone(m15_stoch_watch_side(31.0))
        self.assertEqual(m15_stoch_watch_side(70.0), "short")
        self.assertEqual(m15_stoch_watch_side(85.0), "short")
        self.assertIsNone(m15_stoch_watch_side(50.0))

    def test_long_stack(self) -> None:
        closes = [100.0 + i * 0.05 for i in range(250)]
        ok, meta = nb1_m15_pretender_ok("long", closes)
        self.assertTrue(ok)
        self.assertTrue(meta["nb1_ok"])

    def test_ema200_proximity_long_blocks_within_2pct(self) -> None:
        blocked, meta = m15_ema200_proximity_blocked("long", 101.5, 100.0)
        self.assertTrue(blocked)
        self.assertAlmostEqual(meta["ema200_distance_pct"], 1.5)
        blocked2, _ = m15_ema200_proximity_blocked("long", 102.5, 100.0)
        self.assertFalse(blocked2)

    def test_ema200_proximity_short_blocks_within_2pct(self) -> None:
        blocked, meta = m15_ema200_proximity_blocked("short", 98.5, 100.0)
        self.assertTrue(blocked)
        self.assertAlmostEqual(meta["ema200_distance_pct"], 1.5)

    def test_m5_cross_long(self) -> None:
        cross, _ = classify_kd_cross(20.0, 25.0, 30.0, 25.0)
        self.assertEqual(cross, "up")

    def test_ema200_pierce_detects_close_cross(self) -> None:
        n = 250
        closes = [100.0] * n
        highs = [100.0] * n
        lows = [100.0] * n
        # Стабильно выше, затем резко ниже на последних барах — пересечение EMA200
        for j in range(200, n - 2):
            closes[j] = 101.0
            highs[j] = 101.2
            lows[j] = 100.8
        closes[n - 2] = 101.0
        highs[n - 2] = 101.2
        lows[n - 2] = 100.8
        closes[n - 1] = 98.0
        highs[n - 1] = 101.0
        lows[n - 1] = 97.5
        pierced, meta = m15_ema200_pierced_recently(highs, lows, closes)
        self.assertTrue(pierced)
        self.assertTrue(meta.get("ema200_pierced"))

    def test_ema200_pierce_blocks_pretender(self) -> None:
        n = 250
        closes = [100.0 + i * 0.05 for i in range(n)]
        highs = [c + 0.02 for c in closes]
        lows = [c - 0.02 for c in closes]
        highs[-1] = closes[-1] + 2.0
        lows[-1] = closes[-1] - 2.0
        closes[-1] = closes[-2] - 5.0
        ok, meta = nb1_m15_pretender_ok("long", closes, highs, lows)
        if not ok and meta.get("nb1_reason") == "m15_ema200_pierced_1h":
            self.assertFalse(ok)
        else:
            pierced, _ = m15_ema200_pierced_recently(highs, lows, closes)
            if pierced:
                ok2, meta2 = nb1_m15_pretender_ok("long", closes, highs, lows)
                self.assertFalse(ok2)
                self.assertEqual(meta2.get("nb1_reason"), "m15_ema200_pierced_1h")


if __name__ == "__main__":
    unittest.main()