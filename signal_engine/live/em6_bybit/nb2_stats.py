"""Статистика закрытых NB2 для UI и отчётов."""

from __future__ import annotations

from typing import Any

from signal_engine.live.em6_bybit.history import summary_from_closed
from signal_engine.live.em6_bybit.nb2_store import Nb2Store


def nb2_closed_rows(*, limit: int = 200) -> list[dict[str, Any]]:
    try:
        store = Nb2Store()
        conn = store.open()
        try:
            raw = store.list_trades(conn, "closed", limit)
        finally:
            conn.close()
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for row in raw:
        pnl = row.get("pnl_usd")
        roe = row.get("roe_pct")
        out.append(
            {
                "trade_id": int(row["id"]),
                "symbol": str(row.get("symbol") or ""),
                "side": str(row.get("side") or ""),
                "entry_price": float(row.get("entry_price") or 0),
                "exit_price": float(row.get("exit_price") or 0),
                "pnl_usd": round(float(pnl), 4) if pnl is not None else None,
                "roe_pct": round(float(roe), 2) if roe is not None else None,
                "margin": float(row.get("margin") or 0) or None,
                "max_roe": row.get("max_roe"),
                "min_roe": row.get("min_roe"),
                "opened_at": int(row.get("opened_at") or 0),
                "closed_at": int(row.get("closed_at") or 0),
                "exit_reason": str(row.get("exit_reason") or "journal"),
                "entry_order_id": str(row.get("entry_order_id") or ""),
                "source": "nb2_journal",
                "strategy_line": "nb2",
            }
        )
    out.sort(key=lambda r: int(r.get("closed_at") or 0), reverse=True)
    return out[:limit]


def nb2_summary_stats(closed: list[dict[str, Any]]) -> dict[str, Any]:
    s = summary_from_closed(closed)
    s["label"] = "NB2"
    return s