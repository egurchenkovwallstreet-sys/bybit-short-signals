"""Открытая позиция в UI: время с биржи, без старого signal_bar из журнала."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.board import (
    _display_opened_at_ms,
    _merge_open_with_engine,
    _strip_stale_open_meta,
)


class TestEm6BoardOpenMerge(unittest.TestCase):
    def test_opened_at_is_exchange_created_time(self) -> None:
        ex_ms = 1_796_400_000_000
        merged = _merge_open_with_engine(
            [
                {
                    "symbol": "HLUUSDT",
                    "side": "short",
                    "opened_at": ex_ms,
                    "entry_price": 1.0,
                }
            ],
            [
                {
                    "symbol": "HLUUSDT",
                    "opened_at": 1_796_382_360_000,
                    "signal_bar_ts": 1_760_000_000_000,
                    "entry_order_id": "e6b-HLU-1",
                    "entry_json": {
                        "signal_bar_ts": 1_760_000_000_000,
                        "exchange_opened_ms": 1_760_000_000_000,
                    },
                }
            ],
        )
        self.assertEqual(len(merged), 1)
        row = merged[0]
        self.assertEqual(row["opened_at"], 1_796_382_360_000)
        self.assertEqual(row["opened_at_exchange"], ex_ms)
        self.assertNotIn("signal_bar_ts", row)

    def test_display_prefers_bot_when_exchange_stale(self) -> None:
        ex = 1_760_000_000_000
        bot = 1_796_382_360_000
        self.assertEqual(_display_opened_at_ms(ex, bot), bot)

    def test_strip_stale_signal_keeps_recent(self) -> None:
        ex_ms = 1_796_400_000_000
        sb = ex_ms - 5 * 60_000
        row = {"signal_bar_ts": sb, "entry_json": {"signal_bar_ts": sb}}
        _strip_stale_open_meta(row, ex_ms)
        self.assertEqual(row.get("signal_bar_ts"), sb)


if __name__ == "__main__":
    unittest.main()