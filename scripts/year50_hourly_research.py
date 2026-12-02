"""
Топ-50 перпов по среднему hourly turnover за год; поиск правил входа/выхода на 1h.
Цели: WR>60%, PF>1, максимум сделок при выполнении ограничений.
Train: первые 9 мес, validate: последние 3 мес.
"""
from __future__ import annotations

import json
import math
import statistics
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "year50_cache"
OUT = ROOT / "data" / "year50_research_report.json"
POOL_CACHE = ROOT / "data" / "year50_pool.json"
MIN_TEST_TRADES = 8
STRICT_WR = 60.0
STRICT_PF = 1.0
STRICT_MIN_SYMBOLS = 8
RELAX_WR = 58.0
RELAX_PF = 0.98
RELAX_MIN_SYMBOLS = 5
CACHE.mkdir(parents=True, exist_ok=True)
(ROOT / "data").mkdir(parents=True, exist_ok=True)

NOW_MS = int(time.time() * 1000)
YEAR_MS = 366 * 24 * 3_600_000
START_MS = NOW_MS - YEAR_MS
FEE_BPS_SIDE = 5.5  # taker per side ~0.055%
LEVERAGE = 10.0
TRAIN_FRAC = 0.75


def http_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as resp:
        return json.loads(resp.read().decode())


def linear_usdt_symbols() -> list[str]:
    data = http_json("https://api.bybit.com/v5/market/tickers?category=linear")
    rows = (data.get("result") or {}).get("list") or []
    syms = []
    for t in rows:
        s = str(t.get("symbol") or "")
        if s.endswith("USDT"):
            syms.append(s)
    return sorted(set(syms))


def fetch_1h(symbol: str) -> list[tuple]:
    path = CACHE / f"{symbol}_60_{START_MS}_{NOW_MS}.json"
    if path.is_file():
        cached = [tuple(x) for x in json.loads(path.read_text(encoding="utf-8"))]
        if len(cached) >= 3500:
            return cached
    by_ts: dict[int, tuple] = {}
    cursor_end = NOW_MS
    while cursor_end > START_MS:
        qs = urllib.parse.urlencode(
            {
                "category": "linear",
                "symbol": symbol,
                "interval": "60",
                "start": START_MS,
                "end": cursor_end,
                "limit": 1000,
            }
        )
        data = http_json(f"https://api.bybit.com/v5/market/kline?{qs}")
        rows = (data.get("result") or {}).get("list") or []
        if not rows:
            break
        oldest = None
        for r in rows:
            ts = int(r[0])
            if ts < START_MS or ts > NOW_MS:
                continue
            turn = float(r[6]) if len(r) > 6 else float(r[5]) * float(r[4])
            by_ts[ts] = (
                ts,
                float(r[1]),
                float(r[2]),
                float(r[3]),
                float(r[4]),
                float(r[5]),
                turn,
            )
            if oldest is None or ts < oldest:
                oldest = ts
        if oldest is None:
            break
        if oldest <= START_MS + 3_600_000:
            break
        cursor_end = oldest - 1
        time.sleep(0.04)
        if len(rows) < 1000:
            break
    uniq = sorted(by_ts.values(), key=lambda x: x[0])
    if len(uniq) >= 500:
        path.write_text(json.dumps(uniq), encoding="utf-8")
    return uniq


def avg_hourly_turnover(bars: list[tuple]) -> float:
    if not bars:
        return 0.0
    turns = [b[6] for b in bars]
    return float(statistics.mean(turns))


def rank_top50(symbols: list[str], pool: int = 120) -> list[str]:
    """Грубый отбор по 24h tickers, затем точный топ-50 по среднему turnover на 1h за год."""
    tick = http_json("https://api.bybit.com/v5/market/tickers?category=linear")
    rows = (tick.get("result") or {}).get("list") or []
    rank24: list[tuple[float, str]] = []
    sym_set = set(symbols)
    for t in rows:
        s = str(t.get("symbol") or "")
        if s not in sym_set:
            continue
        rank24.append((float(t.get("turnover24h") or 0), s))
    rank24.sort(reverse=True)
    seed = [s for _, s in rank24[:pool]]
    scored: list[tuple[float, str, int]] = []
    for i, sym in enumerate(seed):
        print(f"  fetch {i+1}/{len(seed)} {sym}", flush=True)
        bars = fetch_1h(sym)
        if len(bars) < 3500:
            continue
        scored.append((avg_hourly_turnover(bars), sym, len(bars)))
    scored.sort(reverse=True)
    top = [s for _, s, _ in scored[:50]]
    if len(top) >= 50:
        return top
    have = set(top)
    for _, s, _ in scored:
        if s not in have:
            top.append(s)
            have.add(s)
        if len(top) >= 50:
            break
    if len(top) < 50:
        for _, s in rank24:
            if s in have:
                continue
            top.append(s)
            have.add(s)
            if len(top) >= 50:
                break
    return top[:50]


