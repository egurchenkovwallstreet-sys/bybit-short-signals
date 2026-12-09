"""ISO weeks UTC for job queue."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


def week_bounds_ms(week_id: str) -> tuple[int, int]:
    """week_id = YYYY-Www → [start_ms, end_ms) Monday UTC."""
    year_s, w_s = week_id.split("-W")
    year, week = int(year_s), int(w_s)
    start = datetime.fromisocalendar(year, week, 1).replace(tzinfo=timezone.utc)
    end = start + timedelta(days=7)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def week_id_from_ms(ms: int) -> str:
    dt = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def iter_week_ids(last_n_weeks: int, *, now_ms: int | None = None) -> list[str]:
    if now_ms is None:
        now_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
    ids: list[str] = []
    cursor = now_ms
    for _ in range(last_n_weeks):
        wid = week_id_from_ms(cursor)
        if wid not in ids:
            ids.append(wid)
        cursor -= 7 * 86400 * 1000
    ids.reverse()
    return ids