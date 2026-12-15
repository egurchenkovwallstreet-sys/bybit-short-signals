"""НВ2 претендент — зона EMA200 4d + 3 последних 4h."""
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
        mock.patch.object(
            config, "em6_nb2_pretender_zone_ms", return_value=4 * 86_400_000
        ).start()
        mock.patch.object(config, "em6_nb2_pretender_confirm_bars", return_value=3).start()
        mock.patch.object(config, "em6_nb2_pretender_zone_days", return_value=4.0).start()

    def tearDown(self) -> None:
        mock.patch.stopall()

    def _series_uptrend_cross(self) -> tuple[list[float], list[int]]:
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
        "signal_engine.live.em6_bybit.m30_ema200_priority_watch._last_price_cross_in_window",
        return_value=(True, 278, {"h1_panel_cross_bar_ts": 1_700_900_000_000}),
    )
    def test_long_hit_when_zone_cross_and_3_bars(self, _cross: mock.Mock) -> None:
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
            (
                "no_zone_cross_in_window",
                "no_price_cross_in_window",
                "confirm_bars_fail",
                "warmup",
            ),
        )


if __name__ == "__main__":
    unittest.main()