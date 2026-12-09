"""EMA6 closed history merge."""

from __future__ import annotations

import unittest

from unittest.mock import patch

from signal_engine.live.em6_bybit.history import (
    _exchange_row_matches_strategy,
    enrich_exchange_with_journal,
    enrich_journal_with_exchange,
    filter_exchange_closed_rows,
    merge_closed_rows,
    merge_dashboard_closed,
    normalize_journal_closed,
    performance_periods,
    sort_closed_trades_rows,
    summary_from_closed,
    _journal_row_is_current_strategy,
)


class TestEm6ClosedHistory(unittest.TestCase):
    def test_merge_prefers_exchange(self) -> None:
        journal = [
            {
                "symbol": "X",
                "closed_at": 100,
                "entry_price": 1.0,
                "pnl_usd": 1.0,
                "source": "local",
                "exit_reason": "trailing_stop",
            }
        ]
        exchange = [
            {
                "symbol": "X",
                "closed_at": 100,
                "entry_price": 1.0,
                "pnl_usd": 2.0,
                "source": "bybit",
            }
        ]
        merged = merge_closed_rows(exchange, journal)
        self.assertEqual(len(merged), 2)
        bybit_rows = [r for r in merged if r.get("source") == "bybit"]
        self.assertEqual(len(bybit_rows), 1)
        self.assertEqual(bybit_rows[0]["pnl_usd"], 2.0)

    def test_summary(self) -> None:
        rows = [{"pnl_usd": 5}, {"pnl_usd": -1}]
        s = summary_from_closed(rows)
        self.assertEqual(s["closed_trades"], 2)
        self.assertEqual(s["win_rate"], 50.0)
        self.assertEqual(s["total_pnl_closed"], 4.0)

    def test_enrich_journal_reason_only(self) -> None:
        exchange = [
            {
                "symbol": "BTCUSDT",
                "closed_at": 1000,
                "entry_price": 100.0,
                "pnl_usd": 3.5,
                "source": "bybit",
                "exit_reason": "exchange",
            }
        ]
        journal = [
            {
                "symbol": "BTCUSDT",
                "side": "long",
                "closed_at": 1000,
                "entry_price": 100.0,
                "pnl_usd": 1.0,
                "exit_reason": "trailing_stop",
                "source": "local",
            }
        ]
        exchange[0]["side"] = "long"
        out = enrich_exchange_with_journal(exchange, journal)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["pnl_usd"], 3.5)
        self.assertEqual(out[0]["exit_reason"], "exchange")

    def test_journal_only_enrichment(self) -> None:
        exchange = [
            {
                "symbol": "ETHUSDT",
                "closed_at": 2000,
                "entry_price": 50.0,
                "pnl_usd": 4.0,
                "leverage": 10,
                "margin": 50,
                "source": "bybit",
            },
            {
                "symbol": "OLDUSDT",
                "closed_at": 3000,
                "entry_price": 1.0,
                "pnl_usd": 99.0,
                "leverage": 10,
                "margin": 50,
                "source": "bybit",
            },
        ]
        journal = [
            {
                "symbol": "ETHUSDT",
                "side": "long",
                "closed_at": 1990,
                "entry_price": 50.0,
                "pnl_usd": 1.0,
                "exit_reason": "trailing_stop",
                "source": "local",
            }
        ]
        exchange[0]["side"] = "long"
        out = enrich_journal_with_exchange(journal, exchange)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["symbol"], "ETHUSDT")
        self.assertEqual(out[0]["pnl_usd"], 4.0)

    def test_enrich_matches_side_and_nearest_close(self) -> None:
        journal = [
            {
                "symbol": "IRYSUSDT",
                "side": "long",
                "closed_at": 2000,
                "entry_price": 0.010302,
                "pnl_usd": 2.39,
                "exit_reason": "trailing_stop",
                "source": "local",
            }
        ]
        exchange = [
            {
                "symbol": "IRYSUSDT",
                "side": "short",
                "closed_at": 1990,
                "entry_price": 0.010302,
                "pnl_usd": -0.58,
                "roe_pct": -1.16,
                "exit_price": 0.010315,
                "source": "bybit",
                "exit_reason": "exchange",
            },
            {
                "symbol": "IRYSUSDT",
                "side": "long",
                "closed_at": 2005,
                "entry_price": 0.010302,
                "pnl_usd": 2.3905,
                "roe_pct": 4.73,
                "exit_price": 0.010351,
                "source": "bybit",
                "exit_reason": "exchange",
            },
        ]
        out = enrich_journal_with_exchange(journal, exchange)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["side"], "long")
        self.assertAlmostEqual(float(out[0]["pnl_usd"]), 2.3905, places=3)
        self.assertEqual(out[0]["exit_reason"], "exchange")

    def test_journal_strategy_filter(self) -> None:
        stats = 1000
        self.assertFalse(
            _journal_row_is_current_strategy(
                {
                    "entry_order_id": "manual-1",
                    "opened_at": 2000,
                    "entry_json": '{"entry_mode":"ema60"}',
                },
                stats,
            )
        )
        self.assertFalse(
            _journal_row_is_current_strategy(
                {"entry_order_id": "e6b-1", "opened_at": 500}, stats
            )
        )
        self.assertTrue(
            _journal_row_is_current_strategy(
                {"entry_order_id": "e6b-1", "opened_at": 2000}, stats
            )
        )

    def test_sort_closed_trades(self) -> None:
        rows = [
            {"symbol": "B", "closed_at": 100, "entry_price": 1, "pnl_usd": 1},
            {"symbol": "A", "closed_at": 200, "entry_price": 1, "pnl_usd": 2},
            {"symbol": "C", "closed_at": 100, "entry_price": 2, "pnl_usd": 0},
        ]
        out = sort_closed_trades_rows(rows)
        self.assertEqual([r["symbol"] for r in out], ["A", "B", "C"])

    def test_normalize_journal_closed_keeps_nw_signal(self) -> None:
        row = normalize_journal_closed(
            {
                "id": 7,
                "symbol": "YBONUSDT",
                "side": "long",
                "entry_price": 0.07,
                "entry_order_id": "e6b-YB-1",
                "entry_json": '{"signal_bar_ts": 1733324400000, "entry_mode": "nw_smoother"}',
                "pnl_usd": 1.5,
                "roe_pct": 3.0,
                "closed_at": 1733330000000,
            }
        )
        self.assertEqual(row["signal_bar_ts"], 1733324400000)
        self.assertEqual(row["entry_json"]["entry_mode"], "nw_smoother")

    def test_dashboard_merge_includes_exchange_bot_rows(self) -> None:
        journal = [
            {
                "symbol": "AAAUSDT",
                "side": "short",
                "closed_at": 2000,
                "entry_price": 1.0,
                "pnl_usd": -1.0,
                "entry_order_id": "e6b-AAA-1",
                "source": "local",
            }
        ]
        exchange = [
            {
                "symbol": "AAAUSDT",
                "side": "short",
                "closed_at": 2000,
                "entry_price": 1.0,
                "pnl_usd": -1.1,
                "source": "bybit",
                "leverage": 10,
                "margin": 50,
            },
            {
                "symbol": "BBBUSDT",
                "closed_at": 3000,
                "entry_price": 2.0,
                "pnl_usd": 4.0,
                "source": "bybit",
                "leverage": 10,
                "margin": 50,
            },
        ]
        out = merge_dashboard_closed(journal, exchange, broker=None)
        syms = {r["symbol"] for r in out}
        self.assertIn("AAAUSDT", syms)
        self.assertIn("BBBUSDT", syms)
        aaa = next(r for r in out if r["symbol"] == "AAAUSDT")
        self.assertEqual(aaa["pnl_usd"], -1.1)

    def test_performance_closed_pnl_not_inflated_by_unrealized(self) -> None:
        closed = [
            {
                "closed_at": 2_000_000,
                "pnl_usd": 10.0,
                "source": "bybit",
            }
        ]
        perf = performance_periods(
            closed,
            wallet_usdt=10_000.0,
            unrealized=50.0,
            now_ms=2_100_000,
            stats_epoch_ms=0,
            wallet_baseline_usd=10_000.0,
            wallet_equity_usd=10_060.0,
        )
        self.assertEqual(perf["day"]["pnl_usd"], 10.0)
        self.assertEqual(perf["total"]["realized_pnl_usd"], 10.0)
        self.assertEqual(perf["total"]["pnl_usd"], 60.0)
        self.assertEqual(perf["total"]["session_pnl_usd"], 60.0)

    def test_performance_calendar_includes_current_unrealized(self) -> None:
        closed = [
            {
                "closed_at": 2_000_000,
                "pnl_usd": 10.0,
                "source": "bybit",
            }
        ]
        perf = performance_periods(
            closed,
            wallet_usdt=10_000.0,
            unrealized=12.0,
            now_ms=2_100_000,
            stats_epoch_ms=0,
            wallet_equity_usd=10_012.0,
            period_unreal_open={"day": 0.0, "week": 0.0, "month": 0.0},
        )
        self.assertEqual(perf["day"]["realized_pnl_usd"], 10.0)
        self.assertEqual(perf["day"]["pnl_usd"], 22.0)
        self.assertEqual(perf["day"]["unrealised_pnl_usd"], 12.0)

    def test_exchange_match_since_reset_ignores_margin_size(self) -> None:
        row = {
            "closed_at": 2_000_000,
            "leverage": 10.0,
            "entry_price": 1.0,
            "qty": 10_000.0,
        }
        with patch(
            "signal_engine.live.em6_bybit.history.resolve_stats_since_ms",
            return_value=1_000_000,
        ):
            self.assertTrue(_exchange_row_matches_strategy(row))

    def test_exchange_filter_since_and_margin(self) -> None:
        rows = [
            {"closed_at": 500, "leverage": 10, "margin": 50, "pnl_usd": 1},
            {"closed_at": 2000, "leverage": 10, "margin": 50, "pnl_usd": 2},
            {"closed_at": 2000, "leverage": 20, "margin": 50, "pnl_usd": 3},
        ]
        out = filter_exchange_closed_rows(rows, 1000)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["pnl_usd"], 2)


if __name__ == "__main__":
    unittest.main()
