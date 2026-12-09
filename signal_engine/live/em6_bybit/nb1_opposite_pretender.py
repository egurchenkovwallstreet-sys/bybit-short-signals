"""Претенденты на противоположную сторону при открытой NB1-позиции + flip по пробою M30."""

from __future__ import annotations

import logging
from typing import Any

import config
from signal_engine.live.em6_bybit.m30_nw_break_entry import (
    M30_INTERVAL,
    nw_m30_break_entry_signal,
)
from signal_engine.live.em6_bybit.nadaraya_watson import NwArrowSignal, Side
from signal_engine.live.em6_bybit.nw_watch import NwCandidateWatch
from signal_engine.live.em6_bybit.price_move_pretender import (
    verify_nb1_price_move_pretender_http,
)
from signal_engine.live.em6_bybit.rest_nw_universe import (
    StochWatchCandidate,
    fetch_klines_ohlc,
)

log = logging.getLogger(__name__)


def opposite_pretender_side(open_side: str) -> Side:
    return "short" if str(open_side).strip().lower() == "long" else "long"


def is_m30_break_entry(entry_json: dict[str, Any] | None) -> bool:
    ej = dict(entry_json or {})
    nest = ej.get("nw_entry_filters")
    if isinstance(nest, dict):
        ej = {**nest, **{k: v for k, v in ej.items() if k != "nw_entry_filters"}}
    logic = str(ej.get("entry_logic") or "")
    if "m30_nw_break" in logic:
        return True
    return bool(ej.get("m30_nw_break"))


def flip_action_window_ok(bar_ts: int, now_ms: int, arrow_iv: str) -> bool:
    bar_ms = config.em6_bybit_arrow_bar_ms_for(arrow_iv)
    bar_close_ms = int(bar_ts) + bar_ms
    settle = config.em6_bybit_entry_m5_settle_ms()
    deadline = config.em6_bybit_flip_action_deadline_ms()
    start = bar_close_ms + settle
    end = start + deadline
    return start <= now_ms <= end


def refresh_nb1_opposite_watch(
    http: Any,
    *,
    now_ms: int,
    open_trades: dict[str, Any],
) -> dict[str, NwCandidateWatch]:
    """Монеты с открытой NB1, подходящие как претендент на противоположную сторону."""
    out: dict[str, NwCandidateWatch] = {}
    for sym, live in open_trades.items():
        if getattr(live, "trade_line", "nb1") != "nb1":
            continue
        open_side = str(getattr(live, "side", "") or "")
        opp = opposite_pretender_side(open_side)
        ok, meta = verify_nb1_price_move_pretender_http(
            http, sym, opp, now_ms, match_watch_side=True
        )
        if not ok:
            continue
        meta["open_position_side"] = open_side
        meta["opposite_pretender"] = True
        meta["watch_mode"] = "nb1_opposite_pretender"
        close_v = float(meta.get("m30_close") or getattr(live, "entry_price", 0) or 0)
        cand = StochWatchCandidate(
            symbol=sym,
            side=opp,
            close=close_v,
            entry_filters=meta,
        )
        out[sym] = NwCandidateWatch.from_stoch(
            cand, now_ms, phase="nb1_opposite_pretender"
        )
    return out


def scan_nb1_flip_break_arrows(
    http: Any,
    *,
    now_ms: int,
    open_trades: dict[str, Any],
    arrow_interval: str,
    opposite_watch: dict[str, NwCandidateWatch] | None = None,
) -> list[NwArrowSignal]:
    """Обратный пробой M30 у открытой позиции (в окне settle+10s) → сигнал flip."""
    scan_iv = str(arrow_interval or config.em6_bybit_entry_arrow_interval()).strip()
    if scan_iv != M30_INTERVAL:
        return []
    need = config.em6_bybit_nw_kline_limit()
    opp_map = opposite_watch or {}
    out: list[NwArrowSignal] = []
    for sym, live in open_trades.items():
        if getattr(live, "trade_line", "nb1") != "nb1":
            continue
        if not config.em6_bybit_trading_enabled():
            continue
        ej = dict(getattr(live, "entry_json", None) or {})
        if not is_m30_break_entry(ej):
            continue
        open_side = str(getattr(live, "side", "") or "")
        opp_side = opposite_pretender_side(open_side)
        if sym not in opp_map:
            ok, pret = verify_nb1_price_move_pretender_http(
                http, sym, opp_side, now_ms, match_watch_side=True
            )
            if not ok:
                continue
        pack30 = fetch_klines_ohlc(http, sym, interval=M30_INTERVAL, limit=need)
        if pack30 is None:
            continue
        pret_ok, pret_meta = verify_nb1_price_move_pretender_http(
            http, sym, opp_side, now_ms, match_watch_side=False
        )
        if not pret_ok:
            continue
        prefill = dict(pret_meta)
        prefill["open_position_side"] = open_side
        prefill["watch_box_side"] = opp_side
        sig = nw_m30_break_entry_signal(
            sym, now_ms, pack30=pack30, prefill=prefill
        )
        if sig is None:
            continue
        if sig.side == open_side:
            continue
        if sig.side != opp_side:
            continue
        if not flip_action_window_ok(sig.bar_ts, now_ms, scan_iv):
            continue
        ef = dict(sig.entry_filters)
        ef["entry_logic"] = "nb1_m30_opposite_break_flip"
        ef["flip_from_side"] = open_side
        ef["entry_via"] = "opposite_break_flip"
        ef["open_position_side"] = open_side
        out.append(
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
        log.info(
            "em6 nb1 flip signal %s: %s → %s bar=%s",
            sym,
            open_side,
            sig.side,
            sig.bar_ts,
        )
    return out