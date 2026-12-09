#!/usr/bin/env python3
"""Сводка research.db для проверки прогресса."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.research.db import connect, DB_PATH


def main() -> int:
    conn = connect()
    q = lambda sql: conn.execute(sql).fetchone()[0]
    print(f"db={DB_PATH}")
    print("jobs:", {r[0]: r[1] for r in conn.execute(
        "SELECT status, COUNT(*) FROM job_queue GROUP BY status"
    )})
    print("done_not_digested:", q("SELECT COUNT(*) FROM job_queue WHERE status='done' AND digested=0"))
    print("week_summary:", q("SELECT COUNT(*) FROM week_summary"))
    print("bar_features:", q("SELECT COUNT(*) FROM bar_features"))
    print("pattern_daily:", q("SELECT COUNT(*) FROM pattern_daily"))
    print("rule_candidates:", q("SELECT COUNT(*) FROM rule_candidates"))
    recent = conn.execute(
        """
        SELECT j.symbol, j.tf, j.week_id, j.status, w.ret_pct
        FROM job_queue j
        LEFT JOIN week_summary w ON w.job_id=j.id
        ORDER BY j.updated_at_ms DESC LIMIT 8
        """
    ).fetchall()
    print("recent:")
    for r in recent:
        print(f"  {r[0]} tf={r[1]} {r[2]} {r[3]} ret={r[4]}")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())