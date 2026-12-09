#!/usr/bin/env python3
"""Полный сброс журнала НВ: NB1+NB2 open/closed, stats, entry_research; baseline кошелька."""
from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
import redis
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.history import (
    invalidate_closed_cache,
    snap_period_equity_baselines,
)
from signal_engine.live.em6_bybit.nb2_store import Nb2Store
from signal_engine.live.em6_bybit.store import Em6BybitStore

log = logging.getLogger(__name__)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    wallet_baseline: float | None = None
    broker = Em6BybitBroker()
    if broker.api_available():
        try:
            positions = broker.linear_positions()
            n_ex = len([p for p in positions if float(p.get("size") or 0) > 0])
            if n_ex:
                log.warning(
                    "На бирже ещё %s открытых позиций — журнал всё равно обнуляем",
                    n_ex,
                )
            w = broker.wallet_usdt()
            wallet_baseline = float(w.get("wallet_balance_usdt") or w.get("equity") or 0)
        except Exception:
            log.exception("wallet/positions read")

    store = Em6BybitStore()
    nb2 = Nb2Store()
    conn = store.open()
    cn = nb2.open()
    try:
        n_nb1, n_stats = store.purge_all_journal(
            conn, wallet_baseline_usd=wallet_baseline
        )
        n_nb2 = nb2.purge_all(cn)
        reset_ms = store.get_meta(conn, "stats_reset_ms")
        log.info(
            "purged nb1_trades=%s trade_stats=%s nb2_trades=%s stats_reset_ms=%s baseline=%s",
            n_nb1,
            n_stats,
            n_nb2,
            reset_ms,
            wallet_baseline,
        )
    finally:
        cn.close()
        conn.close()

    invalidate_closed_cache()
    if wallet_baseline and wallet_baseline > 0:
        period_keys = snap_period_equity_baselines(wallet_baseline)
        if period_keys:
            log.info("period equity baselines reset to %.2f (%s keys)", wallet_baseline, len(period_keys))

    try:
        r = redis.Redis.from_url(config.REDIS_URL, decode_responses=True)
        r.delete(config.REDIS_EM6_SNAPSHOT_KEY)
        log.info("redis snapshot key deleted: %s", config.REDIS_EM6_SNAPSHOT_KEY)
    except Exception:
        log.exception("redis clear")

    return 0


if __name__ == "__main__":
    sys.exit(main())