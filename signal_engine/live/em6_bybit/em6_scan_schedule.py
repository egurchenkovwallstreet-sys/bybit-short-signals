"""Расписание сканов EM6 NW: вход (M5). Watch smoother — интервал EM6_BYBIT_WATCH_SCAN_MS."""

from __future__ import annotations

from datetime import datetime, timezone


def _utc_dt(now_ms: int) -> datetime:
    return datetime.fromtimestamp(now_ms / 1000.0, tz=timezone.utc)


def entry_scan_slot_key(now_ms: int) -> str | None:
    """+1 мин после каждой M5 (:01, :06, …, :56)."""
    dt = _utc_dt(now_ms)
    if dt.minute % 5 != 1:
        return None
    return f"{dt.year:04d}{dt.month:02d}{dt.day:02d}{dt.hour:02d}{dt.minute:02d}"