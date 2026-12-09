#!/usr/bin/env python3
"""Top-200 linear USDT by turnover, stablecoins excluded."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.research.db import init_schema
from signal_engine.research.nv_config import UNIVERSE_SIZE
from signal_engine.research.universe import save_snapshot


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--init", action="store_true", help="create schema if missing")
    p.add_argument("--note", default="manual seed")
    args = p.parse_args()
    if args.init:
        init_schema()
    broker = Em6BybitBroker()
    if not broker.configured():
        print("Bybit client not configured on this host")
        return 1
    snap_id, n = save_snapshot(broker._client(), note=args.note)  # noqa: SLF001
    print(f"universe_snapshot id={snap_id} symbols={n} (target {UNIVERSE_SIZE})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())