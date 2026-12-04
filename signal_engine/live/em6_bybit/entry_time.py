"""Время входа сделки: fill с биржи / журнал, не createdTime старой позиции."""

from __future__ import annotations

import json
from typing import Any


def parse_entry_json_field(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            v = json.loads(raw)
            return dict(v) if isinstance(v, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def entry_fill_ms_from_engine_row(eng: dict[str, Any] | None) -> int:
    if not eng:
        return 0
    ej = parse_entry_json_field(eng.get("entry_json"))
    fill_ms = int(ej.get("entry_fill_ms") or 0)
    if fill_ms > 0:
        return fill_ms
    return int(eng.get("opened_at") or 0)


def pick_open_entry_fill_ms(
    *,
    journal_fill_ms: int = 0,
    link_fill_ms: int = 0,
    exchange_fill_ms: int = 0,
    exchange_created_ms: int = 0,
    bot_managed: bool = False,
) -> int:
    """Время последнего входа: fill по ордеру бота, иначе свежее с биржи."""
    j = int(journal_fill_ms or 0)
    link = int(link_fill_ms or 0)
    ex_fill = int(exchange_fill_ms or 0)
    if bot_managed and link > 0:
        return link
    candidates = [t for t in (link, ex_fill, j) if t > 0]
    if candidates:
        return max(candidates)
    return int(exchange_created_ms or 0)


def display_entry_ms_for_open(
    exchange_created_ms: int, eng: dict[str, Any] | None
) -> int:
    """Колонка «Открыта» и график: своё время входа из журнала/fill."""
    bot_ms = entry_fill_ms_from_engine_row(eng)
    if bot_ms > 0:
        return bot_ms
    ex = int(exchange_created_ms or 0)
    return ex