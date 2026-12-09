from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.nb1_m30_nw_line_exit import (
    m30_nw_close_against_open_side,
)


class TestNb1M30NwLineExit(unittest.TestCase):
    def test_close_against(self) -> None:
        nw = 1.0
        self.assertTrue(m30_nw_close_against_open_side("long", 0.99, nw))
        self.assertFalse(m30_nw_close_against_open_side("long", 1.01, nw))
        self.assertTrue(m30_nw_close_against_open_side("short", 1.01, nw))
        self.assertFalse(m30_nw_close_against_open_side("short", 0.99, nw))
        self.assertFalse(m30_nw_close_against_open_side("long", 1.0, nw))


if __name__ == "__main__":
    unittest.main()