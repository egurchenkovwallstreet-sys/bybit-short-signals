#!/usr/bin/env python3
"""Остановка NB2: очистка nb2_trades, сброс кэша closed/UI (NB1 не трогаем)."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
import redis
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.history import invalidate_closed_cache
from signal_engine.live.em6_bybit.nb2_store import Nb2Store

log = logging.getLogger(__name__)


def _close_nb2_exchange_positions(broker: Em6BybitBroker, conn) -> None:
    import time

    store = Nb2Store()
    opens = store.all_open(conn)
    if not opens:
        return
    for row in opens:
        sym = str(row.get("symbol") or "")
        side = str(row.get("side") or "")
        qty = float(row.get("qty") or 0)
        if not sym or qty <= 0:
            continue
        link = f"e6b2-purge-{sym}-{int(time.time() * 1000)}"[:36]
        try:
            resp = broker.close_market(sym, side, qty, link)
            log.info(
                "close market %s %s qty=%s: %s",
                sym,
                side,
                qty,
                resp.get("retCode"),
            )
        except Exception:
            log.exception("close %s", sym)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    broker = Em6BybitBroker()
    store = Nb2Store()
    conn = store.open()
    try:
        if broker.api_available():
            _close_nb2_exchange_positions(broker, conn)
        n = store.purge_all(conn)
        log.info("purged nb2_trades rows: %s", n)
    finally:
        conn.close()
    invalidate_closed_cache()
    try:
        r = redis.Redis.from_url(config.REDIS_URL, decode_responses=True)
        r.delete(config.REDIS_EM6_SNAPSHOT_KEY)
        log.info("redis snapshot cleared: %s", config.REDIS_EM6_SNAPSHOT_KEY)
    except Exception:
        log.exception("redis clear")
    return 0


if __name__ == "__main__":
    sys.exit(main())