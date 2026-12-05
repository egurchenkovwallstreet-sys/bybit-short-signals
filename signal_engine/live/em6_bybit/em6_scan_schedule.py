"""Расписание сканов EM6 NW: вход (entry_arrow TF). Watch — EM6_BYBIT_WATCH_SCAN_MS."""

from __future__ import annotations

from datetime import datetime, timezone

import config


def _utc_dt(now_ms: int) -> datetime:
    return datetime.fromtimestamp(now_ms / 1000.0, tz=timezone.utc)


def entry_scan_slot_key(now_ms: int) -> str | None:
    """+1 мин после каждой M5 (:01, :06, …, :56) — legacy envelope."""
    dt = _utc_dt(now_ms)
    if dt.minute % 5 != 1:
        return None
    return f"{dt.year:04d}{dt.month:02d}{dt.day:02d}{dt.hour:02d}{dt.minute:02d}"


def smoother_entry_arrow_bar_open_ms(now_ms: int) -> int | None:
    """Open time (ms) последней закрытой свечи entry_arrow, если прошло ≥ settle после close."""
    bar_ms = config.em6_bybit_arrow_bar_ms()
    boundary = (now_ms // bar_ms) * bar_ms
    age = now_ms - boundary
    if age < config.em6_bybit_entry_m5_settle_ms():
        return None
    return boundary - bar_ms


# Совместимость со старыми импортами
smoother_entry_m5_bar_open_ms = smoother_entry_arrow_bar_open_ms


def nb2_entry_arrow_bar_open_ms(now_ms: int) -> int | None:
    """Закрытая свеча входа NB2 (EM6_NB2_ENTRY_ARROW_INTERVAL, дефолт M15)."""
    bar_ms = config.em6_nb2_arrow_bar_ms()
    boundary = (now_ms // bar_ms) * bar_ms
    age = now_ms - boundary
    if age < config.em6_bybit_entry_m5_settle_ms():
        return None
    return boundary - bar_ms


# Совместимость
nb2_entry_m3_bar_open_ms = nb2_entry_arrow_bar_open_ms


def nb3_entry_arrow_bar_open_ms(now_ms: int) -> int | None:
    """Закрытая свеча входа NB3 (EM6_NB3_ENTRY_ARROW_INTERVAL, дефолт M3)."""
    bar_ms = config.em6_nb3_arrow_bar_ms()
    boundary = (now_ms // bar_ms) * bar_ms
    age = now_ms - boundary
    if age < config.em6_bybit_entry_m5_settle_ms():
        return None
    return boundary - bar_ms