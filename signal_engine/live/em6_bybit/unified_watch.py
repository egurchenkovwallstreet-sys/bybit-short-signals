"""Один проход top-N: NB1 претенденты M30 + NB3 (legacy, если включён)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Callable

import config
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.nb1_m30_pretender import (
    m30_stoch_watch_side,
    nb1_m30_pretender_ok,
)
from signal_engine.live.em6_bybit.nb1_selection_pyramid import (
    Nb1PyramidBatch,
    _sym_row,
)
from signal_engine.live.em6_bybit.nb3_watch import nb3_stoch_side
from signal_engine.live.em6_bybit.nw_entry_filters import (
    em6_entry_flat_blocked,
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
    nb1_pyramid_batch: Nb1PyramidBatch | None = None


def scan_unified_watch_universe(
    http: Any,
    *,
    now_ms: int,
    symbol_limit: int | None = None,
    symbols: list[str] | None = None,
    include_nb3: bool = True,
    on_nb1_found: Callable[[StochWatchCandidate], None] | None = None,
) -> UnifiedWatchScanResult:
    """Топ-N turnover≥1M: NB1 — флэт M15 + стох/EMA M30; NB3 — без изменений."""
    t0 = time.time()
    lim = symbol_limit or config.em6_bybit_nw_universe_top()
    stoch_iv = config.em6_bybit_entry_interval()
    arrow_iv = config.em6_bybit_entry_arrow_interval()
    min_turn = config.em6_bybit_watch_min_turnover_usdt()
    need = config.em6_bybit_nw_kline_limit()
    nb3_on = include_nb3 and config.em6_nb3_enabled()
    long_max = config.em6_nb3_stoch_long_max()
    short_min = config.em6_nb3_stoch_short_min()
    m30_need = max(need, 260)

    log.info(
        "em6 unified watch start: top %s (NB1 M30 pretender, NB3=%s, turnover≥%.0f)",
        lim,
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
    pyramid = Nb1PyramidBatch()

    sym_list = watch_universe_symbols(http, limit=lim, symbols=symbols)
    if symbols is not None:
        log.info(
            "em6 unified watch batch: %s symbols (universe top %s)",
            len(sym_list),
            lim,
        )

    for sym in sym_list:
        pyramid.bump("universe")
        pack15 = fetch_klines_ohlc(http, sym, interval=stoch_iv, limit=need)
        if pack15 is None:
            pyramid.drop("no_klines_m15")
            continue
        c15, s15, h15, l15 = pack15
        bars15 = [
            Bar(s15[i], c15[i], h15[i], l15[i], c15[i], 0.0)
            for i in range(len(c15))
        ]
        closed15 = closed_bars(bars15, stoch_iv, now_ms)
        if len(closed15) < config.em6_bybit_stoch_k_len():
            pyramid.drop("warmup_m15")
            continue
        h15_list = [b.high for b in closed15]
        l15_list = [b.low for b in closed15]
        c15_list = [b.close for b in closed15]
        i15 = len(c15_list) - 1
        d15 = stochastic_d_smoothed(h15_list, l15_list, c15_list, i15)
        close15 = float(c15_list[i15])

        flat_block, flat_meta = em6_entry_flat_blocked(
            h15_list, l15_list, i15, interval=stoch_iv
        )
        if flat_block:
            pyramid.drop("flat_m15")
            log.debug(
                "em6 flat skip %s: range %.2f%% <= %.2f%%",
                sym,
                flat_meta.get("flat_range_pct"),
                flat_meta.get("flat_max_range_pct"),
            )
            continue
        pyramid.bump("pass_flat")
        flat_row = _sym_row(
            sym,
            extra={
                "flat_range_pct": flat_meta.get("flat_range_pct"),
                "stoch_d_m15": round(float(d15), 2) if d15 is not None else None,
            },
        )
        pyramid.add_symbol("pass_flat", flat_row)

        if nb3_on and d15 is not None:
            m15_nb3_zone = d15 <= long_max + 1e-9 or d15 + 1e-9 >= short_min
            if m15_nb3_zone:
                pack3 = fetch_klines_ohlc(http, sym, interval="3", limit=need)
                pack5 = fetch_klines_ohlc(http, sym, interval="5", limit=need)
                d3 = stoch_d_from_ohlc_pack(pack3, "3", now_ms=now_ms)
                d5 = stoch_d_from_ohlc_pack(pack5, "5", now_ms=now_ms)
                nb3_side = nb3_stoch_side(
                    d3, d5, float(d15), long_max=long_max, short_min=short_min
                )
                if nb3_side is not None:
                    nb3_filt: dict[str, Any] = {
                        "nb3_stoch_mtf": True,
                        "stoch_d_m3": round(float(d3), 2) if d3 is not None else None,
                        "stoch_d_m5": round(float(d5), 2) if d5 is not None else None,
                        "stoch_d_m15": round(float(d15), 2),
                        "stoch_d": round(float(d15), 2),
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
                            close=close15,
                            entry_filters=nb3_filt,
                        )
                    )

        pack30 = fetch_klines_ohlc(http, sym, interval="30", limit=m30_need)
        if pack30 is None:
            pyramid.drop("no_klines_m30")
            continue
        c30, s30, h30, l30 = pack30
        bars30 = [
            Bar(s30[i], c30[i], h30[i], l30[i], c30[i], 0.0)
            for i in range(len(c30))
        ]
        closed30 = closed_bars(bars30, "30", now_ms)
        if len(closed30) < config.em6_bybit_stoch_k_len():
            pyramid.drop("warmup_m30")
            continue
        h30 = [b.high for b in closed30]
        l30 = [b.low for b in closed30]
        c30_list = [b.close for b in closed30]
        i30 = len(c30_list) - 1
        d30 = stochastic_d_smoothed(h30, l30, c30_list, i30)
        expected = m30_stoch_watch_side(d30)
        if expected is None:
            pyramid.drop("m30_stoch_mid")
            continue
        pyramid.bump("pass_m30_zone")
        zone_row = _sym_row(
            sym,
            side=expected,
            extra={
                "stoch_d_m30": round(float(d30), 2) if d30 is not None else None,
            },
        )
        pyramid.add_symbol("pass_m30_zone", zone_row)
        pret_ok, pret_meta = nb1_m30_pretender_ok(expected, c30_list)
        if not pret_ok:
            reason = str(pret_meta.get("nb1_reason") or "m30_ema")
            pyramid.drop(reason)
            log.debug("em6 nb1 skip %s: %s", sym, pret_meta.get("nb1_reason"))
            continue
        pyramid.bump("pass_m30_ema")
        pyramid.add_symbol(
            "pass_m30_ema",
            _sym_row(
                sym,
                side=expected,
                extra={
                    "stoch_d_m30": round(float(d30), 2) if d30 is not None else None,
                    "ema200_m30": pret_meta.get("ema200_m30"),
                },
            ),
        )
        filt = _watch_filt(
            sym,
            expected,
            {
                **pret_meta,
                **flat_meta,
                "stoch_d": round(float(d30), 2) if d30 is not None else None,
                "stoch_d_m30": round(float(d30), 2) if d30 is not None else None,
                "stoch_ok": True,
                "stoch_long_max": 20.0,
                "stoch_short_min": 80.0,
                "arrow_tf": arrow_iv,
                "expected_side": expected,
            },
        )
        cand = StochWatchCandidate(
            symbol=sym,
            side=expected,
            close=float(c30_list[i30]),
            entry_filters=filt,
        )
        pyramid.bump("pretender")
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
        nb1_pyramid_batch=pyramid,
    )