def bars_to_np(bars: list[tuple]) -> dict[str, np.ndarray]:
    ts = np.array([b[0] for b in bars], dtype=np.int64)
    o = np.array([b[1] for b in bars])
    h = np.array([b[2] for b in bars])
    l = np.array([b[3] for b in bars])
    c = np.array([b[4] for b in bars])
    return {"ts": ts, "o": o, "h": h, "l": l, "c": c}


def ema(x: np.ndarray, span: int) -> np.ndarray:
    out = np.full_like(x, np.nan)
    if len(x) < span:
        return out
    a = 2.0 / (span + 1)
    out[span - 1] = np.mean(x[:span])
    for i in range(span, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def rsi(c: np.ndarray, period: int = 14) -> np.ndarray:
    d = np.diff(c, prepend=c[0])
    gain = np.where(d > 0, d, 0.0)
    loss = np.where(d < 0, -d, 0.0)
    out = np.full_like(c, np.nan)
    if len(c) <= period:
        return out
    avg_g = np.mean(gain[1 : period + 1])
    avg_l = np.mean(loss[1 : period + 1])
    for i in range(period, len(c)):
        if i > period:
            avg_g = (avg_g * (period - 1) + gain[i]) / period
            avg_l = (avg_l * (period - 1) + loss[i]) / period
        if avg_l < 1e-12:
            out[i] = 100.0
        else:
            out[i] = 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def range_pct(h: np.ndarray, l: np.ndarray, c: np.ndarray, i: int, lookback: int) -> float:
    j0 = max(0, i - lookback + 1)
    hi = float(np.max(h[j0 : i + 1]))
    lo = float(np.min(l[j0 : i + 1]))
    mid = (hi + lo) / 2.0
    if mid <= 0:
        return 0.0
    return (hi - lo) / mid * 100.0


@dataclass
class RuleSpec:
    name: str
    kind: str  # trend | reversal
    params: dict


@dataclass
class ExitSpec:
    name: str
    params: dict


def signals(b: dict, rule: RuleSpec) -> list[tuple[int, str]]:
    """Возвращает (bar_index, side) на закрытии бара."""
    c, h, l, o = b["c"], b["h"], b["l"], b["o"]
    n = len(c)
    out: list[tuple[int, str]] = []
    p = rule.params

    if rule.name == "brk_expansion":
        lb = int(p["lookback"])
        min_rng = float(p["min_range_pct"])
        buf = float(p["break_buf_pct"]) / 100.0
        for i in range(lb + 2, n - 1):
            rp = range_pct(h, l, c, i, lb)
            if rp < min_rng:
                continue
            hh = float(np.max(h[i - lb : i]))
            ll = float(np.min(l[i - lb : i]))
            if c[i] > hh * (1 + buf) and c[i] > o[i]:
                out.append((i, "long"))
            elif c[i] < ll * (1 - buf) and c[i] < o[i]:
                out.append((i, "short"))

    elif rule.name == "ema_pullback":
        fast, slow = int(p["ema_fast"]), int(p["ema_slow"])
        touch = float(p["touch_pct"]) / 100.0
        ef, es = ema(c, fast), ema(c, slow)
        for i in range(slow + 2, n - 1):
            if np.isnan(ef[i]) or np.isnan(es[i]):
                continue
            if ef[i] > es[i] and c[i] > ef[i]:
                if l[i] <= ef[i] * (1 + touch) and c[i] > o[i]:
                    out.append((i, "long"))
            elif ef[i] < es[i] and c[i] < ef[i]:
                if h[i] >= ef[i] * (1 - touch) and c[i] < o[i]:
                    out.append((i, "short"))

    elif rule.name == "rsi_reversal":
        lo, hi = float(p["rsi_lo"]), float(p["rsi_hi"])
        r = rsi(c, int(p.get("rsi_period", 14)))
        min_body = float(p.get("min_body_pct", 0.15)) / 100.0
        for i in range(20, n - 1):
            if np.isnan(r[i]):
                continue
            body = abs(c[i] - o[i]) / max(c[i], 1e-12)
            if body < min_body:
                continue
            if r[i] < lo and c[i] > o[i]:
                out.append((i, "long"))
            elif r[i] > hi and c[i] < o[i]:
                out.append((i, "short"))

    elif rule.name == "stretch_fade":
        lb = int(p["lookback"])
        stretch = float(p["stretch_pct"]) / 100.0
        for i in range(lb + 2, n - 1):
            base = float(np.mean(c[i - lb : i]))
            if base <= 0:
                continue
            dev = (c[i] - base) / base
            if dev <= -stretch and c[i] > o[i]:
                out.append((i, "long"))
            elif dev >= stretch and c[i] < o[i]:
                out.append((i, "short"))

    elif rule.name == "impulse_pause":
        lb = int(p["impulse_bars"])
        move = float(p["min_move_pct"]) / 100.0
        pause = int(p["pause_bars"])
        for i in range(lb + pause + 2, n - 1):
            ref = c[i - lb - pause]
            if ref <= 0:
                continue
            imp = (c[i - pause] - ref) / ref
            if imp >= move:
                if all(c[i - pause + k] <= c[i - pause + k + 1] for k in range(pause - 1)):
                    if c[i] > o[i] and c[i] > c[i - 1]:
                        out.append((i, "long"))
            elif imp <= -move:
                if all(c[i - pause + k] >= c[i - pause + k + 1] for k in range(pause - 1)):
                    if c[i] < o[i] and c[i] < c[i - 1]:
                        out.append((i, "short"))

    return out


def simulate(
    b: dict,
    entries: list[tuple[int, str]],
    exit: ExitSpec,
    i0: int,
    i1: int,
) -> list[float]:
    """PnL в % от цены (до плеча), net of fees."""
    o, h, l, c = b["o"], b["h"], b["l"], b["c"]
    fee = FEE_BPS_SIDE / 10000.0 * 2.0
    pnls: list[float] = []
    used_until = i0

    for idx, side in entries:
        if idx < i0 or idx >= i1:
            continue
        if idx <= used_until:
            continue
        entry_i = idx + 1
        if entry_i >= i1:
            break
        entry = float(o[entry_i])
        if entry <= 0:
            continue
        stop_dist = None
        tp_dist = None
        ep = exit.params
        atr_lb = int(ep.get("atr_lb", 14))
        j0 = max(0, entry_i - atr_lb)
        tr = []
        for k in range(j0, entry_i):
            tr.append(max(h[k] - l[k], abs(h[k] - c[k - 1] if k > 0 else 0)))
        atr = float(np.mean(tr)) if tr else entry * 0.01
        if side == "long":
            stop = entry - atr * float(ep.get("stop_atr", 1.5))
            tp = entry + atr * float(ep.get("tp_atr", 2.0))
        else:
            stop = entry + atr * float(ep.get("stop_atr", 1.5))
            tp = entry - atr * float(ep.get("tp_atr", 2.0))

        max_bars = int(ep.get("max_bars", 48))
        exit_px = None
        for k in range(entry_i, min(entry_i + max_bars, i1)):
            if side == "long":
                if l[k] <= stop:
                    exit_px = stop
                    break
                if h[k] >= tp:
                    exit_px = tp
                    break
                if ep.get("trail_atr"):
                    trail = c[k] - atr * float(ep["trail_atr"])
                    stop = max(stop, trail)
            else:
                if h[k] >= stop:
                    exit_px = stop
                    break
                if l[k] <= tp:
                    exit_px = tp
                    break
                if ep.get("trail_atr"):
                    trail = c[k] + atr * float(ep["trail_atr"])
                    stop = min(stop, trail)
        if exit_px is None:
            exit_i = min(entry_i + max_bars, i1 - 1)
            exit_px = float(c[exit_i])
        if side == "long":
            raw = (exit_px - entry) / entry
        else:
            raw = (entry - exit_px) / entry
        raw = raw * LEVERAGE - fee * LEVERAGE
        pnls.append(raw * 100.0)
        used_until = entry_i + max_bars

    return pnls


def stats(pnls: list[float]) -> dict:
    if not pnls:
        return {"n": 0, "wr": 0.0, "pf": 0.0, "avg": 0.0, "sum": 0.0}
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x <= 0]
    gw = sum(wins)
    gl = abs(sum(losses))
    pf = gw / gl if gl > 1e-9 else (999.0 if gw > 0 else 0.0)
    return {
        "n": len(pnls),
        "wr": len(wins) / len(pnls) * 100.0,
        "pf": pf,
        "avg": statistics.mean(pnls),
        "sum": sum(pnls),
    }


