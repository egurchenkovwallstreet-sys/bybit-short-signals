"""Полный снимок условий входа NB1 для entry_json и entry_research."""

from __future__ import annotations

import logging
import time
from typing import Any

import config

log = logging.getLogger(__name__)
from signal_engine.live.em6_bybit.history import resolve_stats_since_ms
from signal_engine.live.em6_bybit.nb1_m15_pretender import verify_nb1_m15_pretender_http
from signal_engine.live.em6_bybit.nadaraya_watson import Side


def build_nb1_entry_audit(
    http: Any,
    *,
    symbol: str,
    side: str,
    now_ms: int | None = None,
    entry_json: dict[str, Any] | None = None,
    watch_entry_filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Снимок в момент открытия: M15 претендент + M5 cross/NW + версия."""
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    trade_side: Side = "long" if side == "long" else "short"
    ej = dict(entry_json or {})
    nw = dict(ej.get("nw_entry_filters") or {})
    pret_ok, pret_open = verify_nb1_m15_pretender_http(
        http, symbol, trade_side, now_ms
    )
    arrow_iv = str(
        ej.get("signal_tf")
        or nw.get("arrow_tf")
        or config.em6_bybit_entry_arrow_interval()
    )
    audit: dict[str, Any] = {
        "schema": 3,
        "captured_ms": now_ms,
        "entry_rules_version": config.em6_bybit_entry_rules_version(),
        "stats_since_ms": resolve_stats_since_ms(),
        "pretender_rules_at_open_ok": pret_ok,
        "pretender_rules_at_open": pret_open,
        "pretender_rules_at_signal": dict(nw),
        "watch_list_at_open": dict(watch_entry_filters or {}),
        "flat_lookback_hours": config.em6_bybit_flat_lookback_hours(),
        "flat_max_range_pct": config.em6_bybit_flat_max_range_pct(),
        "smoother_signal_max_age_ms": config.em6_bybit_smoother_signal_max_age_ms(),
        "entry_m5_settle_ms": config.em6_bybit_entry_m5_settle_ms(),
        "m5_entry": {
            "arrow_tf": arrow_iv,
            "signal_bar_ts": ej.get("signal_bar_ts"),
            "arrow": ej.get("arrow"),
            "entry_arrow_bars_ago": nw.get("entry_arrow_bars_ago"),
            "kd_cross": nw.get("kd_cross"),
            "nw_out": ej.get("nw_out"),
            "close": ej.get("close"),
        },
    }
    return audit


def attach_nb1_entry_audit_to_json(
    http: Any,
    entry_json: dict[str, Any],
    *,
    symbol: str,
    side: str,
    now_ms: int,
    watch_entry_filters: dict[str, Any] | None = None,
) -> None:
    """Пишет nb1_entry_audit в entry_json и дублирует ключевые поля для аналитики."""
    audit = build_nb1_entry_audit(
        http,
        symbol=symbol,
        side=side,
        now_ms=now_ms,
        entry_json=entry_json,
        watch_entry_filters=watch_entry_filters,
    )
    entry_json["nb1_entry_audit"] = audit
    nw = entry_json.setdefault("nw_entry_filters", {})
    if isinstance(nw, dict):
        for key in (
            "flat_range_pct",
            "flat_max_range_pct",
            "flat_lookback_hours",
            "flat_bars_used",
            "stoch_d",
            "stoch_k",
            "stoch_d_m5",
            "stoch_k_m5",
            "kd_cross",
            "stoch_kd_entry_ok",
            "nb1_ok",
            "watch_mode",
            "ema50_m15",
            "ema100_m15",
            "ema200_m15",
            "entry_arrow_bars_ago",
            "arrow_tf",
            "entry_logic",
        ):
            if key in audit.get("pretender_rules_at_signal", {}):
                nw.setdefault(key, audit["pretender_rules_at_signal"][key])
            elif key.startswith("flat_") and audit.get("pretender_rules_at_open"):
                nw.setdefault(key, audit["pretender_rules_at_open"].get(key))
            elif key in audit.get("pretender_rules_at_open", {}):
                nw.setdefault(key, audit["pretender_rules_at_open"][key])
    if audit.get("watch_list_at_open"):
        entry_json["watch_entry_filters"] = audit["watch_list_at_open"]


def ensure_nb1_entry_snapshot_for_journal(
    http: Any,
    entry_json: dict[str, Any],
    *,
    symbol: str,
    side: str,
    now_ms: int,
    watch_entry_filters: dict[str, Any] | None = None,
) -> None:
    """Снимок входа NB1 в entry_json — обязателен перед записью журнала open."""
    from signal_engine.live.em6_bybit.entry_snapshot import (
        journal_has_required_nb1_snapshot,
    )

    if journal_has_required_nb1_snapshot(entry_json):
        return
    wf = dict(watch_entry_filters or {})
    nw = entry_json.get("nw_entry_filters")
    if isinstance(nw, dict) and nw:
        for k, v in nw.items():
            wf.setdefault(k, v)
    for attempt in range(3):
        try:
            attach_nb1_entry_audit_to_json(
                http,
                entry_json,
                symbol=symbol,
                side=side,
                now_ms=now_ms,
                watch_entry_filters=wf or None,
            )
            if journal_has_required_nb1_snapshot(entry_json):
                return
        except Exception:
            log.exception(
                "nb1 entry snapshot attempt %s %s (side=%s)",
                attempt + 1,
                symbol,
                side,
            )
        time.sleep(0.12 * (attempt + 1))
    if not journal_has_required_nb1_snapshot(entry_json):
        raise RuntimeError(
            f"nb1 entry snapshot missing after retries (symbol={symbol})"
        )