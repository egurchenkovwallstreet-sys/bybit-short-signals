#!/usr/bin/env python3
"""Aggregate done jobs → pattern_daily + rule_candidates; mark digested."""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from signal_engine.research.db import connect, log_analysis

MINING_KEYS = (
    "dist_EMA200_pct",
    "dist_EMA50_pct",
    "RSI_14",
    "ATR_14_pct",
    "BB_width_20_pct",
    "vol_ratio_20",
    "dist_NW_pct",
    "nw_arrow_up",
    "nw_arrow_dn",
)

HORIZON_BY_TF = {"5": 12, "15": 4, "30": 2, "60": 1, "240": 1}
HIT_PCT = 0.25


def forward_ret_pct(bars: list[dict], i: int, hb: int) -> float | None:
    if i + hb >= len(bars):
        return None
    c0 = float(bars[i].get("c") or 0)
    c1 = float(bars[i + hb].get("c") or 0)
    if c0 <= 0:
        return None
    return (c1 - c0) / c0 * 100.0


def main() -> int:
    digest_date = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
    now = int(time.time() * 1000)
    conn = connect()
    rows = conn.execute(
        """
        SELECT j.id, j.symbol, j.tf, j.week_id, b.features_json, w.ret_pct, w.summary_json
        FROM job_queue j
        JOIN bar_features b ON b.job_id = j.id
        JOIN week_summary w ON w.job_id = j.id
        WHERE j.status='done' AND j.digested=0
        """
    ).fetchall()
    n_pat = 0
    n_rules = 0
    for row in rows:
        jid = int(row["id"])
        sym = str(row["symbol"])
        tf = str(row["tf"])
        wid = str(row["week_id"])
        payload = json.loads(row["features_json"] or "{}")
        bars = payload.get("bars") or []
        summary = json.loads(row["summary_json"] or "{}")
        metrics = {
            "ret_pct": row["ret_pct"],
            "bar_count": len(bars),
            "med": summary.get("med") or {},
        }
        conn.execute(
            """
            INSERT INTO pattern_daily (digest_date, symbol, tf, week_id, metrics_json, created_at_ms)
            VALUES (?,?,?,?,?,?)
            """,
            (digest_date, sym, tf, wid, json.dumps(metrics, separators=(",", ":")), now),
        )
        n_pat += 1

        hb = HORIZON_BY_TF.get(tf, 4)
        if len(bars) > hb + 30:
            for key in MINING_KEYS:
                vals = [
                    float(b["f"][key])
                    for b in bars
                    if key in b["f"] and b["f"][key] is not None
                ]
                if len(vals) < 30:
                    continue
                thr = float(sorted(vals)[len(vals) // 2])
                for op, sel in (("<=", lambda v: v <= thr), (">=", lambda v: v >= thr)):
                    sub_fwd: list[float] = []
                    for i in range(len(bars) - hb):
                        v = bars[i]["f"].get(key)
                        if v is None:
                            continue
                        if not sel(float(v)):
                            continue
                        fr = forward_ret_pct(bars, i, hb)
                        if fr is not None:
                            sub_fwd.append(fr)
                    if len(sub_fwd) < 20:
                        continue
                    p_long = sum(1 for x in sub_fwd if x > HIT_PCT) / len(sub_fwd) * 100.0
                    p_short = sum(1 for x in sub_fwd if x < -HIT_PCT) / len(sub_fwd) * 100.0
                    avg = sum(sub_fwd) / len(sub_fwd)
                    for direction, p_hit in (("long", p_long), ("short", p_short)):
                        if p_hit < 55:
                            continue
                        rule_key = f"{key}{op}{thr:.6g}|{tf}|h{hb}|{direction}"
                        conn.execute(
                            """
                            INSERT INTO rule_candidates
                            (rule_key, feature_id, op, threshold, tf, horizon, direction,
                             n_total, p_hit_pct, avg_ret_pct, week_ids_json, first_seen_ms, last_seen_ms)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                            ON CONFLICT(rule_key) DO UPDATE SET
                              n_total=rule_candidates.n_total + excluded.n_total,
                              p_hit_pct=(rule_candidates.p_hit_pct + excluded.p_hit_pct) / 2,
                              avg_ret_pct=(rule_candidates.avg_ret_pct + excluded.avg_ret_pct) / 2,
                              last_seen_ms=excluded.last_seen_ms,
                              week_ids_json=excluded.week_ids_json
                            """,
                            (
                                rule_key,
                                key,
                                op,
                                thr,
                                tf,
                                f"{hb}bars",
                                direction,
                                len(sub_fwd),
                                p_hit,
                                avg,
                                json.dumps([wid]),
                                now,
                                now,
                            ),
                        )
                        n_rules += 1

        conn.execute("UPDATE job_queue SET digested=1, updated_at_ms=? WHERE id=?", (now, jid))

    conn.commit()
    conn.close()
    log_analysis("daily_digest", f"patterns={n_pat} rules={n_rules} date={digest_date}")
    print(f"digest date={digest_date} processed={n_pat} rules_upserted={n_rules}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())