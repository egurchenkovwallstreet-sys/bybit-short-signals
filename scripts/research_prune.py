#!/usr/bin/env python3
"""Delete bar_features for digested jobs; free disk."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.research.db import connect, log_analysis


def main() -> int:
    conn = connect()
    cur = conn.execute(
        """
        DELETE FROM bar_features
        WHERE job_id IN (SELECT id FROM job_queue WHERE digested=1)
        """
    )
    deleted = cur.rowcount
    conn.commit()
    if deleted and deleted % 50 == 0:
        conn.execute("PRAGMA incremental_vacuum")
        conn.commit()
    conn.close()
    log_analysis("prune", f"deleted_bar_features={deleted}")
    print(f"pruned bar_features rows={deleted}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())