from __future__ import annotations

import unittest
from unittest import mock

import config
from signal_engine.live.em6_bybit.m30_ema200_priority_watch import (
    _confirm_close_panel,
    _cross_and_confirm_in_window,
    _regime_before_cross,
)


class TestH1Ema200Panel(unittest.TestCase):
    def setUp(self) -> None:
        self._p = mock.patch.object(config, "em6_bybit_h1_ema200_panel_regime_days", return_value=0.5)
        self._b = mock.patch.object(config, "em6_bybit_h1_ema200_panel_breakout_days", return_value=0.25)
        self._c = mock.patch.object(config, "em6_bybit_h1_ema200_panel_confirm_bars", return_value=3)
        self._s = mock.patch.object(config, "em6_bybit_h1_ema200_slope5_bars", return_value=2)
        self._m = mock.patch.object(config, "em6_bybit_h1_ema200_slope5_min_pct", return_value=0.1)
        self._ms = mock.patch.object(
            config, "em6_bybit_h1_ema200_panel_breakout_ms", return_value=int(0.25 * 86_400_000)
        )
        for p in (self._p, self._b, self._c, self._s, self._m, self._ms):
            p.start()

    def tearDown(self) -> None:
        for p in (self._ms, self._m, self._s, self._c, self._b, self._p):
            p.stop()

    def test_confirm_three_close_above(self) -> None:
        n = 30
        closes = [98.0] * n + [101.0, 101.5, 102.0]
        e200 = [100.0] * (n + 3)
        self.assertTrue(
            _confirm_close_panel(closes, e200, n + 2, confirm_bars=3, side="long")
        )

    def test_regime_close_only_below(self) -> None:
        n = 20
        closes = [99.0] * n + [101.0, 101.0, 101.0]
        e200 = [100.0] * (n + 3)
        e50 = [101.5] * (n + 3)
        e100 = [101.5] * (n + 3)
        stamps = [i * 3_600_000 for i in range(n + 3)]
        cross_idx = n
        ok, cnt = _regime_before_cross(
            closes,
            e200,
            cross_idx,
            side="long",
            regime_days=0.5,
        )
        self.assertTrue(ok)
        self.assertGreaterEqual(cnt, 8)

    def test_cross_and_confirm_inside_window(self) -> None:
        h = 3_600_000
        now_ms = 300 * h
        breakout_ms = int(0.25 * 86_400_000)
        n = 280
        closes = [98.0] * n + [99.0, 101.0, 101.5, 102.0]
        e200 = [100.0] * (n + 4)
        stamps = [now_ms - (len(closes) - j) * h for j in range(len(closes))]
        i_last = len(closes) - 1
        ok, cross_i, end_i, meta = _cross_and_confirm_in_window(
            closes,
            e200,
            stamps,
            i_last,
            now_ms=now_ms,
            breakout_ms=breakout_ms,
            confirm_bars=3,
            side="long",
        )
        self.assertTrue(ok, meta)
        self.assertGreaterEqual(cross_i, n)
        self.assertEqual(end_i, i_last)


if __name__ == "__main__":
    unittest.main()