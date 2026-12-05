"""Watch universe: turnover24h filter."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from signal_engine.live.em6_bybit.rest_nw_universe import top_linear_usdt_symbols


class TestWatchUniverseTurnover(unittest.TestCase):
    def test_min_turnover_filters_and_caps_top_n(self) -> None:
        http = MagicMock()
        http.get_tickers.return_value = {
            "result": {
                "list": [
                    {"symbol": "LOWUSDT", "turnover24h": "500000"},
                    {"symbol": "MIDUSDT", "turnover24h": "1500000"},
                    {"symbol": "HIUSDT", "turnover24h": "9000000"},
                    {"symbol": "BTCUSDT", "turnover24h": "50000000"},
                ]
            }
        }
        out = top_linear_usdt_symbols(http, limit=2, min_turnover_usdt=1_000_000)
        self.assertEqual(out, ["BTCUSDT", "HIUSDT"])


if __name__ == "__main__":
    unittest.main()