#!/usr/bin/env python3
"""Подмешать снимок входа в уже записанные orphan_recovered (stats period)."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config
from signal_engine.live.em6_bybit.entry_snapshot import has_nb1_entry_snapshot, parse_entry_json_field
from signal_engine.live.em6_bybit.history import resolve_stats_since_ms
from signal_engine.live.em6_bybit.store import Em6BybitStore


def main() -> None:
    store = Em6BybitStore()
    since = resolve_stats_since_ms()
    conn = store.open()
    updated = 0
    skipped = 0
    rows = conn.execute(
        """
        SELECT id, symbol, opened_at, entry_order_id, entry_json, exit_reason
        FROM em6_bybit_trades
        WHERE status='closed' AND closed_at >= ? AND exit_reason='orphan_recovered'
        """,
        (since,),
    ).fetchall()
    for row in rows:
        ej = parse_entry_json_field(row["entry_json"])
        if has_nb1_entry_snapshot(ej) and not ej.get("snapshot_missing"):
            skipped += 1
            continue
        hydrated = store.entry_json_for_orphan_recovery(
            conn,
            symbol=str(row["symbol"]),
            entry_order_id=str(row["entry_order_id"] or ""),
            opened_at_ms=int(row["opened_at"] or 0),
        )
        if not hydrated:
            continue
        merged = {
            **hydrated,
            **{k: v for k, v in ej.items() if k in ("recovered", "entry_fill_ms", "entry_mode", "strategy_line")},
            "orphan_hydrated_from_journal": True,
            "snapshot_missing": False,
        }
        conn.execute(
            "UPDATE em6_bybit_trades SET entry_json=? WHERE id=?",
            (json.dumps(merged, ensure_ascii=False), int(row["id"])),
        )
        updated += 1
    conn.commit()
    print(f"orphan_recovered rows: {len(rows)} updated={updated} already_ok={skipped}")


if __name__ == "__main__":
    main()