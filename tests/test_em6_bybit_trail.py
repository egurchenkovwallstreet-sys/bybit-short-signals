"""EMA6 Bybit: trailing-only лестница."""

from __future__ import annotations

import unittest
from unittest import mock

import config
from signal_engine.live.em6_bybit.stops import (
    em6_bybit_active_trail_roe_pct,
    em6_bybit_initial_trail_roe_pct,
    em6_bybit_ladder_trail_gap_candidate,
    em6_bybit_next_trail_milestone,
    infer_trail_ladder_step,
    normalize_locked_trail_gap,
    trail_roe_pct_from_trailing_distance,
    trailing_stop_distance_price,
)


class TestEm6BybitTrail(unittest.TestCase):
    def setUp(self) -> None:
        self._nw_off = mock.patch.object(config, "em6_bybit_use_nw_smoother", return_value=False)
        self._nw_off.start()

    def tearDown(self) -> None:
        self._nw_off.stop()

    def test_wide_before_10(self) -> None:
        self.assertAlmostEqual(em6_bybit_ladder_trail_gap_candidate(5.0), 15.0)

    def test_be_at_20(self) -> None:
        self.assertAlmostEqual(em6_bybit_ladder_trail_gap_candidate(20.0), 15.0)

    def test_tight_at_50(self) -> None:
        self.assertAlmostEqual(em6_bybit_ladder_trail_gap_candidate(50.0), 10.0)

    def test_milestone_once_per_step(self) -> None:
        self.assertEqual(em6_bybit_next_trail_milestone(19.0, 0), None)
        arm = config.em6_bybit_trail_be_arm_roe()
        self.assertEqual(em6_bybit_next_trail_milestone(arm, 0), (1, 15.0))
        self.assertEqual(em6_bybit_next_trail_milestone(arm, 1), (2, 15.0))
        self.assertEqual(em6_bybit_next_trail_milestone(50.0, 2), (3, 10.0))

    def test_locked_gap_display(self) -> None:
        self.assertAlmostEqual(
            em6_bybit_active_trail_roe_pct(5.0, locked_trail_gap_roe=15.0),
            15.0,
        )

    def test_normalize_legacy_lock(self) -> None:
        self.assertAlmostEqual(normalize_locked_trail_gap(5.0), 15.0)
        self.assertAlmostEqual(normalize_locked_trail_gap(15.0), 15.0)
        self.assertAlmostEqual(normalize_locked_trail_gap(10.0), 10.0)

    def test_infer_step(self) -> None:
        self.assertEqual(infer_trail_ladder_step(15.0, 25.0), 1)
        self.assertEqual(infer_trail_ladder_step(10.0, 55.0), 1)


class TestEm6NwSmootherTrail(unittest.TestCase):
    def setUp(self) -> None:
        self._nw_on = mock.patch.object(config, "em6_bybit_use_nw_smoother", return_value=True)
        self._nw_on.start()

    def tearDown(self) -> None:
        self._nw_on.stop()

    def test_gap_by_peak(self) -> None:
        from signal_engine.live.em6_bybit.stops import em6_bybit_smoother_trail_gap_for_max_roe

        self.assertAlmostEqual(em6_bybit_smoother_trail_gap_for_max_roe(-3.0), 0.0)
        self.assertAlmostEqual(em6_bybit_smoother_trail_gap_for_max_roe(0.0), 0.0)
        self.assertAlmostEqual(em6_bybit_smoother_trail_gap_for_max_roe(19.0), 0.0)
        self.assertAlmostEqual(em6_bybit_smoother_trail_gap_for_max_roe(24.0), 0.0)
        self.assertAlmostEqual(em6_bybit_smoother_trail_gap_for_max_roe(25.0), 20.0)
        self.assertAlmostEqual(em6_bybit_smoother_trail_gap_for_max_roe(55.0), 15.0)
        self.assertAlmostEqual(em6_bybit_smoother_trail_gap_for_max_roe(75.0), 10.0)

    def test_infer_nw_smoother_ladder(self) -> None:
        self.assertEqual(infer_trail_ladder_step(20.0, 25.0), 1)
        self.assertEqual(infer_trail_ladder_step(15.0, 55.0), 2)
        self.assertEqual(infer_trail_ladder_step(10.0, 75.0), 3)
        self.assertEqual(infer_trail_ladder_step(0.0, 0.0), 0)

    def test_smoother_next_milestone(self) -> None:
        self.assertEqual(em6_bybit_next_trail_milestone(-5.0, 0), None)
        self.assertEqual(em6_bybit_next_trail_milestone(0.0, 0), None)
        self.assertEqual(em6_bybit_next_trail_milestone(25.0, 0), (1, 20.0))
        self.assertEqual(em6_bybit_next_trail_milestone(55.0, 1), (2, 15.0))
        self.assertEqual(em6_bybit_next_trail_milestone(75.0, 2), (3, 10.0))
        self.assertEqual(em6_bybit_next_trail_milestone(30.0, 3), None)

    def test_trail_distance_roundtrip(self) -> None:
        mark = 0.021359
        dist = trailing_stop_distance_price(mark, 15.0)
        back = trail_roe_pct_from_trailing_distance(mark, dist)
        self.assertAlmostEqual(back, 15.0, places=1)

    def test_thresholds(self) -> None:
        self.assertAlmostEqual(config.em6_bybit_be_plus_arm_roe(), 12.0)
        self.assertAlmostEqual(config.em6_bybit_smoother_trail_arm_roe(), 25.0)
        self.assertAlmostEqual(config.em6_bybit_trail_profit_arm_roe(), 20.0)
        self.assertAlmostEqual(config.em6_bybit_trail_tight_arm_roe(), 50.0)
        self.assertAlmostEqual(config.em6_bybit_trail_mid_dist_roe(), 15.0)
        self.assertAlmostEqual(em6_bybit_initial_trail_roe_pct(), 20.0)


if __name__ == "__main__":
    unittest.main()
