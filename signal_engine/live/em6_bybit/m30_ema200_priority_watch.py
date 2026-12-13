"""Панели EMA200: 4h EMA50/100 vs EMA200, переход в зону за 2d, до этого 2d в противоположной."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc
from signal_engine.state import Bar
from signal_engine.swing_highs import closed_bars

log = logging.getLogger(__name__)

H4_INTERVAL = "240"
_BARS_PER_DAY_4H = 6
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
    if e50[k] is None or e100[k] is None or e200[k] is None:
        return False
    f50, f100, f200 = float(e50[k]), float(e100[k]), float(e200[k])
    if side == "long":
        return f50 > f200 + 1e-12 and f100 > f200 + 1e-12
    return f50 < f200 - 1e-12 and f100 < f200 - 1e-12


def _opposite_side(side: PanelSide) -> PanelSide:
    return "short" if side == "long" else "long"


def _regime_bars_before_transition(
    e50: list[float | None],
    e100: list[float | None],
    e200: list[float | None],
    trans_idx: int,
    *,
    side: PanelSide,
    regime_days: float,
) -> tuple[bool, int]:
    """До перехода: подряд regime_days в противоположной зоне (EMA50/100 vs EMA200)."""
    need = max(4, int(regime_days * _BARS_PER_DAY_4H * 0.85))
    start = int(trans_idx) - need
    if trans_idx < need or start < 0:
        return False, 0
    opp = _opposite_side(side)
    for k in range(start, int(trans_idx)):
        if not _side_zone(e50, e100, e200, k, side=opp):
            return False, k
    return True, need


def _last_zone_entry_in_window(
    e50: list[float | None],
    e100: list[float | None],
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
        if _side_zone(e50, e100, e200, k, side=side) and not _side_zone(
            e50, e100, e200, k - 1, side=side
        ):
            trans_idx = k
    if trans_idx < 0:
        meta["h1_panel_reason"] = "no_zone_entry_in_window"
        return False, -1, meta
    trans_ts = int(stamps[trans_idx])
    meta.update(
        {
            "h1_panel_cross_bar_index": trans_idx,
            "h1_panel_cross_bar_ts": trans_ts,
            "h1_panel_ms_since_cross": int(now_ms) - trans_ts,
            "h4_ema_zone_entry_ts": trans_ts,
        }
    )
    return True, trans_idx, meta


def evaluate_h1_ema200_panel(
    closes: list[float],
    stamps: list[int],
    bar_index: int,
    *,
    now_ms: int,
    side: PanelSide,
) -> dict[str, Any]:
    regime_days = config.em6_bybit_h1_ema200_panel_regime_days()
    breakout_ms = config.em6_bybit_h1_ema200_panel_breakout_ms()
    i = bar_index
    meta: dict[str, Any] = {
        "watch_mode": "h1_ema200_panel",
        "h1_panel_side": side,
        "h1_panel_regime_days": regime_days,
        "h1_panel_breakout_days": config.em6_bybit_h1_ema200_panel_breakout_days(),
        "h4_ema_panel_interval": H4_INTERVAL,
        "h1_ema200_panel_hit": False,
    }
    need = EMA_LEN + int(
        (regime_days + config.em6_bybit_h1_ema200_panel_breakout_days())
        * _BARS_PER_DAY_4H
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
            "h4_close": round(c, 8),
            "h4_ema200": round(e200v, 8),
            "h4_ema50": round(float(e50[i]), 8),
            "h4_ema100": round(float(e100[i]), 8),
            "h1_close": round(c, 8),
            "h1_ema200": round(e200v, 8),
            "h1_ema50": round(float(e50[i]), 8),
            "h1_ema100": round(float(e100[i]), 8),
            "h1_dist_ema200_pct": round((c - e200v) / abs(e200v) * 100.0, 4),
        }
    )

    if not _side_zone(e50, e100, e200, i, side=side):
        meta["h1_panel_reason"] = "not_in_side_zone_now"
        return meta

    ok_t, trans_idx, t_meta = _last_zone_entry_in_window(
        e50, e100, e200, stamps, i, now_ms=now_ms, window_ms=breakout_ms, side=side
    )
    meta.update(t_meta)
    if not ok_t or trans_idx < 0:
        return meta

    ok_days, n_regime = _regime_bars_before_transition(
        e50, e100, e200, trans_idx, side=side, regime_days=regime_days
    )
    meta["h1_panel_regime_bars"] = n_regime
    if not ok_days:
        meta["h1_panel_reason"] = "regime_days_fail"
        return meta

    meta["h1_panel_reason"] = "ok"
    meta["h1_ema200_panel_hit"] = True
    meta["h1_ema200_slope_hit"] = True
    meta["expected_side"] = side
    return meta


def is_h1_ema200_slope5_panel_row(row: dict[str, Any]) -> bool:
    """Формат панели EMA200 (4h зона, legacy ключи entry_json)."""
    if not row:
        return False
    ej = row.get("entry_json") if isinstance(row.get("entry_json"), dict) else {}
    phase = str(row.get("phase") or "")
    if phase not in ("h1_ema200_panel", "h1_ema200_slope5"):
        return False
    if ej.get("watch_mode") not in ("h1_ema200_panel", "h1_ema200_slope5"):
        return False
    return bool(ej.get("h1_ema200_panel_hit") or ej.get("h1_ema200_slope_hit"))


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
    ej["strategy_line"] = "nb1"
    ej.setdefault("expected_side", side)
    return {
        "symbol": symbol,
        "side": side,
        "phase": "h1_ema200_panel",
        "signal_bar_ts": int(meta.get("h1_panel_cross_bar_ts") or 0),
        "cross": "lower" if side == "long" else "upper",
        "close": close,
        "nw_out": 0.0,
        "stretch_column": "H4E200",
        "since_ms": now_ms,
        "pending": False,
        "entry_json": ej,
        "stoch_ok": True,
    }


def _closed_h4_closes(
    http: Any,
    symbol: str,
    now_ms: int,
) -> tuple[list[float], list[int]] | None:
    regime = config.em6_bybit_h1_ema200_panel_regime_days()
    breakout = config.em6_bybit_h1_ema200_panel_breakout_days()
    need = max(
        config.em6_bybit_nw_kline_limit(),
        EMA_LEN + int((regime + breakout) * _BARS_PER_DAY_4H) + 24,
    )
    pack = fetch_klines_ohlc(http, symbol, interval=H4_INTERVAL, limit=need)
    if pack is None:
        return None
    closes, stamps, highs, lows = pack
    bars = [
        Bar(stamps[j], closes[j], highs[j], lows[j], closes[j], 0.0)
        for j in range(len(closes))
    ]
    closed = closed_bars(bars, H4_INTERVAL, now_ms)
    if len(closed) < EMA_LEN + 8:
        return None
    return [b.close for b in closed], [b.timestamp for b in closed]


def scan_m30_ema200_priority_symbol_sides(
    http: Any,
    symbol: str,
    now_ms: int,
    *,
    c_list_ts: tuple[list[float], list[int]] | None = None,
) -> list[dict[str, Any]]:
    if not config.em6_bybit_m30_ema200_priority_enabled():
        return []
    pack = c_list_ts if c_list_ts is not None else _closed_h4_closes(http, symbol, now_ms)
    if pack is None:
        return []
    c_list, ts_list = pack
    i_last = len(c_list) - 1
    out: list[dict[str, Any]] = []
    for side in ("long", "short"):
        meta = evaluate_h1_ema200_panel(
            c_list, ts_list, i_last, now_ms=now_ms, side=side  # type: ignore[arg-type]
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
    t0 = time.time()
    short_hits: list[dict[str, Any]] = []
    long_hits: list[dict[str, Any]] = []
    for sym in symbols:
        try:
            pack = _closed_h4_closes(http, sym, ts)
            if pack is None:
                continue
            for row in scan_m30_ema200_priority_symbol_sides(
                http, sym, ts, c_list_ts=pack
            ):
                if row.get("side") == "short":
                    short_hits.append(row)
                else:
                    long_hits.append(row)
        except Exception:
            log.debug("h4 ema200 panel skip %s", sym, exc_info=True)

    def _sort_key(r: dict[str, Any]) -> float:
        ej = r.get("entry_json") or {}
        ms = ej.get("h1_panel_ms_since_cross")
        if ms is not None:
            return -float(ms)
        return 0.0

    short_hits.sort(key=_sort_key)
    long_hits.sort(key=_sort_key)
    log.info(
        "em6 h4 ema200 panel: short=%s long=%s / %s symbols in %.1fs",
        len(short_hits),
        len(long_hits),
        len(symbols),
        time.time() - t0,
    )
    return short_hits, long_hits