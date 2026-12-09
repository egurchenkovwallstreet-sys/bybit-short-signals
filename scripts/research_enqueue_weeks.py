#!/usr/bin/env python3
"""Enqueue jobs: each symbol × ISO week × TF (M5,M15,M30,1h,4h)."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.research.db import connect, latest_snapshot_id
from signal_engine.research.nv_config import TFS
from signal_engine.research.universe import symbols_for_snapshot
from signal_engine.research.weeks import iter_week_ids, week_bounds_ms


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--weeks", type=int, default=4, help="last N ISO weeks UTC")
    p.add_argument("--snapshot-id", type=int, default=0)
    p.add_argument("--symbols", type=int, default=0, help="limit symbols (0=all)")
    p.add_argument("--priority", type=int, default=0)
    args = p.parse_args()

    snap = args.snapshot_id or latest_snapshot_id()
    if not snap:
        print("no universe snapshot; run research_seed_universe.py first")
        return 1
    symbols = symbols_for_snapshot(snap)
    if args.symbols > 0:
        symbols = symbols[: args.symbols]

    week_ids = iter_week_ids(args.weeks)
    now = int(time.time() * 1000)
    inserted = 0
    conn = connect()
    try:
        for wid in week_ids:
            ws, we = week_bounds_ms(wid)
            for sym in symbols:
                for tf in TFS:
                    try:
                        conn.execute(
                            """
                            INSERT INTO job_queue (
                              snapshot_id, symbol, tf, week_id, week_start_ms, week_end_ms,
                              priority, status, created_at_ms, updated_at_ms
                            ) VALUES (?,?,?,?,?,?,?,'pending',?,?)
                            """,
                            (snap, sym, tf, wid, ws, we, args.priority, now, now),
                        )
                        inserted += 1
                    except Exception:
                        pass
        conn.commit()
    finally:
        conn.close()
    print(
        f"enqueued ~{inserted} jobs snap={snap} symbols={len(symbols)} "
        f"weeks={len(week_ids)} tfs={len(TFS)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())