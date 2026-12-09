#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.research.health import check


def main() -> int:
    ok, msg = check()
    print(msg)
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())