"""Поля сделки для UI: причина входа/выхода, метки биржи (NB1 / NB2)."""

from __future__ import annotations

import json
from typing import Any

import config


def parse_entry_json(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("entry_json")
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            v = json.loads(raw)
            return dict(v) if isinstance(v, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def parse_entry_snapshot(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("entry_snapshot")
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            v = json.loads(raw)
            return dict(v) if isinstance(v, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def strategy_line_for_row(row: dict[str, Any]) -> str:
    if str(row.get("strategy_line") or "") == "nb2":
        return "nb2"
    if str(row.get("source") or "") == "nb2_journal":
        return "nb2"
    oid = str(row.get("entry_order_id") or "")
    if oid.startswith("e6b2-"):
        return "nb2"
    ej = parse_entry_json(row)
    if str(ej.get("strategy_line") or "") == "nb2":
        return "nb2"
    return "nb1"


def build_entry_reason(
    *,
    entry_json: dict[str, Any] | None = None,
    entry_snapshot: dict[str, Any] | None = None,
    strategy_line: str = "nb1",
    side: str = "",
    entry_order_id: str = "",
) -> str:
    ej = dict(entry_json or {})
    snap = dict(entry_snapshot or {})
    line = strategy_line or strategy_line_for_row(
        {"entry_json": ej, "entry_order_id": entry_order_id}
    )
    side_s = str(side or ej.get("side") or "").lower()
    side_ch = "long" if side_s == "long" else ("short" if side_s == "short" else "?")
    arrow = str(ej.get("arrow") or "").strip() or "стрелка NW"
    filt = dict(ej.get("nw_entry_filters") or snap.get("entry_filters") or {})
    arrow_iv = config.em6_bybit_entry_arrow_interval()
    if line == "nb2":
        iv = str(
            snap.get("entry_arrow_interval")
            or ej.get("nb2_entry_arrow_interval")
            or config.em6_nb2_entry_arrow_interval()
        )
        tier = filt.get("nb2_tier") or snap.get("candidate", {}).get("nb2_tier")
        tier_lbl = "4TF" if int(tier or 0) == 4 else "3TF"
        return f"NB2 · {tier_lbl} стох · NW {iv}m {arrow} · {side_ch}"
    d = filt.get("stoch_d")
    d_s = f"M15 %D={d}" if d is not None else "M15 стох"
    htf_iv = str(filt.get("htf_interval") or config.em6_bybit_htf_interval())
    if htf_iv == "60":
        htf_lbl = "1h"
    elif htf_iv == "240":
        htf_lbl = "4h"
    else:
        htf_lbl = f"{htf_iv}m"
    htf = f"{htf_lbl} совп." if filt.get("htf_ok") else f"{htf_lbl} —"
    flat = filt.get("flat_range_pct")
    flat_s = (
        f"флэт rng={flat}%"
        if flat is not None and not filt.get("flat_block")
        else "флэт —"
    )
    return f"NB1 · {d_s} · {flat_s} · {htf} · NW {arrow_iv}m {arrow} · {side_ch}"


def format_exit_reason(code: str | None) -> str:
    raw = str(code or "").strip().replace("_await_exchange", "")
    if not raw:
        return "—"
    labels = {
        "trailing_stop": "трейл ROE",
        "be_plus_sl": "BE+ SL",
        "be_plus_tp": "BE+ TP (шорт)",
        "initial_stop": "начальный стоп",
        "stoch_trail": "стох-трейл M15",
        "nw_flip": "разворот NW",
        "exchange": "биржа",
        "exchange_flat": "нет позиции",
        "orphan_recovered": "синх. биржа",
        "manual": "вручную",
    }
    for key, label in labels.items():
        if raw == key or raw.startswith(key):
            return label
    return raw


def exchange_snapshot_fields(row: dict[str, Any]) -> dict[str, Any]:
    """Показатели биржи для строки open/closed (для UI и экспорта)."""
    entry = float(row.get("exchange_entry_price") or row.get("entry_price") or 0)
    mark = float(row.get("exchange_mark_price") or row.get("mark_price") or 0)
    fill_ms = int(
        row.get("entry_fill_ms")
        or parse_entry_json(row).get("entry_fill_ms")
        or row.get("opened_at")
        or 0
    )
    ex_open = int(row.get("opened_at_exchange") or row.get("exchange_opened_ms") or 0)
    return {
        "exchange_entry_price": entry if entry > 0 else None,
        "exchange_mark_price": mark if mark > 0 else None,
        "exchange_unrealised_pnl": row.get("unrealised_pnl"),
        "exchange_stop_loss": row.get("stop_loss"),
        "exchange_trailing_stop": row.get("trailing_stop"),
        "exchange_liq_price": row.get("liq_price"),
        "entry_fill_ms": fill_ms if fill_ms > 0 else None,
        "opened_at_exchange": ex_open if ex_open > 0 else None,
        "strategy_line": strategy_line_for_row(row),
    }


def enrich_trade_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    ej = parse_entry_json(out)
    snap = parse_entry_snapshot(out)
    line = strategy_line_for_row(out)
    out["strategy_line"] = line
    if not out.get("entry_reason"):
        out["entry_reason"] = ej.get("entry_reason") or build_entry_reason(
            entry_json=ej,
            entry_snapshot=snap,
            strategy_line=line,
            side=str(out.get("side") or ""),
            entry_order_id=str(out.get("entry_order_id") or ""),
        )
    out["exit_reason_label"] = format_exit_reason(str(out.get("exit_reason") or ""))
    ex = exchange_snapshot_fields(out)
    for k, v in ex.items():
        if v is not None or k not in out:
            out[k] = v
    if ej and "entry_json" not in out:
        out["entry_json"] = ej
    return out