"""Один проход top-N: NB1 watch + NB3 претенденты (общий M15; флэт только NB3)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Callable

import config
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.nb3_watch import nb3_stoch_side
from signal_engine.live.em6_bybit.nb1_pretender import nb1_pretender_checks
from signal_engine.live.em6_bybit.nb1_watch_funnel import (
    NB1_FUNNEL_STAGE_FAIL_EMA_1H,
    NB1_FUNNEL_STAGE_FAIL_EMA_M15,
    NB1_FUNNEL_STAGE_FAIL_HTF,
    NB1_FUNNEL_STAGE_WATCH_OK,
    nb1_funnel_stage_from_pretender,
)
from signal_engine.live.em6_bybit.nw_entry_filters import (
    em6_entry_flat_blocked,
    stoch_watch_side,
    stochastic_d_smoothed,
)
from signal_engine.live.em6_bybit.rest_nw_universe import (
    StochWatchCandidate,
    fetch_klines_ohlc,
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
    nb1_funnel: dict[str, list[StochWatchCandidate]]
    ema_m30_up: list[dict[str, Any]]
    ema_m30_down: list[dict[str, Any]]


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
        "em6 unified watch start: top %s (NB1 %s+HTF, NB3=%s, turnover≥%.0f)",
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
    nb3_watch: list[StochWatchCandidate] = []
    nb1_funnel: dict[str, list[StochWatchCandidate]] = {
        NB1_FUNNEL_STAGE_WATCH_OK: [],
        NB1_FUNNEL_STAGE_FAIL_HTF: [],
        NB1_FUNNEL_STAGE_FAIL_EMA_M15: [],
        NB1_FUNNEL_STAGE_FAIL_EMA_1H: [],
    }
    ema_m30_up: list[dict[str, Any]] = []
    ema_m30_down: list[dict[str, Any]] = []
    m30_need = (
        100
        + config.em6_bybit_ema_m30_trend_lookback_bars()
        + 4
    )

    sym_list = watch_universe_symbols(http, limit=lim, symbols=symbols)
    if symbols is not None:
        log.info(
            "em6 unified watch batch: %s symbols (universe top %s)",
            len(sym_list),
            lim,
        )

    from signal_engine.live.em6_bybit.ema_m30_trend import classify_symbol_ema_m30_trend

    for sym in sym_list:
        pack30 = fetch_klines_ohlc(http, sym, interval="30", limit=max(m30_need, 160))
        if pack30 is not None:
            c30, s30, h30, l30 = pack30
            row = classify_symbol_ema_m30_trend(
                c30, s30, h30, l30, symbol=sym, now_ms=now_ms
            )
            if row is not None:
                if row.get("trend") == "up":
                    ema_m30_up.append(row)
                elif row.get("trend") == "down":
                    ema_m30_down.append(row)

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

        d = stochastic_d_smoothed(h_list, l_list, c_list, i)
        close = float(c_list[i])

        if nb3_on and d is not None:
            m15_nb3_zone = d <= long_max + 1e-9 or d + 1e-9 >= short_min
            if m15_nb3_zone:
                flat_block, flat_meta = em6_entry_flat_blocked(
                    h_list, l_list, i, interval=stoch_iv
                )
                if flat_block:
                    log.debug(
                        "em6 flat skip nb3 %s: range %.2f%% <= %.2f%%",
                        sym,
                        flat_meta.get("flat_range_pct"),
                        flat_meta.get("flat_max_range_pct"),
                    )
                else:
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

        expected = stoch_watch_side(d)
        if expected is None:
            continue
        pack_htf = fetch_klines_ohlc(http, sym, interval=htf_iv, limit=need)
        if pack_htf is None:
            continue
        htf_closes, htf_stamps, htf_highs, htf_lows = pack_htf
        htf_bars = [
            Bar(htf_stamps[j], htf_closes[j], htf_highs[j], htf_lows[j], htf_closes[j], 0.0)
            for j in range(len(htf_closes))
        ]
        htf_closed = closed_bars(htf_bars, htf_iv, now_ms)
        if not htf_closed:
            continue
        h1_h = [b.high for b in htf_closed]
        h1_l = [b.low for b in htf_closed]
        h1_c = [b.close for b in htf_closed]
        h1_stamps = [int(b.timestamp) for b in htf_closed]
        m15_bar_ts = int(closed[-1].timestamp) if closed else 0
        h1_bar_ts = int(htf_closed[-1].timestamp)
        pret_ok, pret_meta = nb1_pretender_checks(
            side=expected,
            m15_highs=h_list,
            m15_lows=l_list,
            m15_closes=c_list,
            h1_closes=h1_c,
            h1_timestamps=h1_stamps,
            h1_highs=h1_h,
            h1_lows=h1_l,
            m15_bar_ts=m15_bar_ts,
            h1_bar_ts=h1_bar_ts,
            m15_interval=stoch_iv,
            require_stoch_kd=False,
        )
        funnel_stage = nb1_funnel_stage_from_pretender(pret_ok, pret_meta)
        if funnel_stage is not None:
            funnel_raw = {
                **pret_meta,
                "signal_tf": stoch_iv,
                "expected_side": expected,
            }
            nb1_funnel[funnel_stage].append(
                StochWatchCandidate(
                    symbol=sym,
                    side=expected,
                    close=close,
                    entry_filters=funnel_raw,
                )
            )
        if not pret_ok:
            log.debug("em6 nb1 skip %s: %s", sym, pret_meta.get("nb1_reason"))
            continue
        filt = _watch_filt(
            sym,
            expected,
            {
                **pret_meta,
                "signal_tf": stoch_iv,
                "watch_mode": "nb1_pretender_v2",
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
        "em6 unified watch done: nb1=%s, nb3=%s (universe %s) in %.1fs",
        len(nb1_watch),
        len(nb3_watch),
        lim,
        elapsed,
    )
    return UnifiedWatchScanResult(
        nb1_watch=nb1_watch,
        triple_stoch=[],
        quad_stoch=[],
        nb3_watch=nb3_watch,
        nb1_funnel=nb1_funnel,
        ema_m30_up=ema_m30_up,
        ema_m30_down=ema_m30_down,
    )