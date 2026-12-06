"""Entry context v4: серии индикаторов на синтетике."""

import unittest

import numpy as np

from signal_engine.live.em6_bybit.entry_context_v4 import series_last_n_bars


class TestEntryContextV4(unittest.TestCase):
    def test_series_last_n_produces_20_bars(self) -> None:
        n = 520
        closes = [100.0 + i * 0.1 + np.sin(i / 5) for i in range(n)]
        highs = [c + 0.5 for c in closes]
        lows = [c - 0.5 for c in closes]
        stamps = [i * 300_000 for i in range(n)]
        vols = [1000.0 + i for i in range(n)]
        out = series_last_n_bars(
            symbol="TESTUSDT",
            interval="5",
            closes=closes,
            stamps=stamps,
            highs=highs,
            lows=lows,
            vols=vols,
            n_bars=20,
        )
        self.assertEqual(len(out["close"]), 20)
        self.assertEqual(len(out["rsi14"]), 20)
        self.assertEqual(len(out["nw_out"]), 20)
        self.assertIsNotNone(out["last"].get("ret_n_bars_pct"))


if __name__ == "__main__":
    unittest.main()