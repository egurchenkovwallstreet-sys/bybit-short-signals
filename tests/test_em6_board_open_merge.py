"""Открытая позиция в UI: время с биржи, без старого signal_bar из журнала."""

from __future__ import annotations

import unittest

from signal_engine.live.em6_bybit.board import (
    _combine_engine_and_journal_opens,
    _merge_open_with_engine,
    _split_snapshot_trades,
    _strip_stale_open_meta,
    row_is_nb2_trade,
    _same_physical_leg,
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
        self.assertEqual(row["entry_json"].get("entry_fill_ms"), 1_796_382_360_000)
        self.assertNotIn("signal_bar_ts", row)

    def test_journal_only_row_used_in_merge(self) -> None:
        ex_ms = 1_760_000_000_000
        journal_ms = 1_796_382_360_000
        merged = _merge_open_with_engine(
            [
                {
                    "symbol": "XPLUSDT",
                    "side": "short",
                    "opened_at": ex_ms,
                    "entry_price": 0.04592,
                }
            ],
            _combine_engine_and_journal_opens(
                [],
                [
                    {
                        "symbol": "XPLUSDT",
                        "side": "short",
                        "opened_at": journal_ms,
                        "entry_order_id": "exchange_sync",
                        "entry_json": {"entry_fill_ms": journal_ms},
                    }
                ],
            ),
        )
        self.assertEqual(merged[0]["opened_at"], journal_ms)

    def test_row_is_nb2_from_order_id(self) -> None:
        self.assertTrue(
            row_is_nb2_trade({"entry_order_id": "e6b2-BTCUSDT-1"})
        )
        self.assertFalse(row_is_nb2_trade({"entry_order_id": "e6b-BTCUSDT-1"}))

    def test_nb1_closed_reclassified_when_nb2_same_leg(self) -> None:
        entry = 8.556
        opened = 1_797_258_610_000
        legs = [
            {
                "symbol": "CLANKERUSDT",
                "side": "long",
                "entry_price": entry,
                "opened_at": opened,
            }
        ]
        nb1_closed = {
            "symbol": "CLANKERUSDT",
            "side": "long",
            "entry_price": entry,
            "opened_at": opened + 13_000,
            "entry_order_id": "e6b-CLANKERUSDT-1",
            "strategy_line": "nb1",
            "closed_at": opened + 3_600_000,
        }
        self.assertTrue(_same_physical_leg(nb1_closed, legs[0]))
        self.assertTrue(row_is_nb2_trade(nb1_closed, nb2_legs=legs))

    def test_split_snapshot_trades_moves_nb2_off_nb1_lists(self) -> None:
        payload = {
            "summary": {},
            "open_trades": [
                {"symbol": "AAA", "entry_order_id": "e6b-A-1"},
                {"symbol": "BBB", "entry_order_id": "e6b2-B-1"},
            ],
            "closed_trades": [
                {
                    "symbol": "CCC",
                    "entry_order_id": "e6b2-C-1",
                    "closed_at": 100,
                }
            ],
            "nb2_open_trades": [],
            "nb2_closed_trades": [],
        }
        _split_snapshot_trades(payload)
        self.assertEqual([r["symbol"] for r in payload["open_trades"]], ["AAA"])
        self.assertEqual([r["symbol"] for r in payload["nb2_open_trades"]], ["BBB"])
        self.assertEqual(payload["closed_trades"], [])
        self.assertEqual(
            [r["symbol"] for r in payload["nb2_closed_trades"]],
            ["CCC"],
        )

    def test_stale_max_roe_not_merged_without_journal_entry(self) -> None:
        merged = _merge_open_with_engine(
            [
                {
                    "symbol": "HYPEUSDT",
                    "side": "short",
                    "entry_price": 62.011,
                    "mark_price": 61.9,
                    "roe_pct": 1.8,
                    "max_roe": 2.0,
                    "min_roe": -0.5,
                    "margin": 50.0,
                    "leverage": 10,
                    "qty": 8.0,
                    "unrealised_pnl": 0.9,
                    "trailing_stop": 0.0,
                    "stop_loss": 63.8,
                }
            ],
            [
                {
                    "symbol": "HYPEUSDT",
                    "max_roe": 92.31,
                    "min_roe": -2.79,
                    "entry_order_id": "e6b-HYPE-1",
                    "entry_json": {"entry_fill_ms": 1_796_556_272_939},
                }
            ],
        )
        row = merged[0]
        self.assertLess(row["max_roe"], 10.0)

    def test_nb2_journal_max_roe_merged_when_entry_aligned(self) -> None:
        entry = 0.005849
        merged = _merge_open_with_engine(
            [
                {
                    "symbol": "TRUTHUSDT",
                    "side": "short",
                    "entry_price": entry,
                    "mark_price": entry * 0.98,
                    "roe_pct": 16.0,
                    "max_roe": 16.0,
                    "min_roe": -1.0,
                    "margin": 50.0,
                    "leverage": 10,
                    "qty": 850.0,
                    "unrealised_pnl": 8.0,
                    "trailing_stop": 0.0,
                    "stop_loss": 0.0062,
                }
            ],
            _combine_engine_and_journal_opens(
                [],
                [
                    {
                        "symbol": "TRUTHUSDT",
                        "side": "short",
                        "entry_price": entry,
                        "opened_at": 1_797_258_621_360,
                        "entry_order_id": "e6b2-TRUTH-1",
                        "max_roe": 44.5,
                        "min_roe": -2.0,
                        "source": "nb2_journal",
                        "entry_json": {"strategy_line": "nb2"},
                    }
                ],
            ),
        )
        row = merged[0]
        self.assertGreaterEqual(row["max_roe"], 44.0)
        self.assertGreater(row["max_roe"], row["roe_pct"])

    def test_stale_max_roe_not_merged_when_entry_differs(self) -> None:
        merged = _merge_open_with_engine(
            [
                {
                    "symbol": "HYPEUSDT",
                    "side": "short",
                    "entry_price": 62.011,
                    "mark_price": 61.9,
                    "roe_pct": 1.8,
                    "max_roe": 2.0,
                    "min_roe": -0.5,
                    "margin": 50.0,
                    "leverage": 10,
                    "qty": 8.0,
                    "unrealised_pnl": 0.9,
                    "trailing_stop": 0.0,
                    "stop_loss": 63.8,
                }
            ],
            [
                {
                    "symbol": "HYPEUSDT",
                    "entry_price": 61.054,
                    "max_roe": 92.31,
                    "min_roe": -2.79,
                    "entry_order_id": "e6b-HYPE-1",
                    "entry_json": {"entry_fill_ms": 1_796_556_272_939},
                }
            ],
        )
        row = merged[0]
        self.assertLess(row["max_roe"], 10.0)
        self.assertGreater(row["max_roe"], 0.0)

    def test_strip_stale_signal_keeps_recent(self) -> None:
        ex_ms = 1_796_400_000_000
        sb = ex_ms - 5 * 60_000
        row = {"signal_bar_ts": sb, "entry_json": {"signal_bar_ts": sb}}
        _strip_stale_open_meta(row, ex_ms)
        self.assertEqual(row.get("signal_bar_ts"), sb)


if __name__ == "__main__":
    unittest.main()