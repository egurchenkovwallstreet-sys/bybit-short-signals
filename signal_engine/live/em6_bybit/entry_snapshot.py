"""Проверка полноты снимка входа NB1 в entry_json."""

from __future__ import annotations

import json
from typing import Any


def flatten_entry_filters(entry_json: dict[str, Any] | None) -> dict[str, Any]:
    ej = dict(entry_json or {})
    nest = ej.get("nw_entry_filters")
    if isinstance(nest, dict):
        merged = dict(nest)
        merged.update({k: v for k, v in ej.items() if k != "nw_entry_filters"})
        return merged
    return ej


def journal_has_required_nb1_snapshot(entry_json: dict[str, Any] | None) -> bool:
    """Обязательный снимок в журнале: сигнальная свеча + nb1_entry_audit."""
    ej = flatten_entry_filters(entry_json)
    if int(ej.get("signal_bar_ts") or 0) <= 0:
        return False
    return isinstance(ej.get("nb1_entry_audit"), dict)


def has_nb1_entry_snapshot(entry_json: dict[str, Any] | None) -> bool:
    """Снимок для аналитики: signal_bar_ts + stoch_d (M15) или nb1_entry_audit."""
    ej = flatten_entry_filters(entry_json)
    if int(ej.get("signal_bar_ts") or 0) <= 0:
        return False
    if isinstance(ej.get("nb1_entry_audit"), dict):
        return True
    if ej.get("stoch_d") is not None:
        return True
    pret = ej.get("pretender_rules_at_signal") or ej.get("pretender_rules_at_open")
    if isinstance(pret, dict) and pret.get("stoch_d") is not None:
        return True
    return False


def parse_entry_json_field(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    try:
        return json.loads(str(raw)) or {}
    except (json.JSONDecodeError, TypeError):
        return {}