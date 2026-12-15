"""НВ2: очередь претендентов EMA200 HTF (4h)."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.nb2_entry import nv2_pretender_queue


class TestNv2PretenderQueue(unittest.TestCase):
    def test_merges_short_long_skips_open(self) -> None:
        short = [{"symbol": "A", "side": "short"}, {"symbol": "B", "side": "short"}]
        long_rows = [{"symbol": "C", "side": "long"}]
        q = nv2_pretender_queue(short, long_rows, skip_symbols={"B"})
        syms = [r["symbol"] for r in q]
        self.assertEqual(syms, ["A", "C"])

    def test_dedupe_symbol(self) -> None:
        short = [{"symbol": "X", "side": "short"}]
        long_rows = [{"symbol": "X", "side": "long"}]
        q = nv2_pretender_queue(short, long_rows, skip_symbols=set())
        self.assertEqual(len(q), 1)


if __name__ == "__main__":
    unittest.main()