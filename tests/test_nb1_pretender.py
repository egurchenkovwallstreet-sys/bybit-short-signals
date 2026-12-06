"""NB1 претендент: EMA и K/D фильтры."""

import unittest

from signal_engine.live.em6_bybit.nb1_pretender import ema20_60_side_ok, stoch_kd_side_ok


class TestNb1Pretender(unittest.TestCase):
    def test_ema_short_ok_declining(self) -> None:
        # Падающие close → EMA20 ниже предыдущего, ниже EMA60
        closes = [100.0 - i * 0.5 for i in range(80)]
        ok, meta = ema20_60_side_ok("short", closes)
        self.assertTrue(ok, meta)
        self.assertTrue(meta.get("ema_ok"))

    def test_ema_long_fail_on_short_trend(self) -> None:
        closes = [100.0 - i * 0.5 for i in range(80)]
        ok, _ = ema20_60_side_ok("long", closes)
        self.assertFalse(ok)

    def test_stoch_kd_insufficient_bars(self) -> None:
        highs = [50.0] * 10
        lows = [49.0] * 10
        closes = [49.5] * 10
        ok, kd = stoch_kd_side_ok("short", highs, lows, closes, bar_ts=1)
        self.assertFalse(ok)
        self.assertTrue(kd.get("error") or not kd.get("stoch_kd_ok", True))


if __name__ == "__main__":
    unittest.main()