"""Расписание сканов EM6 NW: watch (M15+4h) и вход (M5). Время UTC (= Bybit kline)."""

from __future__ import annotations

from datetime import datetime, timezone

# +1 мин после закрытия M15 (:00/:15/:30/:45).
WATCH_SCAN_MINUTES_UTC = frozenset({1, 16, 31, 46})


def _utc_dt(now_ms: int) -> datetime:
    return datetime.fromtimestamp(now_ms / 1000.0, tz=timezone.utc)


def watch_scan_slot_key(now_ms: int) -> str | None:
    """Ключ слота, если сейчас минута полного скана претендентов."""
    dt = _utc_dt(now_ms)
    if dt.minute not in WATCH_SCAN_MINUTES_UTC:
        return None
    return f"{dt.year:04d}{dt.month:02d}{dt.day:02d}{dt.hour:02d}{dt.minute:02d}"


def entry_scan_slot_key(now_ms: int) -> str | None:
    """+1 мин после каждой M5 (:01, :06, …, :56)."""
    dt = _utc_dt(now_ms)
    if dt.minute % 5 != 1:
        return None
    return f"{dt.year:04d}{dt.month:02d}{dt.day:02d}{dt.hour:02d}{dt.minute:02d}"