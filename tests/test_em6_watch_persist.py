"""Претенденты NW: SQLite snapshot и partial watch scan."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from signal_engine.live.em6_bybit.nw_watch import NwCandidateWatch
from signal_engine.live.em6_bybit.store import Em6BybitStore
from signal_engine.live.em6_bybit.watch_persist import (
    load_watch_snapshot,
    save_watch_snapshot,
)


class TestEm6WatchPersist(unittest.TestCase):
    def test_roundtrip_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "em6.db"
            store = Em6BybitStore(path)
            conn = store.open()
            w = NwCandidateWatch(
                symbol="BTCUSDT",
                side="long",
                since_ms=1000,
                signal_bar_ts=0,
                cross="up",
                close=1.0,
                phase="stoch_watch",
                entry_filters={"stoch_d": 22.0, "htf_ok": True},
            )
            save_watch_snapshot(
                store,
                conn,
                watch={"BTCUSDT": w},
                triple={},
                quad={},
                saved_at_ms=2000,
            )
            watch, triple, quad = load_watch_snapshot(store, conn, now_ms=3000)
            self.assertIn("BTCUSDT", watch)
            self.assertEqual(watch["BTCUSDT"].side, "long")
            self.assertEqual(watch["BTCUSDT"].entry_filters.get("stoch_d"), 22.0)
            self.assertEqual(triple, {})
            self.assertEqual(quad, {})
            raw = store.get_meta(conn, "nw_watch_snapshot_v1")
            assert raw
            self.assertIn("BTCUSDT", raw)
            conn.close()

    def test_partial_scope_keeps_outside_watch(self) -> None:
        from types import SimpleNamespace

        from signal_engine.live.em6_bybit.strategy import Em6BybitStrategy

        strat = Em6BybitStrategy()
        strat.open_trades = {}
        strat._watch = {
            "AAA": NwCandidateWatch(
                symbol="AAA",
                side="long",
                since_ms=1,
                signal_bar_ts=0,
                cross="up",
                phase="stoch_watch",
            ),
            "BBB": NwCandidateWatch(
                symbol="BBB",
                side="short",
                since_ms=1,
                signal_bar_ts=0,
                cross="down",
                phase="stoch_watch",
            ),
        }
        strat._triple_stoch_watch = {}
        strat._quad_stoch_watch = {}

        cand = SimpleNamespace(
            symbol="AAA",
            side="long",
            close=1.0,
            entry_filters={"stoch_d": 25.0},
        )
        strat._apply_stoch_watch_list(
            [cand], 999, partial_scope={"AAA"}
        )
        self.assertIn("BBB", strat._watch)
        self.assertIn("AAA", strat._watch)


if __name__ == "__main__":
    unittest.main()