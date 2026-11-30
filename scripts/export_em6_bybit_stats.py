#!/usr/bin/env python3
"""Экспорт em6_bybit_trade_stats в JSON/CSV для анализа."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from signal_engine.live.em6_bybit.store import Em6BybitStore  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=10_000)
    parser.add_argument("--out", type=Path, default=Path("data/em6_bybit_stats_export.json"))
    parser.add_argument("--csv", type=Path, default=None)
    args = parser.parse_args()
    store = Em6BybitStore()
    conn = store.open()
    rows = store.list_stats(conn, limit=args.limit)
    conn.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(rows)} rows -> {args.out}")
    if args.csv:
        if rows:
            keys = sorted({k for r in rows for k in r.keys()})
            with args.csv.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=keys)
                w.writeheader()
                w.writerows(rows)
            print(f"CSV -> {args.csv}")


if __name__ == "__main__":
    main()