def build_grid() -> list[tuple[RuleSpec, ExitSpec]]:
    rules: list[RuleSpec] = []
    for lb in (16, 24, 36):
        for mr in (2.5, 3.5, 4.5):
            rules.append(
                RuleSpec("brk_expansion", "trend", {"lookback": lb, "min_range_pct": mr, "break_buf_pct": 0.05})
            )
    for ef in (12, 20):
        rules.append(RuleSpec("ema_pullback", "trend", {"ema_fast": ef, "ema_slow": 50, "touch_pct": 0.35}))
    for lo, hi in ((28, 72), (32, 68), (25, 75)):
        rules.append(RuleSpec("rsi_reversal", "reversal", {"rsi_lo": lo, "rsi_hi": hi, "rsi_period": 14, "min_body_pct": 0.12}))
    for st in (4.0, 6.0, 8.0):
        rules.append(RuleSpec("stretch_fade", "reversal", {"lookback": 48, "stretch_pct": st}))
    for mv in (3.0, 5.0):
        rules.append(
            RuleSpec("impulse_pause", "trend", {"impulse_bars": 6, "min_move_pct": mv, "pause_bars": 3})
        )

    exits: list[ExitSpec] = []
    for sa, ta in ((1.0, 2.0), (1.2, 2.4), (1.5, 2.0), (1.8, 2.5), (1.5, 3.0), (2.0, 3.0)):
        for mb in (24, 36, 48):
            exits.append(ExitSpec("atr_bracket", {"atr_lb": 14, "stop_atr": sa, "tp_atr": ta, "max_bars": mb}))
        exits.append(
            ExitSpec(
                "atr_trail",
                {"atr_lb": 14, "stop_atr": sa, "tp_atr": ta, "max_bars": 48, "trail_atr": 0.8},
            )
        )
        exits.append(
            ExitSpec(
                "atr_trail",
                {"atr_lb": 14, "stop_atr": sa, "tp_atr": ta, "max_bars": 72, "trail_atr": 1.2},
            )
        )
    pairs = []
    for r in rules:
        for e in exits:
            pairs.append((r, e))
    return pairs


