"""EM6 Bybit demo: закрыть убыточные позиции на бирже и обнулить закрытый журнал."""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.store import Em6BybitStore

log = logging.getLogger(__name__)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if not config.em6_bybit_enabled():
        log.error("EM6 Bybit disabled")
        return 1
    broker = Em6BybitBroker()
    if not broker.configured():
        log.error("EM6 broker not configured")
        return 1
    store = Em6BybitStore()
    conn = store.open()
    closed = 0
    try:
        positions = broker.linear_positions()
    except Exception:
        log.exception("positions")
        return 1
    losers = [
        p
        for p in positions
        if float(p.get("size") or 0) > 0
        and float(p.get("unrealised_pnl") or 0) < -1e-6
    ]
    log.info("step 1/2: closing %s losing position(s) on exchange", len(losers))
    for p in losers:
        sym = str(p.get("symbol") or "")
        side = str(p.get("side") or "").lower()
        qty = float(p.get("size") or p.get("qty") or 0)
        pnl = float(p.get("unrealised_pnl") or 0)
        link = f"e6b-loser-{sym}-{int(time.time()*1000)}"[:36]
        try:
            resp = broker.close_market(sym, side, qty, link)
            if resp.get("retCode") in (0, "0", None):
                log.info("closed loser %s %s pnl=%.4f", sym, side, pnl)
                closed += 1
            else:
                log.warning("close %s failed: %s", sym, resp)
        except Exception:
            log.exception("close %s", sym)
    remaining = [
        p
        for p in broker.linear_positions()
        if float(p.get("unrealised_pnl") or 0) < -1e-6
    ]
    if remaining:
        log.warning("still losing positions: %s", [p.get("symbol") for p in remaining])
    log.info("step 2/2: purge EM6 demo closed journal (stats)")
    nt, ns = store.purge_closed_journal(conn)
    log.info(
        "done: exchange losers closed=%s; journal trades=%s stats_rows=%s",
        closed,
        nt,
        ns,
    )
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())