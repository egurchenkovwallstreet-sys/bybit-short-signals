from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.h4_extreme_levels import swing_extremes_from_bars
from signal_engine.state import Bar


def _bars_from_highs(highs: list[float], *, start_ts: int = 1_700_000_000_000) -> list[Bar]:
    out: list[Bar] = []
    step = 14_400_000
    for i, h in enumerate(highs):
        lo = h - 1.0
        ts = start_ts + i * step
        out.append(Bar(ts, h - 0.5, h, lo, h - 0.5, 0.0))
    return out


class TestH4ExtremeLevels(unittest.TestCase):
    def test_detects_swing_high_and_limits_count(self) -> None:
        # V-shape around index 5
        vals = [10.0, 10.0, 10.0, 10.0, 10.0, 20.0, 10.0, 10.0, 10.0, 10.0]
        bars = _bars_from_highs(vals)
        ex = swing_extremes_from_bars(bars, pivot=2, max_extremes=10)
        kinds = {e["kind"] for e in ex}
        self.assertIn("high", kinds)
        self.assertLessEqual(len(ex), 10)

    def test_last_n_only(self) -> None:
        vals = [float(i % 5) + 10.0 for i in range(40)]
        bars = _bars_from_highs(vals)
        ex = swing_extremes_from_bars(bars, pivot=2, max_extremes=3)
        self.assertEqual(len(ex), 3)
        self.assertGreater(ex[-1]["bar_index"], ex[0]["bar_index"])


if __name__ == "__main__":
    unittest.main()