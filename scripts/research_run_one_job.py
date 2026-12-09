#!/usr/bin/env python3
"""Run one pending research job (klines + features → research.db)."""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path


def _sanitize_json(val: object) -> object:
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return None
    if isinstance(val, dict):
        return {k: _sanitize_json(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_sanitize_json(v) for v in val]
    return val

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.live.em6_bybit.broker import Em6BybitBroker
from signal_engine.research.db import connect, log_analysis
from signal_engine.research.features_top100 import compute_series_features
from signal_engine.research.health import check
from signal_engine.research.klines import fetch_with_warmup


def pick_job(conn) -> dict | None:
    row = conn.execute(
        """
        SELECT * FROM job_queue
        WHERE status='pending'
        ORDER BY priority DESC, week_start_ms ASC, symbol ASC, tf ASC
        LIMIT 1
        """
    ).fetchone()
    if not row:
        return None
    cur = conn.execute(
        """
        UPDATE job_queue
        SET status='running', attempts=attempts+1, updated_at_ms=?
        WHERE id=? AND status='pending'
        """,
        (int(time.time() * 1000), int(row["id"])),
    )
    if cur.rowcount != 1:
        return None
    conn.commit()
    return dict(row)


def main() -> int:
    ok, msg = check()
    if not ok:
        print(f"skip: {msg}")
        return 2

    conn = connect()
    job = pick_job(conn)
    if not job:
        conn.close()
        print("no pending jobs")
        return 0

    jid = int(job["id"])
    sym = str(job["symbol"])
    tf = str(job["tf"])
    ws, we = int(job["week_start_ms"]), int(job["week_end_ms"])
    wid = str(job["week_id"])

    broker = Em6BybitBroker()
    http = broker._client()  # noqa: SLF001
    now_ms = int(time.time() * 1000)
    try:
        data = fetch_with_warmup(http, sym, tf, ws, we)
        if len(data["ts"]) < 50:
            raise RuntimeError("insufficient klines")
        feats = compute_series_features(
            data["o"], data["h"], data["l"], data["c"], data["v"], data["ts"]
        )
        week_bars: list[dict] = []
        week_idx: list[int] = []
        for i, row in enumerate(feats):
            t = int(data["ts"][i])
            if ws <= t < we:
                feat = {k: v for k, v in row.items() if k != "_bar_open_ms"}
                week_bars.append({"t": t, "c": float(data["c"][i]), "f": feat})
                week_idx.append(i)

        if not week_bars:
            raise RuntimeError("no bars in week window")

        c0 = data["c"][week_idx[0]]
        c1 = data["c"][week_idx[-1]]
        highs = [data["h"][j] for j in week_idx]
        lows = [data["l"][j] for j in week_idx]

        summary = {
            "indicator_version": "indicators-top100-v1",
            "bar_count": len(week_bars),
            "last": week_bars[-1]["f"],
            "med": {},
        }
        keys = [k for k in week_bars[-1]["f"] if isinstance(k, str) and not k.startswith("_")]
        for k in keys[:40]:
            vals = [b["f"].get(k) for b in week_bars if isinstance(b["f"].get(k), (int, float))]
            if vals:
                summary["med"][k] = float(sorted(vals)[len(vals) // 2])

        blob = json.dumps(_sanitize_json({"bars": week_bars}), separators=(",", ":"))
        conn.execute(
            """
            INSERT OR REPLACE INTO bar_features (job_id, symbol, tf, week_id, bar_open_ms, features_json)
            VALUES (?,?,?,?,?,?)
            """,
            (jid, sym, tf, wid, week_bars[0]["t"], blob),
        )
        ret = (c1 - c0) / c0 * 100.0 if c0 > 0 else 0.0
        conn.execute(
            """
            INSERT OR REPLACE INTO week_summary
            (job_id, symbol, tf, week_id, bar_count, close_start, close_end,
             high_max, low_min, ret_pct, summary_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                jid,
                sym,
                tf,
                wid,
                len(week_bars),
                c0,
                c1,
                max(highs),
                min(lows),
                ret,
                json.dumps(_sanitize_json(summary), separators=(",", ":")),
            ),
        )
        conn.execute(
            "UPDATE job_queue SET status='done', updated_at_ms=?, last_error=NULL WHERE id=?",
            (now_ms, jid),
        )
        conn.commit()
        print(f"done job={jid} {sym} tf={tf} week={wid} bars={len(week_bars)} ret={ret:.2f}%")
        return 0
    except Exception as exc:
        import traceback

        tb = traceback.format_exc()
        conn.execute(
            "UPDATE job_queue SET status='failed', last_error=?, updated_at_ms=? WHERE id=?",
            (str(exc)[:500], now_ms, jid),
        )
        conn.commit()
        log_analysis("job_failed", f"id={jid} {exc}")
        print(f"failed job={jid}: {exc}\n{tb}")
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())