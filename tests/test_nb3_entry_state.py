"""NB3 entry queue FSM."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.nb3_entry import (
    Nb3QueueState,
    Nb3StochBars,
    pretender_zone,
    update_nb3_queue_state,
)


class TestNb3EntryState(unittest.TestCase):
    def test_pretender_long_zone(self) -> None:
        z = pretender_zone(18, 19, 15, long_max=20, short_min=80)
        self.assertEqual(z, "long")

    def test_m3_exit_queues_await_m5(self) -> None:
        bars = Nb3StochBars(
            d_m3=22,
            d_m5=18,
            d_m15=17,
            prev_d_m3=19,
            prev_d_m5=18,
            bar_ts_m3=1000,
            bar_ts_m5=1000,
        )
        st = update_nb3_queue_state(
            None, bars, long_max=20, short_min=80, now_ms=1
        )
        self.assertEqual(st.phase, "await_m5")
        self.assertEqual(st.side, "long")
        self.assertEqual(st.m3_exit_bar_ts, 1000)

    def test_m5_exit_after_m3_arms_arrow(self) -> None:
        prev = Nb3QueueState(
            phase="await_m5",
            side="long",
            zone="long",
            m3_exit_bar_ts=1000,
        )
        bars = Nb3StochBars(
            d_m3=25,
            d_m5=22,
            d_m15=18,
            prev_d_m3=24,
            prev_d_m5=19,
            bar_ts_m3=2000,
            bar_ts_m5=1500,
        )
        st = update_nb3_queue_state(
            prev, bars, long_max=20, short_min=80, now_ms=2
        )
        self.assertEqual(st.phase, "await_arrow")
        self.assertEqual(st.m5_exit_bar_ts, 1500)

    def test_m3_reenter_all_zones_resets(self) -> None:
        prev = Nb3QueueState(
            phase="await_m5",
            side="long",
            zone="long",
            m3_exit_bar_ts=1000,
        )
        bars = Nb3StochBars(
            d_m3=18,
            d_m5=17,
            d_m15=16,
            prev_d_m3=22,
            prev_d_m5=17,
            bar_ts_m3=3000,
            bar_ts_m5=3000,
        )
        st = update_nb3_queue_state(
            prev, bars, long_max=20, short_min=80, now_ms=3
        )
        self.assertEqual(st.phase, "none")

    def test_m15_left_zone_clears(self) -> None:
        prev = Nb3QueueState(
            phase="await_m5",
            side="long",
            zone="long",
            m3_exit_bar_ts=1000,
        )
        bars = Nb3StochBars(
            d_m3=25,
            d_m5=18,
            d_m15=30,
            prev_d_m3=24,
            prev_d_m5=18,
            bar_ts_m3=2000,
            bar_ts_m5=2000,
        )
        st = update_nb3_queue_state(
            prev, bars, long_max=20, short_min=80, now_ms=4
        )
        self.assertEqual(st.phase, "none")


if __name__ == "__main__":
    unittest.main()