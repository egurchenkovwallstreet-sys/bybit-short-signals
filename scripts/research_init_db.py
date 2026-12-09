#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.research.db import init_schema, DB_PATH


def main() -> int:
    init_schema()
    print(f"research.db initialized at {DB_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())