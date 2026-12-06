import unittest

from signal_engine.live.em6_bybit.ema_m30_trend import ema100_m30_change_pct


class EmaM30TrendTests(unittest.TestCase):
    def test_up_down_flat(self):
        n = 160
        flat_closes = [100.0] * n
        t, pct, _ = ema100_m30_change_pct(flat_closes)
        self.assertIsNone(t)
        self.assertLessEqual(abs(pct), 5.0)

        up_closes = [80.0 + i * 0.25 for i in range(n)]
        t_up, pct_up, _ = ema100_m30_change_pct(up_closes)
        self.assertEqual(t_up, "up")
        self.assertGreater(pct_up, 5.0)

        down_closes = [200.0 - i * 0.35 for i in range(n)]
        t_dn, pct_dn, _ = ema100_m30_change_pct(down_closes)
        self.assertEqual(t_dn, "down")
        self.assertLess(pct_dn, -5.0)


if __name__ == "__main__":
    unittest.main()