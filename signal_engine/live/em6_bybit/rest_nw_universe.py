"""Топ ликвидных USDT-перп Bybit + NW Smoothers: вход M15, HTF 4h."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from collections.abc import Callable
from typing import Any

import config
from signal_engine.live.em6_bybit.nw_entry_filters import (
    em6_entry_flat_blocked,
    nw_entry_allowed,
    stoch_entry_ok,
    stoch_meta_last_closed,
    stoch_watch_side,
    stochastic_d_smoothed,
    quad_stoch_side,
    triple_stoch_side,
)
from signal_engine.live.em6_bybit.nadaraya_watson import (
    NwArrowSignal,
    NwSignal,
    Side,
    arrow_on_bar,
    cross_on_last_closed_bar,
    last_historical_arrow,
    nw_smoother_line,
)
import numpy as np
from signal_engine.swing_highs import closed_bars
from signal_engine.state import Bar

log = logging.getLogger(__name__)

_BAR_MS = {
    "3": 180_000,
    "5": 300_000,
    "15": 900_000,
    "30": 1_800_000,
    "60": 3_600_000,
    "240": 14_400_000,
    "D": 86_400_000,
}


def _bar_step_ms(interval: str) -> int:
    return _BAR_MS.get(interval, 3_600_000)


def htf_confirms_last_arrow(
    closes: list[float],
    timestamps: list[int],
    entry_side: Side,
) -> tuple[bool, dict]:
    """Последняя стрелка в истории HTF (не только на последней свече) совпадает с entry_side."""
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    repaint = config.em6_bybit_nw_entry_repaint()
    last = last_historical_arrow(closes, timestamps, h=h, window=window, repaint=repaint)
    if not last:
        return False, {"htf_ok": False, "htf_reason": "no_arrow"}
    ok = last["side"] == entry_side
    meta = {
        "htf_ok": ok,
        "htf_interval": config.em6_bybit_htf_interval(),
        "htf_last_side": last["side"],
        "htf_last_arrow_bar_ts": int(last["bar_ts"]),
        "htf_last_nw_out": float(last["out"]),
        "htf_entry_side": entry_side,
    }
    return ok, meta


def top_linear_usdt_symbols(
    http: Any,
    *,
    limit: int,
    min_turnover_usdt: float = 0,
) -> list[str]:
    try:
        tickers = (http.get_tickers(category="linear").get("result") or {}).get("list") or []
    except Exception:
        log.exception("em6 nw: get_tickers")
        return []
    ranked: list[tuple[float, str]] = []
    for t in tickers:
        sym = str(t.get("symbol") or "")
        if not sym.endswith("USDT"):
            continue
        turn = float(t.get("turnover24h") or 0)
        if min_turnover_usdt > 0 and turn + 1e-9 < min_turnover_usdt:
            continue
        ranked.append((turn, sym))
    ranked.sort(reverse=True)
    return [s for _, s in ranked[:limit]]


def watch_universe_symbols(
    http: Any,
    *,
    limit: int | None = None,
    symbols: list[str] | None = None,
) -> list[str]:
    """Топ-N по turnover24h с фильтром ликвидности (все линии претендентов)."""
    if symbols is not None:
        return symbols
    lim = limit or config.em6_bybit_nw_universe_top()
    return top_linear_usdt_symbols(
        http,
        limit=lim,
        min_turnover_usdt=config.em6_bybit_watch_min_turnover_usdt(),
    )


def stoch_d_last_closed_bar(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    stamps: list[int],
    interval: str,
    now_ms: int,
) -> tuple[float | None, float, int]:
    """%D на последнем закрытом баре; close и bar_ts."""
    bars = [
        Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, interval, now_ms)
    if len(closed) < config.em6_bybit_stoch_k_len():
        return None, 0.0, 0
    h_list = [b.high for b in closed]
    l_list = [b.low for b in closed]
    c_list = [b.close for b in closed]
    i = len(c_list) - 1
    d = stochastic_d_smoothed(h_list, l_list, c_list, i)
    return d, float(c_list[i]), int(closed[-1].timestamp)


def stoch_d_from_ohlc_pack(
    pack: tuple[list[float], list[int], list[float], list[float]] | None,
    interval: str,
    *,
    now_ms: int,
) -> float | None:
    if pack is None:
        return None
    closes, stamps, highs, lows = pack
    d, _, _ = stoch_d_last_closed_bar(
        closes, highs, lows, stamps, interval, now_ms
    )
    return d


def fetch_stoch_d(
    http: Any, symbol: str, interval: str, *, now_ms: int
) -> float | None:
    need = config.em6_bybit_nw_kline_limit()
    pack = fetch_klines_ohlc(http, symbol, interval=interval, limit=need)
    return stoch_d_from_ohlc_pack(pack, interval, now_ms=now_ms)


def fetch_klines_ohlc(
    http: Any, symbol: str, *, interval: str, limit: int
) -> tuple[list[float], list[int], list[float], list[float]] | None:
    min_need = (
        config.em6_bybit_nw_smoother_min_bars()
        if config.em6_bybit_use_nw_smoother()
        else config.em6_bybit_nw_min_bars()
    )
    try:
        resp = http.get_kline(
            category="linear",
            symbol=symbol,
            interval=str(interval),
            limit=min(limit, 1000),
        )
    except Exception:
        return None
    rows = (resp.get("result") or {}).get("list") or []
    if len(rows) < min_need:
        return None
    rows = list(reversed(rows))
    highs = [float(r[2]) for r in rows]
    lows = [float(r[3]) for r in rows]
    closes = [float(r[4]) for r in rows]
    stamps = [int(r[0]) for r in rows]
    return closes, stamps, highs, lows


def fetch_1h_closes(
    http: Any, symbol: str, *, limit: int
) -> tuple[list[float], list[int], list[float], list[float]] | None:
    return fetch_klines_ohlc(http, symbol, interval="60", limit=limit)


def nw_signal_for_closes(
    symbol: str,
    closes: list[float],
    timestamps: list[int],
    now_ms: int,
) -> NwSignal | None:
    bars = [
        Bar(timestamps[i], closes[i], closes[i], closes[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, "60", now_ms)
    if len(closed) < config.em6_bybit_nw_min_bars():
        return None
    c_list = [b.close for b in closed]
    t_list = [b.timestamp for b in closed]
    h = config.em6_bybit_nw_bandwidth()
    mult = config.em6_bybit_nw_mult()
    window = config.em6_bybit_nw_window()
    snap, side, kind = cross_on_last_closed_bar(
        c_list, t_list, h=h, mult=mult, window=window
    )
    if snap is None or side is None or kind is None:
        return None
    return NwSignal(
        symbol=symbol,
        side=side,
        kind=kind,
        bar_ts=snap.bar_ts,
        close=snap.close,
        out=snap.out,
        upper=snap.upper,
        lower=snap.lower,
        mae=snap.mae,
        bandwidth=h,
        mult=mult,
    )


@dataclass
class NwArrowScan:
    pending: list[NwArrowSignal]
    closed: list[NwArrowSignal]


def nw_arrows_for_closes(
    symbol: str,
    closes: list[float],
    timestamps: list[int],
    now_ms: int,
    *,
    interval: str = "60",
    highs: list[float] | None = None,
    lows: list[float] | None = None,
) -> NwArrowScan:
    """Стрелка на закрытом баре interval + претендент на формирующемся."""
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    min_need = config.em6_bybit_nw_smoother_min_bars()
    step_ms = _bar_step_ms(interval)
    if highs is None or lows is None or len(highs) != len(closes) or len(lows) != len(closes):
        highs = list(closes)
        lows = list(closes)
    bars = [
        Bar(timestamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
        for i in range(len(closes))
    ]
    closed = closed_bars(bars, interval, now_ms)
    pending: list[NwArrowSignal] = []
    confirmed: list[NwArrowSignal] = []

    if len(bars) >= min_need and len(closed) >= min_need:
        c_list = [b.close for b in closed]
        h_list = [b.high for b in closed]
        l_list = [b.low for b in closed]
        t_list = [b.timestamp for b in closed]
        i = len(c_list) - 1
        nw_out, side, arrow, bar_ts = arrow_on_bar(
            c_list, t_list, i, h=h, window=window, repaint=config.em6_bybit_nw_entry_repaint()
        )
        if side and arrow and bar_ts is not None:
            out_line = nw_smoother_line(
                np.asarray(c_list, dtype=float),
                h=h,
                window=window,
                repaint=config.em6_bybit_nw_entry_repaint(),
            )
            cur_nw = float(nw_out or out_line[i])
            allowed, filt = nw_entry_allowed(
                side=side,
                bar_index=i,
                current_nw=cur_nw,
                highs=h_list,
                lows=l_list,
                closes=c_list,
                out=out_line,
                interval=interval,
            )
            if allowed:
                filt["signal_tf"] = interval
                confirmed.append(
                    NwArrowSignal(
                        symbol=symbol,
                        side=side,
                        arrow=arrow,
                        bar_ts=bar_ts,
                        close=float(c_list[i]),
                        nw_out=cur_nw,
                        bandwidth=h,
                        pending=False,
                        entry_filters=filt,
                    )
                )
            else:
                log.debug(
                    "em6 nw skip %s %s bar=%s filters=%s",
                    symbol,
                    side,
                    bar_ts,
                    filt,
                )

    forming = bars[-1] if bars and (bars[-1].timestamp + step_ms > now_ms) else None
    if forming and len(bars) >= min_need:
        c_ext = [b.close for b in closed] + [float(forming.close)]
        t_ext = [b.timestamp for b in closed] + [int(forming.timestamp)]
        j = len(c_ext) - 1
        nw_out, side, arrow, bar_ts = arrow_on_bar(
            c_ext, t_ext, j, h=h, window=window, repaint=config.em6_bybit_nw_entry_repaint()
        )
        if side and arrow and bar_ts is not None:
            h_list = [b.high for b in closed]
            l_list = [b.low for b in closed]
            c_list = [b.close for b in closed]
            stoch = stoch_meta_last_closed(side, h_list, l_list, c_list)
            if not stoch.get("stoch_ok"):
                log.debug(
                    "em6 nw skip pending %s %s: stoch_k=%s",
                    symbol,
                    side,
                    stoch.get("stoch_k"),
                )
            else:
                pending.append(
                    NwArrowSignal(
                        symbol=symbol,
                        side=side,
                        arrow=arrow,
                        bar_ts=bar_ts,
                        close=float(c_ext[j]),
                        nw_out=float(nw_out or 0),
                        bandwidth=h,
                        pending=True,
                        entry_filters={**stoch, "signal_tf": interval, "pending": True},
                    )
                )
    return NwArrowScan(pending=pending, closed=confirmed)


def scan_nw_signals(
    http: Any,
    *,
    now_ms: int,
    symbol_limit: int | None = None,
) -> list[NwSignal]:
    lim = symbol_limit or config.em6_bybit_nw_universe_top()
    need = config.em6_bybit_nw_kline_limit()
    out: list[NwSignal] = []
    for sym in watch_universe_symbols(http, limit=lim):
        pack = fetch_1h_closes(http, sym, limit=need)
        if pack is None:
            continue
        closes, stamps, _hi, _lo = pack
        sig = nw_signal_for_closes(sym, closes, stamps, now_ms)
        if sig is not None:
            out.append(sig)
    return out


def scan_nw_arrows(
    http: Any,
    *,
    now_ms: int,
    symbol_limit: int | None = None,
) -> NwArrowScan:
    lim = symbol_limit or config.em6_bybit_nw_universe_top()
    need = config.em6_bybit_nw_kline_limit()
    entry_iv = config.em6_bybit_entry_interval()
    htf_iv = config.em6_bybit_htf_interval()
    pending: list[NwArrowSignal] = []
    closed: list[NwArrowSignal] = []
    for sym in watch_universe_symbols(http, limit=lim):
        pack = fetch_klines_ohlc(http, sym, interval=entry_iv, limit=need)
        if pack is None:
            continue
        closes, stamps, highs, lows = pack
        sc = nw_arrows_for_closes(
            sym,
            closes,
            stamps,
            now_ms,
            interval=entry_iv,
            highs=highs,
            lows=lows,
        )
        pack_htf = fetch_klines_ohlc(http, sym, interval=htf_iv, limit=need)
        htf_closes: list[float] = []
        htf_stamps: list[int] = []
        if pack_htf:
            htf_closes, htf_stamps, _, _ = pack_htf
        for sig in sc.closed:
            if sig.entry_filters.get("stoch_ok") is False:
                log.debug(
                    "em6 nw skip %s %s: stoch_k=%s",
                    sym,
                    sig.side,
                    sig.entry_filters.get("stoch_k"),
                )
                continue
            if not htf_closes:
                log.debug("em6 nw skip %s: no htf %s klines", sym, htf_iv)
                continue
            ok, hmeta = htf_confirms_last_arrow(htf_closes, htf_stamps, sig.side)
            if not ok:
                log.debug(
                    "em6 nw skip %s %s: htf last=%s",
                    sym,
                    sig.side,
                    hmeta.get("htf_last_side"),
                )
                continue
            filt = dict(sig.entry_filters)
            filt.update(hmeta)
            closed.append(
                NwArrowSignal(
                    symbol=sig.symbol,
                    side=sig.side,
                    arrow=sig.arrow,
                    bar_ts=sig.bar_ts,
                    close=sig.close,
                    nw_out=sig.nw_out,
                    bandwidth=sig.bandwidth,
                    pending=False,
                    entry_filters=filt,
                )
            )
        for sig in sc.pending:
            if sig.entry_filters.get("stoch_ok") is False:
                continue
            pend_filt = dict(sig.entry_filters or {})
            pend_filt.setdefault("signal_tf", entry_iv)
            pend_filt["pending"] = True
            if pack_htf:
                ok, hmeta = htf_confirms_last_arrow(htf_closes, htf_stamps, sig.side)
                pend_filt.update(hmeta)
                pend_filt["htf_would_ok"] = ok
            pending.append(
                NwArrowSignal(
                    symbol=sig.symbol,
                    side=sig.side,
                    arrow=sig.arrow,
                    bar_ts=sig.bar_ts,
                    close=sig.close,
                    nw_out=sig.nw_out,
                    bandwidth=sig.bandwidth,
                    pending=True,
                    entry_filters=pend_filt,
                )
            )
    return NwArrowScan(pending=pending, closed=closed)


@dataclass
class StochWatchCandidate:
    symbol: str
    side: Side
    close: float
    entry_filters: dict[str, Any]


@dataclass
class StochNwUniverseScan:
    """Топ-N: watch по стоху M15+4H; вход — стрелка NW на закрытом M15."""

    watch: list[StochWatchCandidate]
    entries: list[NwArrowSignal]


def _stoch_flat_from_watch_prefill(
    stoch_prefill: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    if stoch_prefill.get("flat_block"):
        return None
    m15_mode = stoch_prefill.get("watch_mode") == "nb1_m15_pretender"
    m30_mode = stoch_prefill.get("watch_mode") == "nb1_m30_pretender"
    pret_mode = m15_mode or m30_mode
    if not pret_mode and not stoch_prefill.get("stoch_ok"):
        return None
    if pret_mode and not stoch_prefill.get("stoch_kd_entry_ok"):
        return None
    stoch = {
        k: stoch_prefill[k]
        for k in stoch_prefill
        if k.startswith("stoch") or k in ("stoch_ok", "stoch_kd_entry_ok", "kd_cross")
    }
    if pret_mode:
        stoch.setdefault("stoch_ok", True)
    flat_meta = {k: stoch_prefill[k] for k in stoch_prefill if k.startswith("flat")}
    return stoch, flat_meta


def nw_last_closed_arrow_signal(
    symbol: str,
    now_ms: int,
    *,
    required_side: Side,
    stoch_interval: str,
    stoch_closes: list[float],
    stoch_timestamps: list[int],
    stoch_highs: list[float],
    stoch_lows: list[float],
    arrow_interval: str,
    arrow_closes: list[float],
    arrow_timestamps: list[int],
    arrow_highs: list[float],
    arrow_lows: list[float],
    stoch_prefill: dict[str, Any] | None = None,
) -> NwArrowSignal | None:
    """NW-стрелка на entry_arrow TF (lookback N); стох %D и флэт — последний закрытый M15."""
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    min_need = config.em6_bybit_nw_smoother_min_bars()
    lookback = (
        1
        if config.em6_bybit_use_nw_smoother()
        else config.em6_bybit_entry_arrow_lookback_bars()
    )
    if stoch_prefill is not None:
        pref = _stoch_flat_from_watch_prefill(stoch_prefill)
        if pref is None:
            return None
        stoch, flat_meta = pref
        stoch_tf = str(stoch_prefill.get("signal_tf") or stoch_interval)
    else:
        stoch_bars = [
            Bar(stoch_timestamps[i], stoch_closes[i], stoch_highs[i], stoch_lows[i], stoch_closes[i], 0.0)
            for i in range(len(stoch_closes))
        ]
        stoch_closed = closed_bars(stoch_bars, stoch_interval, now_ms)
        if not stoch_closed:
            return None
        sh_list = [b.high for b in stoch_closed]
        sl_list = [b.low for b in stoch_closed]
        sc_list = [b.close for b in stoch_closed]
        i_stoch = len(sc_list) - 1
        stoch = stoch_meta_last_closed(
            required_side, sh_list, sl_list, sc_list, bar_index=i_stoch
        )
        if not stoch.get("stoch_ok"):
            return None
        flat_block, flat_meta = em6_entry_flat_blocked(
            sh_list, sl_list, i_stoch, interval=stoch_interval
        )
        if flat_block:
            return None
        stoch_tf = stoch_interval
    bars = [
        Bar(arrow_timestamps[i], arrow_closes[i], arrow_highs[i], arrow_lows[i], arrow_closes[i], 0.0)
        for i in range(len(arrow_closes))
    ]
    closed = closed_bars(bars, arrow_interval, now_ms)
    if len(closed) < min_need:
        return None
    c_list = [b.close for b in closed]
    h_list = [b.high for b in closed]
    l_list = [b.low for b in closed]
    t_list = [b.timestamp for b in closed]
    i_last = len(c_list) - 1
    out_line = nw_smoother_line(
        np.asarray(c_list, dtype=float),
        h=h,
        window=window,
        repaint=config.em6_bybit_nw_entry_repaint(),
    )
    i0 = max(0, i_last - lookback + 1)
    hit: tuple[int, str, str, int] | None = None
    for i in range(i_last, i0 - 1, -1):
        nw_out, side, arrow, bar_ts = arrow_on_bar(
            c_list, t_list, i, h=h, window=window, repaint=config.em6_bybit_nw_entry_repaint()
        )
        if side and arrow and bar_ts is not None and side == required_side:
            hit = (i, arrow, str(side), int(bar_ts))
            break
    if hit is None:
        return None
    i, arrow, side, bar_ts = hit
    cur_nw = float(out_line[i])
    bars_ago = i_last - i
    wm = (stoch_prefill or {}).get("watch_mode")
    nb1_pret = wm in ("nb1_m15_pretender", "nb1_m30_pretender")
    entry_logic = (
        f"nb1_m15_pretender_kd_cross_nw_{arrow_interval}"
        if wm == "nb1_m15_pretender"
        else f"nb1_m30_pretender_kd_nw_{arrow_interval}"
        if wm == "nb1_m30_pretender"
        else f"stoch_m15_d_nw_{arrow_interval}"
    )
    return NwArrowSignal(
        symbol=symbol,
        side=side,
        arrow=arrow,
        bar_ts=bar_ts,
        close=float(c_list[i]),
        nw_out=cur_nw,
        bandwidth=h,
        pending=False,
        entry_filters={
            **stoch,
            **flat_meta,
            "stoch_tf": stoch_tf,
            "arrow_tf": arrow_interval,
            "signal_tf": arrow_interval,
            "entry_logic": entry_logic,
            "nw_out": cur_nw,
            "entry_arrow_lookback_bars": lookback,
            "entry_arrow_bars_ago": bars_ago,
            **(
                {"watch_mode": wm, "nb1_ok": True}
                if nb1_pret and wm
                else {}
            ),
        },
    )


def scan_stoch_watch_universe(
    http: Any,
    *,
    now_ms: int,
    symbol_limit: int | None = None,
    symbols: list[str] | None = None,
    on_found: Callable[[StochWatchCandidate], None] | None = None,
) -> tuple[
    list[StochWatchCandidate],
    list[StochWatchCandidate],
    list[StochWatchCandidate],
]:
    """Топ-N: watch (M15+4H), 3TF и 4TF — через unified scan (без NB3)."""
    from signal_engine.live.em6_bybit.unified_watch import scan_unified_watch_universe

    res = scan_unified_watch_universe(
        http,
        now_ms=now_ms,
        symbol_limit=symbol_limit,
        symbols=symbols,
        include_nb3=False,
        on_nb1_found=on_found,
    )
    return res.nb1_watch, res.triple_stoch, res.quad_stoch


def _nb1_entry_on_arrow_tf(
    cand: StochWatchCandidate,
    *,
    arrow_iv: str,
    now_ms: int,
    stoch_iv: str,
    pack15: tuple[list[float], list[int], list[float], list[float]],
    pack_arrow: tuple[list[float], list[int], list[float], list[float]],
    pret_meta: dict[str, Any],
) -> tuple[NwArrowSignal | None, str | None]:
    """K/D + NW-стрелка на последнем закрытом баре arrow_iv. None + drop_reason при отказе."""
    from signal_engine.live.em6_bybit.nb1_m15_pretender import m5_stoch_kd_cross_entry_ok

    s_closes, s_stamps, s_highs, s_lows = pack15
    a_closes, a_stamps, a_highs, a_lows = pack_arrow
    a_bars = [
        Bar(a_stamps[i], a_closes[i], a_highs[i], a_lows[i], a_closes[i], 0.0)
        for i in range(len(a_closes))
    ]
    a_closed = closed_bars(a_bars, arrow_iv, now_ms)
    if not a_closed:
        return None, "entry_arrow_warmup"
    ah = [b.high for b in a_closed]
    al = [b.low for b in a_closed]
    ac = [b.close for b in a_closed]
    bar_ts = int(a_closed[-1].timestamp)
    kd_ok, kd_meta = m5_stoch_kd_cross_entry_ok(cand.side, ah, al, ac, bar_ts=bar_ts)
    if not kd_ok:
        cross = kd_meta.get("kd_cross")
        return None, f"entry_stoch_kd_{arrow_iv}_{cross or 'no_cross'}"
    prefill = dict(pret_meta)
    prefill.update(kd_meta)
    prefill["stoch_kd_entry_ok"] = True
    prefill["stoch_ok"] = True
    prefill["signal_tf"] = stoch_iv
    prefill["entry_kd_tf"] = arrow_iv
    sig = nw_last_closed_arrow_signal(
        cand.symbol,
        now_ms,
        required_side=cand.side,
        stoch_interval=stoch_iv,
        stoch_closes=s_closes,
        stoch_timestamps=s_stamps,
        stoch_highs=s_highs,
        stoch_lows=s_lows,
        arrow_interval=arrow_iv,
        arrow_closes=a_closes,
        arrow_timestamps=a_stamps,
        arrow_highs=a_highs,
        arrow_lows=a_lows,
        stoch_prefill=prefill,
    )
    if sig is None:
        return None, f"no_{arrow_iv}m_arrow"
    return sig, None


def scan_stoch_entries_for_watch(
    http: Any,
    *,
    now_ms: int,
    watch: list[StochWatchCandidate],
    arrow_interval: str | None = None,
    use_watch_stoch_prefill: bool = False,
) -> tuple[list[NwArrowSignal], dict[str, Any]]:
    """Entry scan: претендент M15 + K/D и NW на M3, при отсутствии стрелки — на M5."""
    import time as _time

    from signal_engine.live.em6_bybit.em6_scan_schedule import (
        smoother_entry_m5_bar_open_ms,
    )

    entry_funnel: dict[str, Any] = {
        "counts": {},
        "dropouts": {},
        "bar_open_ms": smoother_entry_m5_bar_open_ms(now_ms),
    }
    counts: dict[str, int] = entry_funnel["counts"]
    drops: dict[str, int] = entry_funnel["dropouts"]

    def _drop(reason: str) -> None:
        drops[reason] = int(drops.get(reason, 0)) + 1

    if not watch:
        log.info("em6 entry scan skip: 0 watch candidates")
        counts["entry_scanned"] = 0
        return [], entry_funnel
    counts["entry_scanned"] = len(watch)
    t0 = _time.time()
    del use_watch_stoch_prefill, arrow_interval
    stoch_iv = config.em6_bybit_entry_interval()
    arrow_try = config.em6_bybit_entry_arrow_try_intervals()
    need = config.em6_bybit_nw_kline_limit()
    log.info(
        "em6 entry scan start: %s symbols (NW %s)",
        len(watch),
        "→".join(f"{iv}m" for iv in arrow_try),
    )
    from signal_engine.live.em6_bybit.nb1_m15_pretender import verify_nb1_m15_pretender_http

    entries: list[NwArrowSignal] = []
    max_age = config.em6_bybit_smoother_signal_max_age_ms()
    for cand in watch:
        pret_ok, pret_meta = verify_nb1_m15_pretender_http(
            http, cand.symbol, cand.side, now_ms
        )
        if not pret_ok:
            _drop(str(pret_meta.get("nb1_reason") or "entry_pret_fail"))
            continue
        counts["entry_pret_ok"] = int(counts.get("entry_pret_ok", 0)) + 1
        pack15 = fetch_klines_ohlc(http, cand.symbol, interval=stoch_iv, limit=need)
        packs: dict[str, tuple[list[float], list[int], list[float], list[float]] | None] = {
            iv: fetch_klines_ohlc(http, cand.symbol, interval=iv, limit=need)
            for iv in arrow_try
        }
        if pack15 is None or any(packs[iv] is None for iv in arrow_try):
            _drop("no_klines_entry")
            continue
        assert pack15 is not None
        sig: NwArrowSignal | None = None
        used_iv: str | None = None
        for idx, arrow_iv in enumerate(arrow_try):
            pack_a = packs[arrow_iv]
            assert pack_a is not None
            candidate_sig, reason = _nb1_entry_on_arrow_tf(
                cand,
                arrow_iv=arrow_iv,
                now_ms=now_ms,
                stoch_iv=stoch_iv,
                pack15=pack15,
                pack_arrow=pack_a,
                pret_meta=pret_meta,
            )
            if candidate_sig is not None:
                sig = candidate_sig
                used_iv = arrow_iv
                break
            if reason:
                _drop(reason)
            if (
                reason == f"no_{arrow_iv}m_arrow"
                and idx == 0
                and len(arrow_try) > 1
            ):
                continue
            break
        if sig is None or used_iv is None:
            continue
        bar_ms = config.em6_bybit_arrow_bar_ms_for(used_iv)
        bar_close_ms = int(sig.bar_ts) + bar_ms
        if now_ms > bar_close_ms + max_age:
            _drop("signal_too_old")
            continue
        key = f"entry_{used_iv}m_signal"
        counts[key] = int(counts.get(key, 0)) + 1
        ef = dict(sig.entry_filters)
        ef["watch_entry_filters"] = dict(cand.entry_filters or {})
        ef["pretender_rules_at_entry"] = dict(pret_meta)
        ef["entry_rules_version"] = config.em6_bybit_entry_rules_version()
        ef["entry_arrow_try_order"] = list(arrow_try)
        ef["entry_arrow_chosen"] = used_iv
        entries.append(
            NwArrowSignal(
                symbol=sig.symbol,
                side=sig.side,
                arrow=sig.arrow,
                bar_ts=sig.bar_ts,
                close=sig.close,
                nw_out=sig.nw_out,
                bandwidth=sig.bandwidth,
                pending=False,
                entry_filters=ef,
            )
        )
    elapsed = _time.time() - t0
    log.info(
        "em6 entry scan done: %s signals (%s watch) in %.1fs",
        len(entries),
        len(watch),
        elapsed,
    )
    counts["entry_open_signal"] = len(entries)
    return entries, entry_funnel


def scan_stoch_nw_universe(
    http: Any,
    *,
    now_ms: int,
    symbol_limit: int | None = None,
) -> StochNwUniverseScan:
    """Полный проход (watch + entry); для совместимости и тестов."""
    watch, _triple, _quad = scan_stoch_watch_universe(
        http, now_ms=now_ms, symbol_limit=symbol_limit
    )
    entries, _ef = scan_stoch_entries_for_watch(http, now_ms=now_ms, watch=watch)
    return StochNwUniverseScan(watch=watch, entries=entries)