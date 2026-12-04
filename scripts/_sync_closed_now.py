#!/usr/bin/env python3
"""Принудительный sync closed PnL с Bybit + счётчик пустых строк."""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.history import (
    invalidate_closed_cache,
    journal_closed_rows,
    sync_closed_journal_from_exchange,
)
from signal_engine.live.em6_bybit.nb2_stats import nb2_closed_rows

b = Em6BybitBroker()
n = sync_closed_journal_from_exchange(b, force=True)
invalidate_closed_cache()
nb1 = journal_closed_rows(limit=500)
nb2 = nb2_closed_rows(limit=500)
miss1 = sum(1 for r in nb1 if r.get("pnl_usd") is None)
miss2 = sum(1 for r in nb2 if r.get("pnl_usd") is None)
print("sync_updated", n)
print("nb1_closed", len(nb1), "missing_pnl", miss1)
print("nb2_closed", len(nb2), "missing_pnl", miss2)