"""Сброс статистики NB2: в учёт только последняя закрытая сделка журнала."""

from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from signal_engine.live.em6_bybit.history import invalidate_closed_cache
from signal_engine.live.em6_bybit.nb2_stats import reset_nb2_stats_to_last_closed


def main() -> int:
    out = reset_nb2_stats_to_last_closed()
    invalidate_closed_cache()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())