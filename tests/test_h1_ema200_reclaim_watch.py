from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.h1_ema200_reclaim_watch import (
    _confirm_closes,
    _regime_days_ok,
)


class TestH1Ema200Reclaim(unittest.TestCase):
    def test_confirm_three_above(self) -> None:
        closes = [98.0, 98.0, 101.0, 101.5, 102.0]
        ema = [100.0] * 5
        self.assertTrue(
            _confirm_closes(closes, ema, 4, confirm_bars=3, side="long")
        )

    def test_regime_days_below(self) -> None:
        n = 20
        closes = [99.0] * n + [101.0, 101.0, 101.0]
        ema = [100.0] * (n + 3)
        stamps = [i * 3_600_000 for i in range(n + 3)]
        confirm_start = n
        ok, cnt = _regime_days_ok(
            closes,
            ema,
            stamps,
            confirm_start_idx=confirm_start,
            side="long",
            reclaim_days=0.5,
        )
        self.assertTrue(ok)
        self.assertGreaterEqual(cnt, 8)


if __name__ == "__main__":
    unittest.main()