"""Bybit linear klines (open API)."""
from __future__ import annotations

import time
from typing import Any

from signal_engine.research.nv_config import API_PAUSE_SEC, WARMUP_BARS


def fetch_range(
    http: Any,
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: int,
) -> dict[str, list]:
    """OHLCV from start_ms to end_ms inclusive-ish."""
    rows: list[list] = []
    cursor = end_ms
    while cursor > start_ms:
        resp = http.get_kline(
            category="linear",
            symbol=symbol,
            interval=str(interval),
            limit=1000,
            end=cursor,
        )
        chunk = (resp.get("result") or {}).get("list") or []
        if not chunk:
            break
        rows.extend(chunk)
        oldest = int(chunk[-1][0])
        if oldest <= start_ms:
            break
        cursor = oldest - 1
        time.sleep(API_PAUSE_SEC)

    seen: set[int] = set()
    uniq: list[list] = []
    for r in rows:
        t = int(r[0])
        if t in seen or t < start_ms or t >= end_ms:
            continue
        seen.add(t)
        uniq.append(r)
    uniq.sort(key=lambda r: int(r[0]))
    return {
        "ts": [int(r[0]) for r in uniq],
        "o": [float(r[1]) for r in uniq],
        "h": [float(r[2]) for r in uniq],
        "l": [float(r[3]) for r in uniq],
        "c": [float(r[4]) for r in uniq],
        "v": [float(r[5]) for r in uniq],
    }


def fetch_with_warmup(
    http: Any,
    symbol: str,
    interval: str,
    week_start_ms: int,
    week_end_ms: int,
    *,
    warmup_bars: int = WARMUP_BARS,
) -> dict[str, list]:
    bar_ms = {
        "5": 300_000,
        "15": 900_000,
        "30": 1_800_000,
        "60": 3_600_000,
        "240": 14_400_000,
    }.get(str(interval), 900_000)
    warm_start = week_start_ms - warmup_bars * bar_ms
    full = fetch_range(http, symbol, interval, warm_start, week_end_ms)
    return full