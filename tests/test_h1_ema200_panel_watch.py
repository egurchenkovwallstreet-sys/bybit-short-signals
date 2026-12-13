from __future__ import annotations

import unittest
from unittest import mock

import config
from signal_engine.live.em6_bybit.m30_ema200_priority_watch import (
    _BARS_PER_DAY_4H,
    _regime_bars_before_transition,
    _side_zone,
    evaluate_h1_ema200_panel,
)


class TestH4Ema200Panel(unittest.TestCase):
    def setUp(self) -> None:
        self._p = mock.patch.object(config, "em6_bybit_h1_ema200_panel_regime_days", return_value=2.0)
        self._b = mock.patch.object(config, "em6_bybit_h1_ema200_panel_breakout_days", return_value=2.0)
        self._ms = mock.patch.object(
            config, "em6_bybit_h1_ema200_panel_breakout_ms", return_value=int(2.0 * 86_400_000)
        )
        for p in (self._p, self._b, self._ms):
            p.start()

    def tearDown(self) -> None:
        for p in (self._ms, self._b, self._p):
            p.stop()

    def test_side_zone_long(self) -> None:
        e200 = [100.0] * 5
        e50 = [101.0, 101.0, 101.0, 101.0, 102.0]
        e100 = [100.5, 100.5, 100.5, 100.5, 101.0]
        self.assertTrue(_side_zone(e50, e100, e200, 4, side="long"))

    def test_regime_opposite_before_transition(self) -> None:
        n = 40
        e200 = [100.0] * (n + 3)
        e50 = [99.0] * n + [101.0, 101.0, 101.0]
        e100 = [99.0] * n + [100.5, 100.5, 100.5]
        trans = n
        ok, cnt = _regime_bars_before_transition(
            e50, e100, e200, trans, side="long", regime_days=2.0
        )
        self.assertTrue(ok)
        self.assertGreaterEqual(cnt, int(2.0 * _BARS_PER_DAY_4H * 0.85))

    def test_evaluate_long_hit(self) -> None:
        closes = [100.0] * 250
        stamps = [j * 14_400_000 for j in range(len(closes))]
        with (
            mock.patch(
                "signal_engine.live.em6_bybit.m30_ema200_priority_watch._side_zone",
                return_value=True,
            ),
            mock.patch(
                "signal_engine.live.em6_bybit.m30_ema200_priority_watch._last_zone_entry_in_window",
                return_value=(True, 200, {"h1_panel_cross_bar_ts": stamps[200]}),
            ),
            mock.patch(
                "signal_engine.live.em6_bybit.m30_ema200_priority_watch._regime_bars_before_transition",
                return_value=(True, 10),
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
                side="long",
            )
        self.assertTrue(meta.get("h1_ema200_panel_hit"), meta)


if __name__ == "__main__":
    unittest.main()