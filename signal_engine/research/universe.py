"""Top-N Bybit linear USDT perpetuals by turnover (no stables)."""
from __future__ import annotations

import time
from typing import Any

from signal_engine.research.db import connect, log_analysis
from signal_engine.research.nv_config import UNIVERSE_SIZE
from signal_engine.research.stablecoins import is_excluded_symbol


def ranked_symbols(http: Any, *, limit: int = UNIVERSE_SIZE) -> list[tuple[str, float]]:
    tickers = (http.get_tickers(category="linear").get("result") or {}).get("list") or []
    ranked: list[tuple[float, str]] = []
    for t in tickers:
        sym = str(t.get("symbol") or "")
        if not sym.endswith("USDT"):
            continue
        if is_excluded_symbol(sym):
            continue
        turn = float(t.get("turnover24h") or 0)
        ranked.append((turn, sym))
    ranked.sort(reverse=True)
    out: list[tuple[str, float]] = []
    seen: set[str] = set()
    for turn, sym in ranked:
        if sym in seen:
            continue
        seen.add(sym)
        out.append((sym, turn))
        if len(out) >= limit:
            break
    return out


def save_snapshot(http: Any, *, note: str = "") -> tuple[int, int]:
    rows = ranked_symbols(http, limit=UNIVERSE_SIZE)
    now = int(time.time() * 1000)
    conn = connect()
    try:
        cur = conn.execute(
            "INSERT INTO universe_snapshot (created_at_ms, source, note) VALUES (?,?,?)",
            (now, "bybit_linear_turnover", note),
        )
        snap_id = int(cur.lastrowid)
        for rank, (sym, turn) in enumerate(rows, start=1):
            conn.execute(
                "INSERT INTO universe_symbol (snapshot_id, rank, symbol, turnover_24h) VALUES (?,?,?,?)",
                (snap_id, rank, sym, turn),
            )
        conn.commit()
        log_analysis("universe_snapshot", f"id={snap_id} n={len(rows)}")
        return snap_id, len(rows)
    finally:
        conn.close()


def symbols_for_snapshot(snapshot_id: int) -> list[str]:
    conn = connect()
    try:
        return [
            str(r["symbol"])
            for r in conn.execute(
                "SELECT symbol FROM universe_symbol WHERE snapshot_id=? ORDER BY rank",
                (snapshot_id,),
            )
        ]
    finally:
        conn.close()