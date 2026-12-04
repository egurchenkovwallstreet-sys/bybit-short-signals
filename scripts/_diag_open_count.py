#!/usr/bin/env python3
"""Сравнение открытых позиций: Bybit vs журнал vs Redis."""
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))

import config
import redis
from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.live.em6_bybit.nb2_store import Nb2Store
from signal_engine.live.em6_bybit.store import Em6BybitStore


def main() -> None:
    b = Em6BybitBroker()
    print("api_available", b.api_available())
    plist = []
    if b.api_available():
        try:
            raw = b._client().get_positions(
                category="linear", settleCoin="USDT", limit=200
            )
            print("get_positions_retCode", raw.get("retCode"), raw.get("retMsg"))
            plist = [
                p
                for p in (raw.get("result") or {}).get("list") or []
                if float(p.get("size") or 0) != 0
            ]
            linear = b.linear_positions()
            print("linear_positions_helper", len(linear))
        except Exception as e:
            print("exchange_err", e)
    print("exchange_open", len(plist))

    from signal_engine.live.em6_bybit.board import merge_public_snapshot
    import redis as redis_mod

    merged = merge_public_snapshot(engine_cache=None)
    m = merged.get("summary") or {}
    print(
        "merge_ui",
        {
            "open_trades": m.get("open_trades"),
            "nb1": m.get("nb1_open_trades"),
            "nb2": m.get("nb2_open_trades"),
            "data_source": m.get("data_source"),
        },
    )
    print("merge_nb1_rows", len(merged.get("open_trades") or []))
    print("merge_nb2_rows", len(merged.get("nb2_open_trades") or []))

    r = redis.Redis.from_url(config.REDIS_URL, decode_responses=True)
    snap = json.loads(r.get("em6_bybit:snapshot") or "{}")
    o1 = snap.get("open_trades") or []
    o2 = snap.get("nb2_open_trades") or []
    print("redis_nb1_open", len(o1))
    print("redis_nb2_open", len(o2))
    sm = snap.get("summary") or {}
    print(
        "redis_summary",
        {
            k: sm.get(k)
            for k in (
                "open_trades",
                "nb1_open_trades",
                "nb2_open_trades",
                "exchange_open_positions",
            )
        },
    )

    s = Em6BybitStore()
    n = Nb2Store()
    cs = s.open()
    cn = n.open()
    try:
        j1 = list(s.all_open(cs))
        j2 = list(n.all_open(cn))
        print("journal_nb1", len(j1), "journal_nb2", len(j2), "total", len(j1) + len(j2))
    finally:
        cs.close()
        cn.close()

    ex_syms = {str(p.get("symbol") or "") for p in plist}
    j_syms = {str(x.get("symbol") or "") for x in o1 + o2}
    ex_only = sorted(ex_syms - j_syms)
    j_only = sorted(j_syms - ex_syms)
    print("exchange_only_count", len(ex_only))
    print("journal_only_count", len(j_only))
    if ex_only:
        print("exchange_only_symbols", ex_only[:25])
    if j_only:
        print("journal_only_symbols", j_only[:25])


if __name__ == "__main__":
    main()