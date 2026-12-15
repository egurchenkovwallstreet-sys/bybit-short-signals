"""Панели EMA200 HTF (НВ2: 4h по умолчанию): пробой EMA200 за окно; EMA50/100 к 200."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.h1_ema200_arrow_gate import H1_INTERVAL
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

_BARS_PER_DAY_H1 = 24
H4_INTERVAL = "240"
_BARS_PER_DAY_H4 = 6


def _bars_per_day(interval: str) -> int:
    if interval == H4_INTERVAL:
        return _BARS_PER_DAY_H4
    if interval == H1_INTERVAL:
        return _BARS_PER_DAY_H1
    return _BARS_PER_DAY_H1


def _panel_watch_mode(interval: str) -> str:
    return "h4_ema200_panel" if interval == H4_INTERVAL else "h1_ema200_panel"


def nv2_ema200_panel_interval() -> str:
    return config.em6_nb2_ema200_panel_interval()
_EMA_APPROACH_LOOKBACK = 4
EMA_LEN = 200
EMA_MID = 50
EMA_FAST = 100

PanelSide = Literal["long", "short"]


def _side_zone(
    e50: list[float | None],
    e100: list[float | None],
    e200: list[float | None],
    k: int,
    *,
    side: PanelSide,
) -> bool:
    """EMA50 и EMA100 обе по сторону EMA200 (пересекли / закрепились)."""
    if e50[k] is None or e100[k] is None or e200[k] is None:
        return False
    f50, f100, f200 = float(e50[k]), float(e100[k]), float(e200[k])
    if side == "long":
        return f50 > f200 + 1e-12 and f100 > f200 + 1e-12
    return f50 < f200 - 1e-12 and f100 < f200 - 1e-12


def _price_on_breakout_side(
    close: float, e200v: float, *, side: PanelSide
) -> bool:
    if side == "long":
        return close > e200v + 1e-12
    return close < e200v - 1e-12


def _price_crossed_ema200_at(
    closes: list[float],
    e200: list[float | None],
    k: int,
    *,
    side: PanelSide,
) -> bool:
    if k < 1 or e200[k] is None or e200[k - 1] is None:
        return False
    c0, c1 = float(closes[k - 1]), float(closes[k])
    e0, e1 = float(e200[k - 1]), float(e200[k])
    if side == "long":
        return c0 <= e0 + 1e-12 and c1 > e1 + 1e-12
    return c0 >= e0 - 1e-12 and c1 < e1 - 1e-12


def _last_price_cross_in_window(
    closes: list[float],
    e200: list[float | None],
    stamps: list[int],
    i: int,
    *,
    now_ms: int,
    window_ms: int,
    side: PanelSide,
) -> tuple[bool, int, dict[str, Any]]:
    cutoff = int(now_ms) - int(window_ms)
    meta: dict[str, Any] = {"h1_panel_breakout_cutoff_ms": cutoff}
    trans_idx = -1
    for k in range(1, int(i) + 1):
        if int(stamps[k]) < cutoff:
            continue
        if _price_crossed_ema200_at(closes, e200, k, side=side):
            trans_idx = k
    if trans_idx < 0:
        meta["h1_panel_reason"] = "no_price_cross_in_window"
        return False, -1, meta
    trans_ts = int(stamps[trans_idx])
    meta.update(
        {
            "h1_panel_cross_bar_index": trans_idx,
            "h1_panel_cross_bar_ts": trans_ts,
            "h1_panel_ms_since_cross": int(now_ms) - trans_ts,
            "h1_price_cross_ema200_ts": trans_ts,
        }
    )
    return True, trans_idx, meta


def _regime_price_opposite_before_cross(
    closes: list[float],
    e200: list[float | None],
    trans_idx: int,
    *,
    side: PanelSide,
    regime_days: float,
    bars_per_day: int,
) -> tuple[bool, int]:
    """≥24h до пробоя цены: close по противоположной стороне EMA200."""
    need = max(4, int(regime_days * bars_per_day * 0.85))
    start = int(trans_idx) - need
    if trans_idx < need or start < 0:
        return False, 0
    for k in range(start, int(trans_idx)):
        if e200[k] is None:
            return False, k
        e = float(e200[k])
        c = float(closes[k])
        if side == "long":
            if c >= e - 1e-12:
                return False, k
        elif c <= e + 1e-12:
            return False, k
    return True, need


def _gap_to_200(
    e_ma: float, e200v: float, *, side: PanelSide
) -> float:
    """Расстояние «до» EMA200 в сторону пробоя (меньше = ближе к пробою)."""
    if side == "long":
        return e200v - e_ma
    return e_ma - e200v


def _emas_moving_toward_200(
    e50: list[float | None],
    e100: list[float | None],
    e200: list[float | None],
    i: int,
    *,
    side: PanelSide,
) -> bool:
    """Цена уже пробила 200; EMA50/100 ещё не обе за 200, но сходятся к ней."""
    lb = _EMA_APPROACH_LOOKBACK
    j = int(i) - lb
    if j < 1 or e50[i] is None or e100[i] is None or e200[i] is None:
        return False
    if e50[j] is None or e100[j] is None or e200[j] is None:
        return False
    if _side_zone(e50, e100, e200, i, side=side):
        return False
    f50i, f100i = float(e50[i]), float(e100[i])
    f50j, f100j = float(e50[j]), float(e100[j])
    e200i, e200j = float(e200[i]), float(e200[j])
    gap_i = max(
        _gap_to_200(f50i, e200i, side=side),
        _gap_to_200(f100i, e200i, side=side),
    )
    gap_j = max(
        _gap_to_200(f50j, e200j, side=side),
        _gap_to_200(f100j, e200j, side=side),
    )
    if gap_i >= gap_j - 1e-10:
        return False
    if side == "long":
        return f50i > f50j + 1e-12 and f100i > f100j + 1e-12
    return f50i < f50j - 1e-12 and f100i < f100j - 1e-12


def evaluate_ema200_panel(
    closes: list[float],
    stamps: list[int],
    bar_index: int,
    *,
    now_ms: int,
    side: PanelSide,
    interval: str,
) -> dict[str, Any]:
    regime_days = config.em6_bybit_h1_ema200_panel_regime_days()
    breakout_ms = config.em6_bybit_h1_ema200_panel_breakout_ms()
    bpd = _bars_per_day(interval)
    wm = _panel_watch_mode(interval)
    i = bar_index
    meta: dict[str, Any] = {
        "watch_mode": wm,
        "h1_panel_side": side,
        "h1_panel_regime_days": regime_days,
        "h1_panel_breakout_days": config.em6_bybit_h1_ema200_panel_breakout_days(),
        "h1_panel_interval": interval,
        "h1_ema200_panel_hit": False,
    }
    need = EMA_LEN + int(
        (regime_days + config.em6_bybit_h1_ema200_panel_breakout_days()) * bpd
    ) + 8
    if len(closes) < need or i < EMA_LEN + 2:
        meta["h1_panel_reason"] = "warmup"
        return meta

    e200 = ema(closes, EMA_LEN)
    e50 = ema(closes, EMA_MID)
    e100 = ema(closes, EMA_FAST)
    if e200[i] is None or e50[i] is None or e100[i] is None:
        meta["h1_panel_reason"] = "ema_warmup"
        return meta

    c = float(closes[i])
    e200v = float(e200[i])
    meta.update(
        {
            "h1_close": round(c, 8),
            "h1_ema200": round(e200v, 8),
            "h1_ema50": round(float(e50[i]), 8),
            "h1_ema100": round(float(e100[i]), 8),
            "h1_dist_ema200_pct": round((c - e200v) / abs(e200v) * 100.0, 4),
        }
    )

    if not _price_on_breakout_side(c, e200v, side=side):
        meta["h1_panel_reason"] = "price_not_on_breakout_side"
        return meta

    ok_t, trans_idx, t_meta = _last_price_cross_in_window(
        closes, e200, stamps, i, now_ms=now_ms, window_ms=breakout_ms, side=side
    )
    meta.update(t_meta)
    if not ok_t or trans_idx < 0:
        return meta

    ok_days, n_regime = _regime_price_opposite_before_cross(
        closes,
        e200,
        trans_idx,
        side=side,
        regime_days=regime_days,
        bars_per_day=bpd,
    )
    meta["h1_panel_regime_bars"] = n_regime
    if not ok_days:
        meta["h1_panel_reason"] = "regime_days_fail"
        return meta

    if _side_zone(e50, e100, e200, i, side=side):
        meta["h1_panel_ema_path"] = "emas_crossed_200"
    elif _emas_moving_toward_200(e50, e100, e200, i, side=side):
        meta["h1_panel_ema_path"] = "price_only_emas_approach"
    else:
        meta["h1_panel_reason"] = "ema_path_fail"
        return meta

    meta["h1_panel_reason"] = "ok"
    meta["h1_ema200_panel_hit"] = True
    meta["h1_ema200_slope_hit"] = True
    if interval == H4_INTERVAL:
        meta["h4_ema200_panel_hit"] = True
    meta["expected_side"] = side
    return meta


def evaluate_h1_ema200_panel(
    closes: list[float],
    stamps: list[int],
    bar_index: int,
    *,
    now_ms: int,
    side: PanelSide,
) -> dict[str, Any]:
    return evaluate_ema200_panel(
        closes, stamps, bar_index, now_ms=now_ms, side=side, interval=H1_INTERVAL
    )


def _ema200_change_pct_over_ms(
    e200: list[float | None],
    stamps: list[int],
    i: int,
    *,
    lookback_ms: int,
) -> tuple[float | None, int | None]:
    if i < 1 or e200[i] is None:
        return None, None
    cutoff = int(stamps[i]) - int(lookback_ms)
    j = int(i)
    while j > 0 and int(stamps[j]) > cutoff:
        j -= 1
    if e200[j] is None:
        return None, None
    e_i = float(e200[i])
    e_j = float(e200[j])
    if abs(e_j) < 1e-12:
        return None, None
    return (e_i - e_j) / abs(e_j) * 100.0, j


def evaluate_nv2_ema200_pretender(
    closes: list[float],
    stamps: list[int],
    bar_index: int,
    *,
    now_ms: int,
    side: PanelSide,
    interval: str,
) -> dict[str, Any]:
    """НВ2 претендент: кросс EMA200 за EM6_NB2_PRETENDER_CROSS_HOURS + наклон ≥1%/24h (4h)."""
    wm = _panel_watch_mode(interval)
    cross_ms = config.em6_nb2_pretender_cross_ms()
    slope_ms = config.em6_nb2_pretender_ema200_slope_ms()
    slope_min = config.em6_nb2_pretender_ema200_slope_pct()
    i = bar_index
    meta: dict[str, Any] = {
        "watch_mode": wm,
        "h1_panel_side": side,
        "h1_panel_interval": interval,
        "nv2_pretender_rules": "cross_2d_ema200_slope_1d",
        "nv2_pretender_cross_hours": config.em6_nb2_pretender_cross_hours(),
        "nv2_pretender_slope_pct_min": slope_min,
        "nv2_pretender_slope_hours": config.em6_nb2_pretender_ema200_slope_hours(),
        "h1_ema200_panel_hit": False,
    }
    if len(closes) < EMA_LEN + 8 or i < EMA_LEN + 2:
        meta["h1_panel_reason"] = "warmup"
        return meta

    e200 = ema(closes, EMA_LEN)
    if e200[i] is None:
        meta["h1_panel_reason"] = "ema_warmup"
        return meta

    c = float(closes[i])
    e200v = float(e200[i])
    meta.update(
        {
            "h1_close": round(c, 8),
            "h1_ema200": round(e200v, 8),
            "h1_dist_ema200_pct": round((c - e200v) / abs(e200v) * 100.0, 4),
        }
    )

    if not _price_on_breakout_side(c, e200v, side=side):
        meta["h1_panel_reason"] = "price_not_on_breakout_side"
        return meta

    ok_t, trans_idx, t_meta = _last_price_cross_in_window(
        closes,
        e200,
        stamps,
        i,
        now_ms=now_ms,
        window_ms=cross_ms,
        side=side,
    )
    meta.update(t_meta)
    if not ok_t or trans_idx < 0:
        meta["h1_panel_reason"] = meta.get("h1_panel_reason") or "no_price_cross_in_window"
        return meta

    chg_pct, slope_j = _ema200_change_pct_over_ms(
        e200, stamps, i, lookback_ms=slope_ms
    )
    meta["nv2_ema200_slope_pct_24h"] = round(chg_pct, 4) if chg_pct is not None else None
    meta["nv2_ema200_slope_from_bar_ts"] = (
        int(stamps[slope_j]) if slope_j is not None else None
    )
    if chg_pct is None:
        meta["h1_panel_reason"] = "ema200_slope_warmup"
        return meta
    if side == "long":
        if chg_pct + 1e-9 < slope_min:
            meta["h1_panel_reason"] = "ema200_slope_fail"
            return meta
    elif chg_pct - 1e-9 > -slope_min:
        meta["h1_panel_reason"] = "ema200_slope_fail"
        return meta

    meta["h1_panel_reason"] = "ok"
    meta["h1_ema200_panel_hit"] = True
    meta["h1_ema200_slope_hit"] = True
    meta["h1_panel_ema_path"] = "nv2_cross_slope"
    if interval == H4_INTERVAL:
        meta["h4_ema200_panel_hit"] = True
    meta["expected_side"] = side
    return meta


def is_h1_ema200_slope5_panel_row(row: dict[str, Any]) -> bool:
    """Формат панели EMA200 HTF (1h/4h, legacy ключи entry_json)."""
    if not row:
        return False
    ej = row.get("entry_json") if isinstance(row.get("entry_json"), dict) else {}
    phase = str(row.get("phase") or "")
    phases = ("h1_ema200_panel", "h1_ema200_slope5", "h4_ema200_panel")
    modes = ("h1_ema200_panel", "h1_ema200_slope5", "h4_ema200_panel")
    if phase not in phases:
        return False
    if ej.get("watch_mode") not in modes:
        return False
    return bool(
        ej.get("h1_ema200_panel_hit")
        or ej.get("h1_ema200_slope_hit")
        or ej.get("h4_ema200_panel_hit")
    )


def filter_h1_ema200_panel_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if is_h1_ema200_slope5_panel_row(r)]


def priority_candidate_view(
    symbol: str,
    *,
    side: Side,
    close: float,
    meta: dict[str, Any],
    now_ms: int,
) -> dict[str, Any]:
    ej = dict(meta)
    interval = str(meta.get("h1_panel_interval") or H1_INTERVAL)
    phase = _panel_watch_mode(interval)
    ej["strategy_line"] = "nb2"
    ej.setdefault("expected_side", side)
    stretch = "H4E200" if interval == H4_INTERVAL else "H1E200"
    return {
        "symbol": symbol,
        "side": side,
        "phase": phase,
        "signal_bar_ts": int(meta.get("h1_panel_cross_bar_ts") or 0),
        "cross": "lower" if side == "long" else "upper",
        "close": close,
        "nw_out": 0.0,
        "stretch_column": stretch,
        "since_ms": now_ms,
        "pending": False,
        "entry_json": ej,
        "stoch_ok": True,
    }


def _closed_htf_closes(
    http: Any,
    symbol: str,
    now_ms: int,
    *,
    interval: str,
) -> tuple[list[float], list[int]] | None:
    regime = config.em6_bybit_h1_ema200_panel_regime_days()
    breakout = config.em6_bybit_h1_ema200_panel_breakout_days()
    bpd = _bars_per_day(interval)
    need = max(
        config.em6_bybit_nw_kline_limit(),
        EMA_LEN + int((regime + breakout) * bpd) + 24,
    )
    pack = fetch_klines_ohlc(http, symbol, interval=interval, limit=need)
    if pack is None:
        return None
    closes, stamps, highs, lows = pack
    bars = [
        Bar(stamps[j], closes[j], highs[j], lows[j], closes[j], 0.0)
        for j in range(len(closes))
    ]
    closed = closed_bars(bars, interval, now_ms)
    if len(closed) < EMA_LEN + 8:
        return None
    return [b.close for b in closed], [b.timestamp for b in closed]


def _closed_h1_closes(
    http: Any,
    symbol: str,
    now_ms: int,
) -> tuple[list[float], list[int]] | None:
    return _closed_htf_closes(http, symbol, now_ms, interval=H1_INTERVAL)


def scan_m30_ema200_priority_symbol_sides(
    http: Any,
    symbol: str,
    now_ms: int,
    *,
    c_list_ts: tuple[list[float], list[int]] | None = None,
    interval: str | None = None,
) -> list[dict[str, Any]]:
    if not config.em6_bybit_m30_ema200_priority_enabled():
        return []
    htf = interval or nv2_ema200_panel_interval()
    pack = (
        c_list_ts
        if c_list_ts is not None
        else _closed_htf_closes(http, symbol, now_ms, interval=htf)
    )
    if pack is None:
        return []
    c_list, ts_list = pack
    i_last = len(c_list) - 1
    out: list[dict[str, Any]] = []
    for side in ("long", "short"):
        meta = evaluate_nv2_ema200_pretender(
            c_list,
            ts_list,
            i_last,
            now_ms=now_ms,
            side=side,  # type: ignore[arg-type]
            interval=htf,
        )
        if not meta.get("h1_ema200_panel_hit"):
            continue
        out.append(
            priority_candidate_view(
                symbol,
                side=side,  # type: ignore[arg-type]
                close=float(c_list[i_last]),
                meta=meta,
                now_ms=now_ms,
            )
        )
    return out


def scan_m30_ema200_priority_universe(
    http: Any,
    *,
    now_ms: int | None = None,
    symbols: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(short_panel_rows, long_panel_rows)."""
    if not config.em6_bybit_m30_ema200_priority_enabled():
        return [], []
    ts = int(now_ms if now_ms is not None else time.time() * 1000)
    htf = nv2_ema200_panel_interval()
    t0 = time.time()
    short_hits: list[dict[str, Any]] = []
    long_hits: list[dict[str, Any]] = []
    for sym in symbols:
        try:
            pack = _closed_htf_closes(http, sym, ts, interval=htf)
            if pack is None:
                continue
            for row in scan_m30_ema200_priority_symbol_sides(
                http, sym, ts, c_list_ts=pack, interval=htf
            ):
                if row.get("side") == "short":
                    short_hits.append(row)
                else:
                    long_hits.append(row)
        except Exception:
            log.debug("h1 ema200 panel skip %s", sym, exc_info=True)

    def _sort_key(r: dict[str, Any]) -> float:
        ej = r.get("entry_json") or {}
        ms = ej.get("h1_panel_ms_since_cross")
        if ms is not None:
            return -float(ms)
        return 0.0

    short_hits.sort(key=_sort_key)
    long_hits.sort(key=_sort_key)
    log.info(
        "em6 nv2 ema200 panel (%sm): short=%s long=%s / %s symbols in %.1fs",
        htf,
        len(short_hits),
        len(long_hits),
        len(symbols),
        time.time() - t0,
    )
    return short_hits, long_hits