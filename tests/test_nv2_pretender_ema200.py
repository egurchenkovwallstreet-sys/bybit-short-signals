"""НВ2: претендент — кросс EMA200 за 48h + наклон EMA200 1% за 24h."""
from __future__ import annotations

import unittest
from unittest import mock

import config
from signal_engine.live.em6_bybit.m30_ema200_priority_watch import (
    H4_INTERVAL,
    evaluate_nv2_ema200_pretender,
)


class TestNv2PretenderEma200(unittest.TestCase):
    def setUp(self) -> None:
        self._cross = mock.patch.object(
            config, "em6_nb2_pretender_cross_ms", return_value=48 * 3_600_000
        )
        self._slope_ms = mock.patch.object(
            config, "em6_nb2_pretender_ema200_slope_ms", return_value=24 * 3_600_000
        )
        self._slope_pct = mock.patch.object(
            config, "em6_nb2_pretender_ema200_slope_pct", return_value=1.0
        )
        self._cross_hours = mock.patch.object(
            config, "em6_nb2_pretender_cross_hours", return_value=48.0
        )
        self._slope_h = mock.patch.object(
            config, "em6_nb2_pretender_ema200_slope_hours", return_value=24.0
        )
        for p in (
            self._cross,
            self._slope_ms,
            self._slope_pct,
            self._cross_hours,
            self._slope_h,
        ):
            p.start()

    def tearDown(self) -> None:
        mock.patch.stopall()

    def _series_uptrend_cross(self) -> tuple[list[float], list[int]]:
        """Длинная серия 4h баров: рост EMA200 + недавний кросс вверх."""
        n = 280
        base_ts = 1_700_000_000_000
        bar_ms = 4 * 3_600_000
        stamps = [base_ts + i * bar_ms for i in range(n)]
        closes: list[float] = []
        for i in range(n):
            if i < n - 30:
                closes.append(80.0 + i * 0.02)
            elif i < n - 2:
                closes.append(100.0)
            else:
                closes.append(120.0)
        return closes, stamps

    @mock.patch(
        "signal_engine.live.em6_bybit.m30_ema200_priority_watch._ema200_change_pct_over_ms",
        return_value=(2.5, 270),
    )
    @mock.patch(
        "signal_engine.live.em6_bybit.m30_ema200_priority_watch._last_price_cross_in_window",
        return_value=(True, 278, {"h1_panel_cross_bar_ts": 1_700_900_000_000}),
    )
    def test_long_hit_when_cross_and_slope_ok(
        self, _cross: mock.Mock, _slope: mock.Mock
    ) -> None:
        closes, stamps = self._series_uptrend_cross()
        now_ms = stamps[-1] + 4 * 3_600_000
        meta = evaluate_nv2_ema200_pretender(
            closes,
            stamps,
            len(closes) - 1,
            now_ms=now_ms,
            side="long",
            interval=H4_INTERVAL,
        )
        self.assertTrue(meta.get("h1_ema200_panel_hit"), meta)
        self.assertEqual(meta.get("h1_panel_reason"), "ok")

    def test_long_fails_without_cross(self) -> None:
        n = 280
        base_ts = 1_700_000_000_000
        bar_ms = 4 * 3_600_000
        stamps = [base_ts + i * bar_ms for i in range(n)]
        closes = [120.0 + i * 0.05 for i in range(n)]
        now_ms = stamps[-1] + bar_ms
        meta = evaluate_nv2_ema200_pretender(
            closes,
            stamps,
            n - 1,
            now_ms=now_ms,
            side="long",
            interval=H4_INTERVAL,
        )
        self.assertFalse(meta.get("h1_ema200_panel_hit"))
        self.assertIn(
            meta.get("h1_panel_reason"),
            ("no_price_cross_in_window", "price_not_on_breakout_side", "ema200_slope_fail"),
        )


if __name__ == "__main__":
    unittest.main()