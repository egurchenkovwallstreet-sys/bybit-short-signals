#!/usr/bin/env python3
"""Очистить журнал и статистику EMA6/NW Bybit Demo (только локальные таблицы)."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config  # noqa: E402


def main() -> None:
    path = Path(config.PAPER_SQLITE_PATH)
    if not path.is_file():
        print("no db", path)
        return
    conn = sqlite3.connect(path)
    try:
        conn.execute("DELETE FROM em6_bybit_trade_stats")
        conn.execute("DELETE FROM em6_bybit_trades")
        conn.commit()
        print("cleared em6_bybit_trades + em6_bybit_trade_stats")
    finally:
        conn.close()


if __name__ == "__main__":
    main()