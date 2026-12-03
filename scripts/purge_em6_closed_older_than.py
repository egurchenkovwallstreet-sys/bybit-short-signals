#!/usr/bin/env python3
"""Удалить из журнала EM6/NW закрытые сделки старше N часов."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from signal_engine.live.em6_bybit.history import invalidate_closed_cache  # noqa: E402
from signal_engine.live.em6_bybit.store import Em6BybitStore  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument(
        "--hours",
        type=float,
        default=float(config.em6_bybit_closed_retention_hours()),
        help="Удалить закрытые с closed_at раньше чем (now - hours)",
    )
    args = p.parse_args()
    hours = max(0.1, float(args.hours))
    before_ms = int(time.time() * 1000) - int(hours * 3_600_000)
    store = Em6BybitStore()
    conn = store.open()
    try:
        n_trades, n_stats = store.purge_closed_older_than(conn, before_ms)
    finally:
        conn.close()
    invalidate_closed_cache()
    print(
        f"purge_closed_older_than: hours={hours} before_ms={before_ms} "
        f"trades={n_trades} stats={n_stats}"
    )


if __name__ == "__main__":
    main()