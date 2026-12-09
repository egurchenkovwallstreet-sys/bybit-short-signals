from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.h1_ema200_arrow_gate import (
    apply_h1_ema200_to_chart_pack,
    filter_nw_arrows_by_h1_ema200_history,
    h1_ema200_arrow_allowed_side,
    h1_ema200_permits_arrow_side,
)


class TestH1Ema200ArrowGate(unittest.TestCase):
    def _closes_above_ema200(self) -> list[float]:
        return [50.0 + i * 0.25 for i in range(220)]

    def _closes_below_ema200(self) -> list[float]:
        return [150.0 - i * 0.25 for i in range(220)]

    def test_allowed_side_long(self) -> None:
        side, meta = h1_ema200_arrow_allowed_side(self._closes_above_ema200())
        self.assertEqual(side, "long")
        self.assertEqual(meta["h1_ema200_regime"], "long_only")

    def test_allowed_side_short(self) -> None:
        side, _ = h1_ema200_arrow_allowed_side(self._closes_below_ema200())
        self.assertEqual(side, "short")

    def test_permits_blocks_wrong_side(self) -> None:
        ok, meta = h1_ema200_permits_arrow_side("short", self._closes_above_ema200())
        self.assertFalse(ok)
        self.assertEqual(meta["nb1_reason"], "h1_ema200_blocks_short")

    def test_chart_pack_filters_arrows_by_h1_history(self) -> None:
        closes = self._closes_above_ema200()
        stamps = [i * 3_600_000 for i in range(len(closes))]
        bar_ts = stamps[-1]
        pack = {
            "arrows": [
                {"side": "long", "bar_ts": bar_ts},
                {"side": "short", "bar_ts": bar_ts},
            ]
        }
        out = apply_h1_ema200_to_chart_pack(pack, closes, stamps, "60", now_ms=bar_ts + 3_600_000)
        self.assertEqual(len(out["arrows"]), 1)
        self.assertEqual(out["arrows"][0]["side"], "long")

    def test_history_keeps_short_in_short_regime_segment(self) -> None:
        closes = self._closes_below_ema200()
        stamps = [i * 3_600_000 for i in range(len(closes))]
        bar_ts = stamps[-1]
        filtered = filter_nw_arrows_by_h1_ema200_history(
            [
                {"side": "long", "bar_ts": bar_ts},
                {"side": "short", "bar_ts": bar_ts},
            ],
            closes,
            stamps,
            "60",
        )
        sides = {a["side"] for a in filtered}
        self.assertIn("short", sides)
        self.assertNotIn("long", sides)


if __name__ == "__main__":
    unittest.main()