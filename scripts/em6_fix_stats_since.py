#!/usr/bin/env python3
"""Перезаписать stats_since_ms (например на старт с $24k)."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.live.em6_bybit.history import invalidate_closed_cache
from signal_engine.live.em6_bybit.store import Em6BybitStore


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--hours-ago", type=float, default=25.0)
    p.add_argument("--ms", type=int, default=0, help="абсолютная метка ms")
    args = p.parse_args()
    if args.ms > 0:
        since = args.ms
    else:
        since = int(time.time() * 1000) - int(args.hours_ago * 3_600_000)
    store = Em6BybitStore()
    conn = store.open()
    store.set_meta(conn, "stats_since_ms", str(since))
    conn.commit()
    conn.close()
    invalidate_closed_cache()
    print("stats_since_ms", since)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())