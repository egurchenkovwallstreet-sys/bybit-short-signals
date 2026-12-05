"""NB2 stats epoch отдельно от NB1."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from signal_engine.live.em6_bybit.nb2_stats import (
    filter_nb2_closed_for_stats,
    record_nb2_stats_reset,
    resolve_nb2_stats_since_ms,
)
from signal_engine.live.em6_bybit.store import Em6BybitStore


class TestNb2StatsSince(unittest.TestCase):
    def test_filter_keeps_only_after_nb2_since(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.sqlite"
            store = Em6BybitStore(path)
            conn = store.open()
            try:
                record_nb2_stats_reset(conn, 1_000)
            finally:
                conn.close()

            import config

            old = config.PAPER_SQLITE_PATH
            config.PAPER_SQLITE_PATH = path
            try:
                self.assertEqual(resolve_nb2_stats_since_ms(), 1_000)
                rows = [
                    {"closed_at": 500, "pnl_usd": -1},
                    {"closed_at": 1_000, "pnl_usd": 2},
                    {"closed_at": 2_000, "pnl_usd": 3},
                ]
                kept = filter_nb2_closed_for_stats(rows)
                self.assertEqual(len(kept), 2)
                self.assertEqual(int(kept[0]["closed_at"]), 1_000)
            finally:
                config.PAPER_SQLITE_PATH = old


if __name__ == "__main__":
    unittest.main()