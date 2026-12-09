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

    def test_endpoint_window_needs_more_than_window_bars(self) -> None:
        window = config.em6_bybit_nw_window()
        stamps = [i * 900_000 for i in range(1200)]
        import numpy as np

        short = list(np.linspace(100.0, 110.0, window))
        pack_short = build_nw_chart(short, stamps[:window])
        self.assertEqual(len(pack_short["smoother"]), 1)

        long = list(np.linspace(100.0, 110.0, window + 200))
        pack_long = build_nw_chart(long, stamps[: window + 200])
        self.assertGreater(len(pack_long["smoother"]), 100)


if __name__ == "__main__":
    unittest.main()