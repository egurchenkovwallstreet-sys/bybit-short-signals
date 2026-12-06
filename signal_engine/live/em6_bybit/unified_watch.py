"""Один проход top-N: NB1 watch + 3TF/4TF + NB3 претенденты (общие M15/флэт)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Callable

import config
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.nb3_watch import nb3_stoch_side
from signal_engine.live.em6_bybit.nw_entry_filters import (
    em6_entry_flat_blocked,
    quad_stoch_side,
    stoch_meta_last_closed,
    stoch_watch_side,
    stochastic_d_smoothed,
    triple_stoch_side,
)
from signal_engine.live.em6_bybit.rest_nw_universe import (
    StochWatchCandidate,
    fetch_klines_ohlc,
    fetch_stoch_d,
    htf_confirms_last_arrow,
    stoch_d_from_ohlc_pack,
    watch_universe_symbols,
)
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)


@dataclass
class UnifiedWatchScanResult:
    nb1_watch: list[StochWatchCandidate]
    triple_stoch: list[StochWatchCandidate]
    quad_stoch: list[StochWatchCandidate]
    nb3_watch: list[StochWatchCandidate]


def scan_unified_watch_universe(
    http: Any,
    *,
    now_ms: int,
    symbol_limit: int | None = None,
    symbols: list[str] | None = None,
    include_nb3: bool = True,
    on_nb1_found: Callable[[StochWatchCandidate], None] | None = None,
) -> UnifiedWatchScanResult:
    """Топ-N turnover≥1M: один цикл по символам, разнесение по линиям."""
    t0 = time.time()
    lim = symbol_limit or config.em6_bybit_nw_universe_top()
    stoch_iv = config.em6_bybit_entry_interval()
    arrow_iv = config.em6_bybit_entry_arrow_interval()
    htf_iv = config.em6_bybit_htf_interval()
    min_turn = config.em6_bybit_watch_min_turnover_usdt()
    need = config.em6_bybit_nw_kline_limit()
    nb3_on = include_nb3 and config.em6_nb3_enabled()
    long_max = config.em6_nb3_stoch_long_max()
    short_min = config.em6_nb3_stoch_short_min()

    log.info(
        "em6 unified watch start: top %s (NB1 %s+4h, NB3=%s, turnover≥%.0f)",
        lim,
        stoch_iv,
        "on" if nb3_on else "off",
        min_turn,
    )

    from signal_engine.live.em6_bybit.entry_research import (
        enrich_candidate_entry_filters,
    )

    def _watch_filt(
        sym: str, side: Side, raw: dict[str, Any]
    ) -> dict[str, Any]:
        if config.em6_bybit_watch_enrich_research():
            return enrich_candidate_entry_filters(
                http, sym, side, raw, now_ms=now_ms
            )
        return dict(raw)

    nb1_watch: list[StochWatchCandidate] = []
    triple_stoch: list[StochWatchCandidate] = []
    quad_stoch: list[StochWatchCandidate] = []
    nb3_watch: list[StochWatchCandidate] = []

    sym_list = watch_universe_symbols(http, limit=lim, symbols=symbols)
    if symbols is not None:
        log.info(
            "em6 unified watch batch: %s symbols (universe top %s)",
            len(sym_list),
            lim,
        )

    for sym in sym_list:
        pack = fetch_klines_ohlc(http, sym, interval=stoch_iv, limit=need)
        if pack is None:
            continue
        closes, stamps, highs, lows = pack
        bars = [
            Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
            for i in range(len(closes))
        ]
        closed = closed_bars(bars, stoch_iv, now_ms)
        if len(closed) < config.em6_bybit_stoch_k_len():
            continue
        h_list = [b.high for b in closed]
        l_list = [b.low for b in closed]
        c_list = [b.close for b in closed]
        i = len(c_list) - 1
        flat_block, flat_meta = em6_entry_flat_blocked(
            h_list, l_list, i, interval=stoch_iv
        )
        if flat_block:
            log.debug(
                "em6 flat skip %s: range %.2f%% <= %.2f%%",
                sym,
                flat_meta.get("flat_range_pct"),
                flat_meta.get("flat_max_range_pct"),
            )
            continue

        d = stochastic_d_smoothed(h_list, l_list, c_list, i)
        close = float(c_list[i])

        if nb3_on and d is not None:
            m15_nb3_zone = d <= long_max + 1e-9 or d + 1e-9 >= short_min
            if m15_nb3_zone:
                pack3 = fetch_klines_ohlc(http, sym, interval="3", limit=need)
                pack5 = fetch_klines_ohlc(http, sym, interval="5", limit=need)
                d3 = stoch_d_from_ohlc_pack(pack3, "3", now_ms=now_ms)
                d5 = stoch_d_from_ohlc_pack(pack5, "5", now_ms=now_ms)
                d15 = float(d)
                nb3_side = nb3_stoch_side(
                    d3, d5, d15, long_max=long_max, short_min=short_min
                )
                if nb3_side is not None:
                    nb3_filt: dict[str, Any] = {
                        "nb3_stoch_mtf": True,
                        "stoch_d_m3": round(float(d3), 2) if d3 is not None else None,
                        "stoch_d_m5": round(float(d5), 2) if d5 is not None else None,
                        "stoch_d_m15": round(d15, 2),
                        "stoch_d": round(d15, 2),
                        "stoch_ok": True,
                        "stoch_long_max": long_max,
                        "stoch_short_min": short_min,
                        "watch_mode": "nb3_stoch_m3_m5_m15",
                        "strategy_line": "nb3",
                        "signal_tf": stoch_iv,
                        "arrow_tf": arrow_iv,
                        "expected_side": nb3_side,
                        **flat_meta,
                    }
                    nb3_filt = _watch_filt(sym, nb3_side, nb3_filt)
                    nb3_watch.append(
                        StochWatchCandidate(
                            symbol=sym,
                            side=nb3_side,
                            close=close,
                            entry_filters=nb3_filt,
                        )
                    )

        d30: float | None = None
        d60: float | None = None
        d240: float | None = None
        if config.em6_nb2_enabled() and stoch_watch_side(d) is not None:
            d30 = fetch_stoch_d(http, sym, "30", now_ms=now_ms)
            d60 = fetch_stoch_d(http, sym, "60", now_ms=now_ms)
            triple_side = triple_stoch_side(d, d30, d60)
            if triple_side is not None:
                d240 = fetch_stoch_d(http, sym, "240", now_ms=now_ms)
                quad_side = quad_stoch_side(d, d30, d60, d240)
                triple_filt = _watch_filt(
                    sym,
                    triple_side,
                    {
                        "triple_stoch_mtf": True,
                        "stoch_d_m15": round(float(d), 2) if d is not None else None,
                        "stoch_d_m30": round(float(d30), 2) if d30 is not None else None,
                        "stoch_d_60": round(float(d60), 2) if d60 is not None else None,
                        "stoch_d_240": round(float(d240), 2) if d240 is not None else None,
                        "stoch_d": round(float(d), 2) if d is not None else None,
                        "stoch_ok": True,
                        "watch_mode": "triple_stoch_m15_m30_1h",
                    },
                )
                triple_stoch.append(
                    StochWatchCandidate(
                        symbol=sym,
                        side=triple_side,
                        close=close,
                        entry_filters=triple_filt,
                    )
                )
                if quad_side is not None:
                    quad_filt = _watch_filt(
                        sym,
                        quad_side,
                        {
                            "quad_stoch_mtf": True,
                            "stoch_d_m15": round(float(d), 2) if d is not None else None,
                            "stoch_d_m30": round(float(d30), 2) if d30 is not None else None,
                            "stoch_d_60": round(float(d60), 2) if d60 is not None else None,
                            "stoch_d_240": round(float(d240), 2) if d240 is not None else None,
                            "stoch_d": round(float(d), 2) if d is not None else None,
                            "stoch_ok": True,
                            "watch_mode": "quad_stoch_m15_m30_1h_4h",
                        },
                    )
                    quad_stoch.append(
                        StochWatchCandidate(
                            symbol=sym,
                            side=quad_side,
                            close=close,
                            entry_filters=quad_filt,
                        )
                    )

        expected = stoch_watch_side(d)
        if expected is None:
            continue
        pack_htf = fetch_klines_ohlc(http, sym, interval=htf_iv, limit=need)
        if pack_htf is None:
            continue
        htf_closes, htf_stamps, _, _ = pack_htf
        ok, hmeta = htf_confirms_last_arrow(htf_closes, htf_stamps, expected)
        if not ok:
            continue
        stoch = stoch_meta_last_closed(expected, h_list, l_list, c_list, bar_index=i)
        filt = _watch_filt(
            sym,
            expected,
            {
                **stoch,
                **hmeta,
                **flat_meta,
                "signal_tf": stoch_iv,
                "watch_mode": "stoch_m15_d",
                "arrow_tf": arrow_iv,
                "expected_side": expected,
            },
        )
        cand = StochWatchCandidate(
            symbol=sym,
            side=expected,
            close=close,
            entry_filters=filt,
        )
        nb1_watch.append(cand)
        if on_nb1_found is not None:
            try:
                on_nb1_found(cand)
            except Exception:
                log.exception("em6 watch on_found %s", sym)

    elapsed = time.time() - t0
    log.info(
        "em6 unified watch done: nb1=%s + %s 3TF + %s 4TF, nb3=%s (universe %s) in %.1fs",
        len(nb1_watch),
        len(triple_stoch),
        len(quad_stoch),
        len(nb3_watch),
        lim,
        elapsed,
    )
    return UnifiedWatchScanResult(
        nb1_watch=nb1_watch,
        triple_stoch=triple_stoch,
        quad_stoch=quad_stoch,
        nb3_watch=nb3_watch,
    )