"""EM6 Bybit: только e6b- + signal_bar_ts в журнале; adopt exchange по умолчанию выкл."""

from __future__ import annotations

import unittest

import config
from signal_engine.live.em6_bybit.strategy import Em6BybitStrategy


class TestEm6BybitRuleEntry(unittest.TestCase):
    def test_recover_adopt_default_off(self) -> None:
        self.assertFalse(config.em6_bybit_recover_adopt_exchange())

    def test_entry_scan_repaint_off(self) -> None:
        self.assertFalse(config.em6_bybit_nw_entry_repaint())

    def test_rule_journal_requires_e6b_and_signal(self) -> None:
        row = {
            "entry_order_id": "e6b-SPX-1",
            "entry_json": '{"signal_bar_ts": 1796383500000}',
        }
        self.assertTrue(Em6BybitStrategy._is_rule_based_journal_open(row))

    def test_exchange_sync_journal_invalid(self) -> None:
        row = {"entry_order_id": "exchange_sync", "entry_json": "{}"}
        self.assertFalse(Em6BybitStrategy._is_rule_based_journal_open(row))

    def test_reject_keeps_journal_while_exchange_open(self) -> None:
        st = Em6BybitStrategy()
        row = {"id": 1, "entry_order_id": "exchange_sync", "entry_json": "{}"}

        class _B:
            def configured(self):
                return True

            def position_by_symbol(self, sym):
                return {"size": 100.0}

        st.broker = _B()  # type: ignore[assignment]
        self.assertFalse(st._reject_invalid_journal_open("IOTAUSDT", row))

    def test_skip_stale_candidate_same_signal_bar(self) -> None:
        st = Em6BybitStrategy()
        st._acted_signal_bar["AAAUSDT"] = 1000
        self.assertTrue(
            st._skip_stale_candidate_view({"symbol": "AAAUSDT", "signal_bar_ts": 1000})
        )
        self.assertFalse(
            st._skip_stale_candidate_view({"symbol": "AAAUSDT", "signal_bar_ts": 2000})
        )


if __name__ == "__main__":
    unittest.main()