"""NV server guards before research job."""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from signal_engine.research.nv_config import (
    DISK_MIN_GIB,
    HEALTH_LOG,
    LOAD_MAX_1M,
    MEM_MIN_GIB,
    DATA_DIR,
)
from signal_engine.research.db import log_analysis


def _load1() -> float:
    try:
        return os.getloadavg()[0]
    except (AttributeError, OSError):
        return 0.0


def _mem_available_gib() -> float:
    try:
        meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
        for line in meminfo.splitlines():
            if line.startswith("MemAvailable:"):
                kb = int(line.split()[1])
                return kb / (1024 * 1024)
    except OSError:
        pass
    return 99.0


def _disk_free_gib() -> float:
    usage = shutil.disk_usage(str(DATA_DIR if DATA_DIR.exists() else "/"))
    return usage.free / (1024**3)


def check(*, log: bool = True) -> tuple[bool, str]:
    reasons: list[str] = []
    load = _load1()
    mem = _mem_available_gib()
    disk = _disk_free_gib()
    if load > LOAD_MAX_1M:
        reasons.append(f"load1={load:.2f}>{LOAD_MAX_1M}")
    if mem < MEM_MIN_GIB:
        reasons.append(f"mem_avail={mem:.2f}GiB<{MEM_MIN_GIB}")
    if disk < DISK_MIN_GIB:
        reasons.append(f"disk_free={disk:.2f}GiB<{DISK_MIN_GIB}")
    ok = not reasons
    msg = "ok" if ok else "; ".join(reasons)
    if log:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {'OK' if ok else 'SKIP'} {msg}\n"
        with HEALTH_LOG.open("a", encoding="utf-8") as f:
            f.write(line)
        if not ok:
            log_analysis("health_skip", msg)
    return ok, msg