"""Привязка max/min ROE к текущей ноге (биржевая средняя)."""
from __future__ import annotations

from typing import Any

LEG_ENTRY_ALIGN_REL = 0.002


def entry_leg_changed(
    *,
    exchange_entry: float,
    live_entry: float = 0.0,
    leg_entry: float = 0.0,
) -> bool:
    if exchange_entry <= 0:
        return False
    anchor = leg_entry if leg_entry > 0 else live_entry
    if anchor <= 0:
        return True
    return abs(exchange_entry - anchor) / exchange_entry > LEG_ENTRY_ALIGN_REL


def arm_leg_in_entry_json(entry_json: dict[str, Any] | None, entry: float) -> dict[str, Any]:
    ej = dict(entry_json or {})
    if entry > 0:
        ej["leg_entry_price"] = entry
    return ej