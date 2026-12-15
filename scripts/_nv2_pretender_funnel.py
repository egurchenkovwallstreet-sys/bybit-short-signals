#!/usr/bin/env python3
"""Лестница отсева претендентов НВ2 (EMA200 4h panel → очередь NV2)."""
from __future__ import annotations

import json
import os
import sys
import time
from collections import Counter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.m30_ema200_priority_watch import (
    EMA_LEN,
    _closed_htf_closes,
    _emas_moving_toward_200,
    _last_price_cross_in_window,
    _price_on_breakout_side,
    _regime_price_opposite_before_cross,
    _side_zone,
    evaluate_nv2_ema200_pretender,
    nv2_ema200_panel_interval,
    scan_m30_ema200_priority_universe,
)
from signal_engine.live.em6_bybit.rest_nw_universe import watch_universe_symbols


def _http():
    from pybit.unified_trading import HTTP

    return HTTP(testnet=False, demo=True)


def funnel_symbol(
    http,
    sym: str,
    now_ms: int,
    *,
    interval: str,
) -> tuple[str | None, str | None]:
    """(best_long_reason, best_short_reason) — None если прошёл."""
    pack = _closed_htf_closes(http, sym, now_ms, interval=interval)
    if pack is None:
        return ("no_htf_bars", "no_htf_bars")
    c_list, ts_list = pack
    i = len(c_list) - 1
    out_l: str | None = None
    out_s: str | None = None
    for side in ("long", "short"):
        meta = evaluate_nv2_ema200_pretender(
            c_list, ts_list, i, now_ms=now_ms, side=side, interval=interval  # type: ignore[arg-type]
        )
        if meta.get("h1_ema200_panel_hit"):
            if side == "long":
                out_l = None
            else:
                out_s = None
            continue
        r = str(meta.get("h1_panel_reason") or "unknown")
        if side == "long":
            out_l = r
        else:
            out_s = r
    return out_l, out_s


def main() -> None:
    now_ms = int(time.time() * 1000)
    http = _http()
    htf = nv2_ema200_panel_interval()
    top = config.em6_bybit_nw_universe_top()
    turnover = config.em6_bybit_watch_min_turnover_usdt()
    regime_d = config.em6_bybit_h1_ema200_panel_regime_days()
    breakout_d = config.em6_bybit_h1_ema200_panel_breakout_days()

    symbols = watch_universe_symbols(http, limit=top)
    print("=== НВ2 претенденты: конфиг ===")
    print(f"universe top={top} min_turnover24h={turnover:,.0f} USDT")
    print(f"EMA200 panel interval={htf} (4h=240)")
    print(f"regime_days={regime_d} breakout_days={breakout_d}")
    print(f"m30_ema200_priority_enabled={config.em6_bybit_m30_ema200_priority_enabled()}")
    print(f"nb2_enabled={config.em6_nb2_enabled()}")
    print()

    long_reasons: Counter[str] = Counter()
    short_reasons: Counter[str] = Counter()
    panel_long = 0
    panel_short = 0
    no_bars = 0

    for sym in symbols:
        pl, ps = funnel_symbol(http, sym, now_ms, interval=htf)
        if pl == "no_htf_bars" and ps == "no_htf_bars":
            no_bars += 1
            long_reasons["no_htf_bars"] += 1
            short_reasons["no_htf_bars"] += 1
            continue
        if pl is None:
            panel_long += 1
        else:
            long_reasons[pl] += 1
        if ps is None:
            panel_short += 1
        else:
            short_reasons[ps] += 1

    pr_short, pr_long = scan_m30_ema200_priority_universe(
        http, now_ms=now_ms, symbols=symbols
    )
    union_syms: set[str] = set()
    for r in pr_short + pr_long:
        s = str(r.get("symbol") or "")
        if s:
            union_syms.add(s)

    print("=== Лестница (каждая монета × 2 стороны long/short) ===")
    print(f"[1] Всего в universe (top turnover):     {len(symbols)}")
    print(f"[2] Нет 4h баров / мало данных:          {no_bars} монет (обе стороны)")
    print()
    print("--- LONG кандидат (close > EMA200 + пробой + режим + EMA50/100) ---")
    print(f"[✓] Прошли панель (long):                  {panel_long}")
    for reason, n in long_reasons.most_common(12):
        if reason == "no_htf_bars":
            continue
        print(f"[×] {reason}: {n}")
    print()
    print("--- SHORT кандидат (close < EMA200 + …) ---")
    print(f"[✓] Прошли панель (short):                 {panel_short}")
    for reason, n in short_reasons.most_common(12):
        if reason == "no_htf_bars":
            continue
        print(f"[×] {reason}: {n}")
    print()
    print("=== Итог движка (как strategy scan) ===")
    print(f"short_rows={len(pr_short)} long_rows={len(pr_long)} unique_symbols={len(union_syms)}")
    if pr_short:
        print("short:", ", ".join(f"{r['symbol']}" for r in pr_short[:20]))
    if pr_long:
        print("long:", ", ".join(f"{r['symbol']}" for r in pr_long[:20]))

    try:
        import redis

        rds = redis.Redis.from_url(os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0"))
        raw = rds.get("em6_bybit:snapshot")
        if raw:
            snap = json.loads(raw)
            s = snap.get("summary") or {}
            sh = snap.get("m30_ema200_priority_short_candidates") or []
            lo = snap.get("m30_ema200_priority_long_candidates") or []
            print()
            print("=== Redis snapshot (UI) ===")
            print(
                f"nb2_queue_count={s.get('nb2_queue_count')} "
                f"short_ui={len(sh)} long_ui={len(lo)} "
                f"panel_short_count={s.get('m30_ema200_priority_short_count')} "
                f"panel_long_count={s.get('m30_ema200_priority_long_count')}"
            )
            if sh or lo:
                for row in sh + lo:
                    ej = row.get("entry_json") or {}
                    print(
                        f"  {row.get('symbol')} {row.get('side')} "
                        f"path={ej.get('h1_panel_ema_path')} "
                        f"reason={ej.get('h1_panel_reason')}"
                    )
    except Exception as e:
        print("(redis snapshot skip:", e, ")")


if __name__ == "__main__":
    main()