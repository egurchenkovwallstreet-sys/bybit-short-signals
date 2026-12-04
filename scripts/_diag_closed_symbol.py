#!/usr/bin/env python3
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))

import argparse
import config

from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.nb2_store import Nb2Store
from signal_engine.live.em6_bybit.store import Em6BybitStore


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("symbol", default="FUSDT", nargs="?")
    args = p.parse_args()
    sym = args.symbol
    b = Em6BybitBroker()
    print("api_available", b.api_available())
    ex = b.fetch_closed_pnl(sym, 0, limit=5)
    print("exchange_rows_symbol", len(ex))
    for row in ex[:3]:
        print("ex", row)
    bulk = b._fetch_closed_pnl_pages(start_ms=None, max_rows=100, symbol=None)
    hit = [r for r in bulk if str(r.get("symbol") or "") == sym]
    print("bulk_total", len(bulk), "sym_in_bulk", len(hit))
    if hit:
        print("bulk_sample", hit[0])
    for label, store in ("nb1", Em6BybitStore()), ("nb2", Nb2Store()):
        conn = store.open()
        try:
            r = conn.execute(
                """
                SELECT id, symbol, side, entry_price, opened_at, closed_at, pnl_usd, exit_reason, entry_order_id
                FROM """
                + ("em6_bybit_trades" if label == "nb1" else "nb2_trades")
                + """
                WHERE symbol=? AND status='closed'
                ORDER BY closed_at DESC LIMIT 3
                """,
                (sym,),
            ).fetchall()
            rows = [dict(x) for x in r]
            print(label, "journal", rows)
            for row in rows:
                if row.get("pnl_usd") is not None:
                    continue
                margin = float(config.em6_bybit_margin_usd())
                ep = float(row.get("entry_price") or 0)
                qty = margin * float(config.em6_bybit_leverage()) / ep if ep > 0 else 0
                est = b.close_pnl_from_executions(
                    sym,
                    str(row.get("side") or "long"),
                    entry_price=ep,
                    qty=qty,
                    margin=margin,
                    opened_ms=int(row.get("opened_at") or 0),
                    closed_ms=int(row.get("closed_at") or 0),
                )
                print("exec_est", row.get("id"), est)
        finally:
            conn.close()


if __name__ == "__main__":
    main()