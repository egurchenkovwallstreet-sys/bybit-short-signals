"""Сохранение списков претендентов NW между рестартами (деплой signal-engine)."""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

from signal_engine.live.em6_bybit.nw_watch import NwCandidateWatch
from signal_engine.live.em6_bybit.store import Em6BybitStore

log = logging.getLogger(__name__)

_META_KEY = "nw_watch_snapshot_v1"
_MAX_AGE_MS = 7 * 24 * 3600 * 1000


def _watch_to_dict(w: NwCandidateWatch) -> dict[str, Any]:
    return {
        "symbol": w.symbol,
        "side": w.side,
        "since_ms": int(w.since_ms),
        "signal_bar_ts": int(w.signal_bar_ts),
        "cross": str(w.cross),
        "close": float(w.close),
        "nw_out": float(w.nw_out),
        "nw_upper": float(w.nw_upper),
        "nw_lower": float(w.nw_lower),
        "nw_mae": float(w.nw_mae),
        "bandwidth": float(w.bandwidth),
        "mult": float(w.mult),
        "cooldown_until_ms": int(w.cooldown_until_ms),
        "entry_attempts": int(w.entry_attempts),
        "phase": str(w.phase),
        "pending": bool(w.pending),
        "entry_filters": dict(w.entry_filters or {}),
    }


def _watch_from_dict(row: dict[str, Any]) -> NwCandidateWatch:
    return NwCandidateWatch(
        symbol=str(row["symbol"]),
        side=str(row["side"]),
        since_ms=int(row.get("since_ms") or 0),
        signal_bar_ts=int(row.get("signal_bar_ts") or 0),
        cross=str(row.get("cross") or ""),
        close=float(row.get("close") or 0),
        nw_out=float(row.get("nw_out") or 0),
        nw_upper=float(row.get("nw_upper") or 0),
        nw_lower=float(row.get("nw_lower") or 0),
        nw_mae=float(row.get("nw_mae") or 0),
        bandwidth=float(row.get("bandwidth") or 8.0),
        mult=float(row.get("mult") or 3.0),
        cooldown_until_ms=int(row.get("cooldown_until_ms") or 0),
        entry_attempts=int(row.get("entry_attempts") or 0),
        phase=str(row.get("phase") or "stoch_watch"),
        pending=bool(row.get("pending")),
        entry_filters=dict(row.get("entry_filters") or {}),
    )


def _dicts_from_map(m: dict[str, NwCandidateWatch]) -> list[dict[str, Any]]:
    return [_watch_to_dict(w) for w in m.values()]


def save_watch_snapshot(
    store: Em6BybitStore,
    conn: sqlite3.Connection,
    *,
    watch: dict[str, NwCandidateWatch],
    triple: dict[str, NwCandidateWatch],
    quad: dict[str, NwCandidateWatch],
    saved_at_ms: int,
) -> None:
    payload = {
        "saved_at_ms": int(saved_at_ms),
        "watch": _dicts_from_map(watch),
        "triple_stoch": _dicts_from_map(triple),
        "quad_stoch": _dicts_from_map(quad),
    }
    try:
        store.set_meta(conn, _META_KEY, json.dumps(payload, separators=(",", ":")))
    except Exception:
        log.exception("em6 watch persist save")


def load_watch_snapshot(
    store: Em6BybitStore,
    conn: sqlite3.Connection,
    *,
    now_ms: int,
) -> tuple[
    dict[str, NwCandidateWatch],
    dict[str, NwCandidateWatch],
    dict[str, NwCandidateWatch],
]:
    raw = store.get_meta(conn, _META_KEY)
    if not raw:
        return {}, {}, {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        log.warning("em6 watch persist: bad json")
        return {}, {}, {}
    if not isinstance(payload, dict):
        return {}, {}, {}
    saved_at = int(payload.get("saved_at_ms") or 0)
    if saved_at > 0 and now_ms - saved_at > _MAX_AGE_MS:
        log.info("em6 watch persist: snapshot too old, skip restore")
        return {}, {}, {}

    def _load_section(key: str) -> dict[str, NwCandidateWatch]:
        out: dict[str, NwCandidateWatch] = {}
        rows = payload.get(key) or []
        if not isinstance(rows, list):
            return out
        for row in rows:
            if not isinstance(row, dict) or not row.get("symbol"):
                continue
            try:
                w = _watch_from_dict(row)
                out[w.symbol] = w
            except (TypeError, ValueError, KeyError):
                continue
        return out

    watch = _load_section("watch")
    triple = _load_section("triple_stoch")
    quad = _load_section("quad_stoch")
    if watch or triple or quad:
        log.info(
            "em6 watch persist: restored watch=%s triple=%s quad=%s (age %ss)",
            len(watch),
            len(triple),
            len(quad),
            max(0, (now_ms - saved_at) // 1000) if saved_at else -1,
        )
    return watch, triple, quad