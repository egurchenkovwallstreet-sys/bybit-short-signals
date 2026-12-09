from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.h1_ema200_arrow_gate import (
    apply_h1_ema200_to_chart_pack,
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

    def test_chart_pack_filters_arrows(self) -> None:
        pack = {
            "arrows": [
                {"side": "long", "bar_ts": 1},
                {"side": "short", "bar_ts": 2},
            ]
        }
        out = apply_h1_ema200_to_chart_pack(pack, self._closes_above_ema200())
        self.assertEqual(len(out["arrows"]), 1)
        self.assertEqual(out["arrows"][0]["side"], "long")


if __name__ == "__main__":
    unittest.main()