def row_key(row: dict) -> str:
    return json.dumps(
        {
            "rule": row["rule"],
            "rp": row["rule_params"],
            "exit": row["exit"],
            "ep": row["exit_params"],
            "kind": row["kind"],
        },
        sort_keys=True,
    )


def aggregate_rows(rows: list[dict]) -> dict:
    n_sym = len(rows)
    tot_n = sum(r["all"]["n"] for r in rows)
    test_n = sum(r["test"]["n"] for r in rows)
    if test_n > 0:
        avg_wr = sum(r["test"]["wr"] * r["test"]["n"] for r in rows) / test_n
    else:
        avg_wr = statistics.mean(r["test"]["wr"] for r in rows)
    avg_pf = statistics.mean(r["test"]["pf"] for r in rows)
    med_pf = statistics.median(r["test"]["pf"] for r in rows)
    avg_all_wr = (
        sum(r["all"]["wr"] * r["all"]["n"] for r in rows) / tot_n if tot_n else 0.0
    )
    avg_all_pf = statistics.mean(r["all"]["pf"] for r in rows)
    return {
        "symbols_ok": n_sym,
        "trades_all": tot_n,
        "trades_test": test_n,
        "avg_test_wr": round(avg_wr, 2),
        "avg_test_pf": round(avg_pf, 3),
        "med_test_pf": round(med_pf, 3),
        "avg_all_wr": round(avg_all_wr, 2),
        "avg_all_pf": round(avg_all_pf, 3),
        "sample_symbols": [r["symbol"] for r in rows[:5]],
    }


def rank_score(agg: dict) -> float:
    wr = float(agg["avg_test_wr"])
    pf = max(float(agg.get("med_test_pf", agg["avg_test_pf"])), 0.01)
    n = float(agg["trades_test"])
    sym = float(agg["symbols_ok"])
    return (wr / 100.0) * math.log(pf) * math.sqrt(max(n, 1.0)) * (1.0 + sym / 50.0)


