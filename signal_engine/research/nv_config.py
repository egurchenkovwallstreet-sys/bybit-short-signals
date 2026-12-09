"""Paths and limits for research on NV VPS (no prod DB writes)."""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "research" / "schema.sql"

DATA_DIR = Path(os.environ.get("RESEARCH_DATA_DIR", "/opt/signals/data/research"))
DB_PATH = DATA_DIR / "research.db"
HEALTH_LOG = DATA_DIR / "health.log"
JOB_LOG = DATA_DIR / "job.log"

UNIVERSE_SIZE = 200
TFS = ("5", "15", "30", "60", "240")

LOAD_MAX_1M = float(os.environ.get("RESEARCH_LOAD_MAX", "3.0"))
MEM_MIN_GIB = float(os.environ.get("RESEARCH_MEM_MIN_GIB", "1.0"))
DISK_MIN_GIB = float(os.environ.get("RESEARCH_DISK_MIN_GIB", "5.0"))

WARMUP_BARS = 250
API_PAUSE_SEC = 0.12

# Nadaraya–Watson (research; not prod smoother params)
NW_BANDWIDTH = 8.0
NW_WINDOW = 120