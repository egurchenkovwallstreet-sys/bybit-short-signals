from __future__ import annotations

import unittest
from unittest import mock

import config
from signal_engine.live.em6_bybit.m30_ema200_priority_watch import (
    _BARS_PER_DAY_H1,
    _price_crossed_ema200_at,
    _regime_price_opposite_before_cross,
    _side_zone,
    evaluate_h1_ema200_panel,
)


class TestH1Ema200Panel(unittest.TestCase):
    def setUp(self) -> None:
        self._p = mock.patch.object(config, "em6_bybit_h1_ema200_panel_regime_days", return_value=1.0)
        self._b = mock.patch.object(config, "em6_bybit_h1_ema200_panel_breakout_days", return_value=1.0)
        self._ms = mock.patch.object(
            config, "em6_bybit_h1_ema200_panel_breakout_ms", return_value=int(1.0 * 86_400_000)
        )
        for p in (self._p, self._b, self._ms):
            p.start()

    def tearDown(self) -> None:
        for p in (self._ms, self._b, self._p):
            p.stop()

    def test_side_zone_short(self) -> None:
        e200 = [100.0] * 5
        e50 = [99.0] * 5
        e100 = [99.5] * 5
        self.assertTrue(_side_zone(e50, e100, e200, 4, side="short"))

    def test_price_cross_down(self) -> None:
        closes = [101.0, 101.0, 99.0]
        e200 = [100.0, 100.0, 100.0]
        self.assertTrue(_price_crossed_ema200_at(closes, e200, 2, side="short"))

    def test_regime_above_before_short_cross(self) -> None:
        n = 24
        closes = [101.0] * n + [99.0]
        e200 = [100.0] * (n + 1)
        trans = n
        ok, cnt = _regime_price_opposite_before_cross(
            closes,
            e200,
            trans,
            side="short",
            regime_days=1.0,
            bars_per_day=_BARS_PER_DAY_H1,
        )
        self.assertTrue(ok)
        self.assertGreaterEqual(cnt, int(1.0 * _BARS_PER_DAY_H1 * 0.85))

    def test_evaluate_short_hit_path_a(self) -> None:
        closes = [100.0] * 300
        stamps = [j * 3_600_000 for j in range(len(closes))]
        with (
            mock.patch(
                "signal_engine.live.em6_bybit.m30_ema200_priority_watch._price_on_breakout_side",
                return_value=True,
            ),
            mock.patch(
                "signal_engine.live.em6_bybit.m30_ema200_priority_watch._last_price_cross_in_window",
                return_value=(True, 200, {"h1_panel_cross_bar_ts": stamps[200]}),
            ),
            mock.patch(
                "signal_engine.live.em6_bybit.m30_ema200_priority_watch._regime_price_opposite_before_cross",
                return_value=(True, 20),
            ),
            mock.patch(
                "signal_engine.live.em6_bybit.m30_ema200_priority_watch._side_zone",
                return_value=True,
            ),
            mock.patch(
                "signal_engine.live.em6_bybit.m30_ema200_priority_watch.ema",
                return_value=[100.0] * len(closes),
            ),
        ):
            meta = evaluate_h1_ema200_panel(
                closes,
                stamps,
                len(closes) - 1,
                now_ms=stamps[-1] + 1,
                side="short",
            )
        self.assertTrue(meta.get("h1_ema200_panel_hit"), meta)
        self.assertEqual(meta.get("h1_panel_ema_path"), "emas_crossed_200")


if __name__ == "__main__":
    unittest.main()