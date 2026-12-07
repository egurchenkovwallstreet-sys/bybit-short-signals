"""NB3: претендент M3+M5+M15; очередь — выход M3; вход — выход M5 + NW M3."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Literal

import config
from signal_engine.live.em6_bybit.nw_watch import NwCandidateWatch
from signal_engine.live.em6_bybit.nw_entry_filters import stochastic_d_smoothed
from signal_engine.live.em6_bybit.rest_nw_universe import (
    StochWatchCandidate,
    fetch_klines_ohlc,
    scan_stoch_entries_for_watch,
)
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

Nb3Zone = Literal["long", "short"]
Nb3Phase = Literal["none", "await_m5", "await_arrow"]
Nb3Side = Literal["long", "short"]


@dataclass
class Nb3StochBars:
    d_m3: float
    d_m5: float
    d_m15: float
    prev_d_m3: float
    prev_d_m5: float
    bar_ts_m3: int
    bar_ts_m5: int


@dataclass
class Nb3QueueState:
    phase: Nb3Phase = "none"
    side: Nb3Side | None = None
    zone: Nb3Zone | None = None
    m3_exit_bar_ts: int = 0
    m5_exit_bar_ts: int = 0
    updated_ms: int = 0


def _in_long_zone(d: float, *, long_max: float) -> bool:
    return d <= long_max + 1e-9


def _in_short_zone(d: float, *, short_min: float) -> bool:
    return d + 1e-9 >= short_min


def pretender_zone(
    d_m3: float,
    d_m5: float,
    d_m15: float,
    *,
    long_max: float,
    short_min: float,
) -> Nb3Zone | None:
    if (
        _in_long_zone(d_m3, long_max=long_max)
        and _in_long_zone(d_m5, long_max=long_max)
        and _in_long_zone(d_m15, long_max=long_max)
    ):
        return "long"
    if (
        _in_short_zone(d_m3, short_min=short_min)
        and _in_short_zone(d_m5, short_min=short_min)
        and _in_short_zone(d_m15, short_min=short_min)
    ):
        return "short"
    return None


def _m3_exit_up(prev_d: float, d: float, *, long_max: float) -> bool:
    return _in_long_zone(prev_d, long_max=long_max) and d > long_max + 1e-9


def _m3_exit_down(prev_d: float, d: float, *, short_min: float) -> bool:
    return _in_short_zone(prev_d, short_min=short_min) and d + 1e-9 < short_min


def _m5_exit_up(prev_d: float, d: float, *, long_max: float) -> bool:
    return _in_long_zone(prev_d, long_max=long_max) and d > long_max + 1e-9


def _m5_exit_down(prev_d: float, d: float, *, short_min: float) -> bool:
    return _in_short_zone(prev_d, short_min=short_min) and d + 1e-9 < short_min


def _m15_still_in_zone(d_m15: float, zone: Nb3Zone, *, long_max: float, short_min: float) -> bool:
    if zone == "long":
        return _in_long_zone(d_m15, long_max=long_max)
    return _in_short_zone(d_m15, short_min=short_min)


def _trade_side_for_zone_exit(zone: Nb3Zone) -> Nb3Side:
    return "long" if zone == "long" else "short"


def update_nb3_queue_state(
    prev: Nb3QueueState | None,
    bars: Nb3StochBars,
    *,
    long_max: float,
    short_min: float,
    now_ms: int,
) -> Nb3QueueState:
    """Один шаг FSM по закрытым барам M3/M5/M15."""
    st = prev or Nb3QueueState()
    st.updated_ms = now_ms
    zone_all = pretender_zone(
        bars.d_m3, bars.d_m5, bars.d_m15, long_max=long_max, short_min=short_min
    )

    if st.phase == "none":
        long_m5m15 = _in_long_zone(
            bars.d_m5, long_max=long_max
        ) and _in_long_zone(bars.d_m15, long_max=long_max)
        short_m5m15 = _in_short_zone(
            bars.d_m5, short_min=short_min
        ) and _in_short_zone(bars.d_m15, short_min=short_min)
        if zone_all == "long" and _m3_exit_up(
            bars.prev_d_m3, bars.d_m3, long_max=long_max
        ):
            st.phase = "await_m5"
            st.zone = "long"
            st.side = "long"
            st.m3_exit_bar_ts = bars.bar_ts_m3
            st.m5_exit_bar_ts = 0
        elif zone_all == "short" and _m3_exit_down(
            bars.prev_d_m3, bars.d_m3, short_min=short_min
        ):
            st.phase = "await_m5"
            st.zone = "short"
            st.side = "short"
            st.m3_exit_bar_ts = bars.bar_ts_m3
            st.m5_exit_bar_ts = 0
        elif long_m5m15 and _m3_exit_up(
            bars.prev_d_m3, bars.d_m3, long_max=long_max
        ):
            st.phase = "await_m5"
            st.zone = "long"
            st.side = "long"
            st.m3_exit_bar_ts = bars.bar_ts_m3
            st.m5_exit_bar_ts = 0
        elif short_m5m15 and _m3_exit_down(
            bars.prev_d_m3, bars.d_m3, short_min=short_min
        ):
            st.phase = "await_m5"
            st.zone = "short"
            st.side = "short"
            st.m3_exit_bar_ts = bars.bar_ts_m3
            st.m5_exit_bar_ts = 0
        return st

    zone = st.zone
    side = st.side
    if zone is None or side is None:
        return Nb3QueueState(updated_ms=now_ms)

    if not _m15_still_in_zone(bars.d_m15, zone, long_max=long_max, short_min=short_min):
        return Nb3QueueState(updated_ms=now_ms)

    # M3 снова в зоне → если все три в зоне, сброс в претендента
    in_m3_zone = (
        _in_long_zone(bars.d_m3, long_max=long_max)
        if zone == "long"
        else _in_short_zone(bars.d_m3, short_min=short_min)
    )
    if in_m3_zone and zone_all == zone:
        return Nb3QueueState(updated_ms=now_ms)

    if st.phase == "await_m5":
        m5_ok = False
        if zone == "long" and _m5_exit_up(
            bars.prev_d_m5, bars.d_m5, long_max=long_max
        ):
            m5_ok = bars.bar_ts_m5 > st.m3_exit_bar_ts
        elif zone == "short" and _m5_exit_down(
            bars.prev_d_m5, bars.d_m5, short_min=short_min
        ):
            m5_ok = bars.bar_ts_m5 > st.m3_exit_bar_ts
        if m5_ok:
            st.phase = "await_arrow"
            st.m5_exit_bar_ts = bars.bar_ts_m5
        return st

    if st.phase == "await_arrow":
        return st

    return st


def fetch_nb3_stoch_bars(
    http: Any, symbol: str, *, now_ms: int
) -> Nb3StochBars | None:
    need = config.em6_bybit_nw_kline_limit()
    min_len = config.em6_bybit_stoch_k_len() + 2

    def _pair(iv: str) -> tuple[float | None, float | None, int] | None:
        pack = fetch_klines_ohlc(http, symbol, interval=iv, limit=need)
        if pack is None:
            return None
        closes, stamps, highs, lows = pack
        bars = [
            Bar(stamps[i], closes[i], highs[i], lows[i], closes[i], 0.0)
            for i in range(len(closes))
        ]
        closed = closed_bars(bars, iv, now_ms)
        if len(closed) < min_len:
            return None
        h_list = [b.high for b in closed]
        l_list = [b.low for b in closed]
        c_list = [b.close for b in closed]
        i = len(c_list) - 1
        d_curr = stochastic_d_smoothed(h_list, l_list, c_list, i)
        if d_curr is None or i < 1:
            return None
        d_prev = stochastic_d_smoothed(h_list, l_list, c_list, i - 1)
        if d_prev is None:
            return None
        return float(d_curr), float(d_prev), int(closed[i].timestamp)

    m3 = _pair("3")
    m5 = _pair("5")
    m15 = _pair("15")
    if m3 is None or m5 is None or m15 is None:
        return None
    d3, pd3, ts3 = m3
    d5, pd5, ts5 = m5
    d15, _pd15, _ts15 = m15
    return Nb3StochBars(
        d_m3=d3,
        d_m5=d5,
        d_m15=d15,
        prev_d_m3=pd3,
        prev_d_m5=pd5,
        bar_ts_m3=ts3,
        bar_ts_m5=ts5,
    )


def nb3_entry_candidates(
    queue: dict[str, Nb3QueueState],
    watch: dict[str, NwCandidateWatch],
) -> list[StochWatchCandidate]:
    out: list[StochWatchCandidate] = []
    for sym, st in queue.items():
        if st.phase != "await_arrow" or not st.side:
            continue
        w = watch.get(sym)
        ef_base: dict[str, Any] = dict(w.entry_filters) if w else {}
        ef_base.update(
            {
                "nb3_entry_phase": st.phase,
                "nb3_entry_zone": st.zone,
                "nb3_m3_exit_bar_ts": st.m3_exit_bar_ts,
                "nb3_m5_exit_bar_ts": st.m5_exit_bar_ts,
                "strategy_line": "nb3",
                "stoch_ok": True,
                "watch_mode": "nb3_stoch_m3_m5_m15",
            }
        )
        close = float(w.close) if w else 0.0
        out.append(
            StochWatchCandidate(
                symbol=sym,
                side=st.side,
                close=close,
                entry_filters=ef_base,
            )
        )
    return out


def nb3_entry_snapshot(
    w: NwCandidateWatch | None,
    queue: Nb3QueueState,
    arrow_sig: Any,
) -> dict[str, Any]:
    ej = arrow_sig.to_entry_json() if hasattr(arrow_sig, "to_entry_json") else {}
    view = w.to_view() if w is not None and hasattr(w, "to_view") else {}
    return {
        "strategy": "NB3",
        "entry_arrow_interval": config.em6_nb3_entry_arrow_interval(),
        "candidate": view,
        "arrow_signal": ej,
        "nb3_queue": {
            "phase": queue.phase,
            "zone": queue.zone,
            "m3_exit_bar_ts": queue.m3_exit_bar_ts,
            "m5_exit_bar_ts": queue.m5_exit_bar_ts,
        },
        "entry_filters": dict(w.entry_filters or {}) if w else {},
    }


def scan_nb3_arrow_entries(
    http: Any,
    *,
    now_ms: int,
    candidates: list[StochWatchCandidate],
) -> list[Any]:
    if not candidates:
        return []
    entries, _funnel = scan_stoch_entries_for_watch(
        http,
        now_ms=now_ms,
        watch=candidates,
        arrow_interval=config.em6_nb3_entry_arrow_interval(),
        use_watch_stoch_prefill=True,
    )
    return entries