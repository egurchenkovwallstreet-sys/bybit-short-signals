"""Entry time from executions, not stale createdTime."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from signal_engine.live.em6_bybit.broker import Em6BybitBroker


class TestEm6OpenEntryFill(unittest.TestCase):
    def test_matches_latest_buy_at_avg(self) -> None:
        b = Em6BybitBroker()
        fake = MagicMock()
        fake.get_executions.return_value = {
            "result": {
                "list": [
                    {
                        "execType": "Trade",
                        "side": "Buy",
                        "execPrice": "0.07057",
                        "execQty": "7098.3",
                        "execTime": "1796399837506",
                    },
                    {
                        "execType": "Trade",
                        "side": "Buy",
                        "execPrice": "0.0687",
                        "execQty": "7268.5",
                        "execTime": "1796300173659",
                    },
                ]
            }
        }
        with patch.object(b, "_client", return_value=fake):
            t = b.entry_fill_ms_for_open_position(
                "YBUSDT", "long", 0.07057, 7098.3
            )
        self.assertEqual(t, 1796399837506)


if __name__ == "__main__":
    unittest.main()