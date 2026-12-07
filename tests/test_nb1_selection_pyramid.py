import unittest

from signal_engine.live.em6_bybit.nb1_selection_pyramid import (
    Nb1PyramidBatch,
    Nb1PyramidState,
)


class Nb1PyramidTests(unittest.TestCase):
    def test_merge_and_snapshot(self) -> None:
        st = Nb1PyramidState()
        st.begin_watch_cycle(1_000)
        b = Nb1PyramidBatch()
        b.bump("universe", 100)
        b.bump("pass_flat", 40)
        b.drop("flat_m15", 60)
        b.add_symbol("pass_flat", {"symbol": "BTCUSDT"})
        st.merge_watch_batch(b)
        st.finish_watch_cycle(2_000)
        st.apply_entry_stats(
            {
                "counts": {"entry_scanned": 5, "entry_pret_ok": 2},
                "dropouts": {"no_m5_arrow": 2},
                "bar_open_ms": 999,
            },
            3_000,
        )
        snap = st.to_snapshot()
        self.assertEqual(snap["watch_steps"][0]["count"], 100)
        self.assertEqual(snap["watch_steps"][1]["count"], 40)
        self.assertTrue(any(d["reason"] == "flat_m15" for d in snap["watch_dropouts"]))
        self.assertEqual(len(snap["chart_panels"]), 3)


if __name__ == "__main__":
    unittest.main()