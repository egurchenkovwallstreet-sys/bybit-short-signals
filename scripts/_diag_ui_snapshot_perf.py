#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
from ws_server import em6_bybit as db

raw = __import__("redis").Redis.from_url(
    config.REDIS_URL, decode_responses=True
).get(config.REDIS_EM6_SNAPSHOT_KEY)
eng = json.loads(raw) if raw else None
print("redis_kb", len(raw) // 1024 if raw else 0)
print("candidates", len((eng or {}).get("candidates") or []))

import time as _t

db.snapshot_for_ui(eng, force_refresh=True)

for label, kwargs in (
    ("cached", {}),
    ("full_merge", {"force_refresh": True}),
    ("live_open", {"refresh_open": True}),
):
    t0 = time.perf_counter()
    db.snapshot_for_ui(eng, **kwargs)
    ms = (time.perf_counter() - t0) * 1000
    print(f"{label}_ms", round(ms, 1))