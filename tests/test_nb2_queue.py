"""NB2 unified candidate queue (4TF before 3TF)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from signal_engine.live.em6_bybit.nb2_entry import (
    NB2_TIER_QUAD,
    NB2_TIER_TRIPLE,
    nb2_stoch_candidates,
    nb2_unified_queue,
)


def _watch(sym: str, phase: str, side: str = "long") -> MagicMock:
    w = MagicMock()
    w.symbol = sym
    w.phase = phase
    w.side = side
    w.close = 1.0
    w.entry_filters = {}
    w.to_view.return_value = {"symbol": sym, "side": side, "phase": phase}
    return w


class TestNb2Queue(unittest.TestCase):
    def test_quad_before_triple(self) -> None:
        triple = {"A": _watch("A", "triple_stoch_watch"), "B": _watch("B", "triple_stoch_watch")}
        quad = {"A": _watch("A", "quad_stoch_watch"), "C": _watch("C", "quad_stoch_watch")}
        q = nb2_unified_queue(triple, quad, skip_symbols=set())
        syms = [sym for _t, w in q for sym in [w.symbol]]
        self.assertEqual(syms, ["A", "C", "B"])
        self.assertEqual(q[0][0], NB2_TIER_QUAD)
        self.assertEqual(q[2][0], NB2_TIER_TRIPLE)

    def test_skip_open_symbol(self) -> None:
        triple = {"X": _watch("X", "triple_stoch_watch")}
        quad: dict = {}
        self.assertEqual(nb2_unified_queue(triple, quad, skip_symbols={"X"}), [])

    def test_stoch_candidates_carry_tier(self) -> None:
        w = _watch("Z", "quad_stoch_watch", "short")
        q = [(NB2_TIER_QUAD, w)]
        cands = nb2_stoch_candidates(q)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0].symbol, "Z")
        self.assertEqual(cands[0].entry_filters.get("nb2_tier"), NB2_TIER_QUAD)
        self.assertEqual(cands[0].entry_filters.get("nb2_phase"), "quad_stoch_watch")


if __name__ == "__main__":
    unittest.main()