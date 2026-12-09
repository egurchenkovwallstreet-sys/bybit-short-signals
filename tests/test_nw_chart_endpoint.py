from __future__ import annotations

import unittest

import numpy as np

from signal_engine.live.em6_bybit.nw_chart import build_nw_chart
from signal_engine.live.em6_bybit.nadaraya_watson import nw_smoother_line
import config


class TestNwChartEndpoint(unittest.TestCase):
    def test_chart_matches_entry_repaint_flag(self) -> None:
        n = 600
        closes = list(np.linspace(100.0, 110.0, n))
        stamps = [i * 60_000 for i in range(n)]
        pack = build_nw_chart(closes, stamps)
        self.assertFalse(pack["repaint"])
        expected = nw_smoother_line(
            np.asarray(closes, dtype=float),
            h=config.em6_bybit_nw_bandwidth(),
            window=config.em6_bybit_nw_window(),
            repaint=False,
        )
        last = pack["smoother"][-1]["v"]
        self.assertAlmostEqual(last, float(expected[-1]), places=6)


if __name__ == "__main__":
    unittest.main()