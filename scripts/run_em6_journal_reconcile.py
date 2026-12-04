#!/usr/bin/env python3
"""Один раз: журнал закрытых ↔ Bybit после сброса статистики."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.closed_sync import reconcile_journal_with_exchange
from signal_engine.live.em6_bybit.history import (
    invalidate_closed_cache,
    load_closed_for_dashboard,
    resolve_stats_since_ms,
    summary_from_closed,
    sync_closed_journal_from_exchange,
)
from signal_engine.live.em6_bybit.nb2_store import Nb2Store
from signal_engine.live.em6_bybit.store import Em6BybitStore


def main() -> None:
    broker = Em6BybitBroker()
    store = Em6BybitStore()
    nb2 = Nb2Store()
    conn = store.open()
    try:
        n = reconcile_journal_with_exchange(broker, store, nb2, conn)
        print("reconcile_changes", n)
    finally:
        conn.close()
    invalidate_closed_cache()
    sync_closed_journal_from_exchange(broker, force=True)
    dash = load_closed_for_dashboard(broker, limit=500)
    s = summary_from_closed(dash)
    print("stats_since", resolve_stats_since_ms())
    print("closed_dashboard", len(dash), s)
    print("opens_exchange", len(broker.linear_positions()))


if __name__ == "__main__":
    main()