def main() -> None:
    print("=== Year-50 hourly rule mining ===", flush=True)
    top50: list[str] = []
    if OUT.is_file():
        try:
            prev = json.loads(OUT.read_text(encoding="utf-8"))
            top50 = list(prev.get("top50") or [])
        except (json.JSONDecodeError, OSError):
            top50 = []
    if len(top50) < 50:
        syms = linear_usdt_symbols()
        print(f"linear USDT symbols: {len(syms)}", flush=True)
        top50 = rank_top50(syms)
    print(f"TOP50: {top50}", flush=True)

    pairs = build_grid()
    print(f"grid pairs: {len(pairs)}", flush=True)
    pool: list[dict] = []
    from_pool = "--from-pool" in sys.argv and POOL_CACHE.is_file()
    if from_pool:
        pool = json.loads(POOL_CACHE.read_text(encoding="utf-8"))
        print(f"loaded pool rows={len(pool)}", flush=True)
    elif POOL_CACHE.is_file() and "--rerun" not in sys.argv:
        try:
            pool = json.loads(POOL_CACHE.read_text(encoding="utf-8"))
            if len(pool) > 1000:
                print(f"using cached pool rows={len(pool)}", flush=True)
                from_pool = True
        except (json.JSONDecodeError, OSError):
            pool = []

    if not from_pool:
        for sym_i, sym in enumerate(top50):
            bars = fetch_1h(sym)
            if len(bars) < 3500:
                continue
            b = bars_to_np(bars)
            split = int(len(b["c"]) * TRAIN_FRAC)
            for rule, exit in pairs:
                ent = signals(b, rule)
                train_pnls = simulate(b, ent, exit, 500, split)
                test_pnls = simulate(b, ent, exit, split, len(b["c"]) - 1)
                st_tr = stats(train_pnls)
                st_te = stats(test_pnls)
                comb = train_pnls + test_pnls
                st_all = stats(comb)
                if st_te["n"] < MIN_TEST_TRADES:
                    continue
                if st_all["n"] < 20:
                    continue
                pool.append(
                    {
                        "symbol": sym,
                        "rule": rule.name,
                        "kind": rule.kind,
                        "rule_params": rule.params,
                        "exit": exit.name,
                        "exit_params": exit.params,
                        "train": st_tr,
                        "test": st_te,
                        "all": st_all,
                    }
                )
            print(f"  done {sym_i+1}/{len(top50)} {sym} pool={len(pool)}", flush=True)
        POOL_CACHE.write_text(json.dumps(pool), encoding="utf-8")
        print(f"wrote pool cache {POOL_CACHE} rows={len(pool)}", flush=True)

    by_key: dict[str, list] = {}
    for row in pool:
        by_key.setdefault(row_key(row), []).append(row)

    all_aggs: list[dict] = []
    for key, rows in by_key.items():
        meta = json.loads(key)
        agg = {**meta, **aggregate_rows(rows)}
        agg["score"] = round(rank_score(agg), 4)
        all_aggs.append(agg)

    strict = [
        a
        for a in all_aggs
        if a["symbols_ok"] >= STRICT_MIN_SYMBOLS
        and a["avg_test_wr"] >= STRICT_WR
        and a["avg_test_pf"] >= STRICT_PF
    ]
    relaxed = [
        a
        for a in all_aggs
        if a["symbols_ok"] >= RELAX_MIN_SYMBOLS
        and a["avg_test_wr"] >= RELAX_WR
        and a["avg_test_pf"] >= RELAX_PF
        and a["trades_test"] >= 60
    ]

    near_miss = sorted(all_aggs, key=lambda x: (-x["score"], -x["trades_all"], -x["avg_test_wr"]))[
        :40
    ]

    strict.sort(key=lambda x: (-x["trades_all"], -x["avg_test_wr"]))
    relaxed.sort(key=lambda x: (-x["trades_all"], -x["avg_test_wr"]))

    proposed: list[dict] = []
    src = strict[:5] if strict else relaxed[:8] if relaxed else near_miss[:5]
    for a in src:
        proposed.append(
            {
                "kind": a["kind"],
                "entry_rule": a["rule"],
                "entry_params": a["rp"],
                "exit_rule": a["exit"],
                "exit_params": a["ep"],
                "evidence": {
                    "symbols_ok": a["symbols_ok"],
                    "trades_test": a["trades_test"],
                    "avg_test_wr": a["avg_test_wr"],
                    "avg_test_pf": a["avg_test_pf"],
                },
            }
        )

    report = {
        "top50": top50,
        "start_ms": START_MS,
        "end_ms": NOW_MS,
        "pool_rows": len(pool),
        "constraints": {
            "strict": {
                "min_wr_test_pct": STRICT_WR,
                "min_pf_test": STRICT_PF,
                "min_symbols": STRICT_MIN_SYMBOLS,
            },
            "relaxed": {
                "min_wr_test_pct": RELAX_WR,
                "min_pf_test": RELAX_PF,
                "min_symbols": RELAX_MIN_SYMBOLS,
                "min_trades_test": 60,
            },
        },
        "rule_sets_passing_strict": strict[:25],
        "rule_sets_passing_relaxed": relaxed[:25],
        "rule_sets_near_miss": near_miss,
        "proposed_rules_draft": proposed,
    }
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2)[:14000], flush=True)
    print(f"\nWrote {OUT}", flush=True)


if __name__ == "__main__":
    main()