"""NB3 candidate panels use nb3_stoch_watch like NB1 stoch_watch."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.nb1_board_snapshot import build_nb1_like_candidate_panels
from signal_engine.live.em6_bybit.nw_watch import NwCandidateWatch


class TestNb3BoardPanels(unittest.TestCase):
    def test_nb3_stoch_phase_in_panels(self) -> None:
        w = NwCandidateWatch.from_stoch(
            type(
                "C",
                (),
                {
                    "symbol": "AAAUSDT",
                    "side": "long",
                    "close": 1.0,
                    "entry_filters": {
                        "stoch_d": 12.0,
                        "stoch_d_m3": 11.0,
                        "stoch_d_m5": 12.0,
                        "stoch_d_m15": 13.0,
                    },
                },
            )(),
            1_700_000_000_000,
            phase="nb3_stoch_watch",
        )
        panel = build_nb1_like_candidate_panels(
            watch_map={"AAAUSDT": w},
            triple_map={},
            quad_map={},
            last_universe={},
            last_triple={},
            last_quad={},
            open_symbols=set(),
            skip_stale=lambda _v: False,
            strategy_line="nb3",
        )
        self.assertEqual(len(panel["candidates"]), 1)
        self.assertTrue(
            str(panel["candidates"][0].get("stretch_column", "")).startswith("STOCH·")
        )


if __name__ == "__main__":
    unittest.main()