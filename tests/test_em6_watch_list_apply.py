"""NW smoother: watch list merge after full universe scan."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.nw_watch import NwCandidateWatch
from signal_engine.live.em6_bybit.rest_nw_universe import StochWatchCandidate
from signal_engine.live.em6_bybit.strategy import Em6BybitStrategy


class TestEm6WatchListApply(unittest.TestCase):
    def test_removes_only_failed_not_on_every_refresh(self) -> None:
        strat = Em6BybitStrategy()
        t0 = 1_700_000_000_000
        strat._watch["KEEP"] = NwCandidateWatch.from_stoch(
            StochWatchCandidate("KEEP", "long", 1.0, {"stoch_ok": True}),
            t0,
        )
        strat._watch["DROP"] = NwCandidateWatch.from_stoch(
            StochWatchCandidate("DROP", "short", 2.0, {"stoch_ok": True}),
            t0,
            since_ms=t0 - 60_000,
        )
        strat._apply_stoch_watch_list(
            [
                StochWatchCandidate("KEEP", "long", 1.05, {"stoch_ok": True}),
                StochWatchCandidate("NEW", "short", 3.0, {"stoch_ok": True}),
            ],
            t0 + 300_000,
        )
        self.assertIn("KEEP", strat._watch)
        self.assertIn("NEW", strat._watch)
        self.assertNotIn("DROP", strat._watch)
        self.assertEqual(strat._watch["KEEP"].since_ms, t0)
        self.assertEqual(strat._watch["NEW"].since_ms, t0 + 300_000)

    def test_open_trade_rows_preserved(self) -> None:
        from signal_engine.live.em6_bybit.strategy import LiveOpen

        strat = Em6BybitStrategy()
        t0 = 1_700_000_000_000
        strat.open_trades["OPEN"] = LiveOpen(
            id=1,
            symbol="OPEN",
            side="long",
            entry_price=1.0,
            qty=1.0,
            margin=50.0,
            leverage=10,
            stop_price=0.9,
            best_price=1.0,
            worst_price=1.0,
            opened_at=t0,
        )
        strat._watch["OPEN"] = NwCandidateWatch.from_stoch(
            StochWatchCandidate("OPEN", "long", 1.0, {}),
            t0,
        )
        strat._apply_stoch_watch_list([], t0 + 300_000)
        self.assertIn("OPEN", strat._watch)


if __name__ == "__main__":
    unittest.main()