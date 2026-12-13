"""Панели EMA200 H1: 3d режим (close) → пробой за 3d → 3×1h close + наклон EMA200."""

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

H1_INTERVAL = "60"
EMA_LEN = 200
EMA_MID = 50
EMA_FAST = 100
_MS_DAY = 86_400_000

PanelSide = Literal["long", "short"]


def ema200_slope_over_bars_pct(
    ema200: list[float | None],
    i: int,
    *,
    bars: int,
) -> float | None:
    j = i - int(bars)
    if j < 0 or i >= len(ema200):
        return None
    e0 = ema200[j]
    e1 = ema200[i]
    if e0 is None or e1 is None or abs(float(e0)) < 1e-12:
        return None
    return (float(e1) - float(e0)) / abs(float(e0)) * 100.0


def _strict_long_above(
    closes: list[float],
    e50: list[float | None],
    e100: list[float | None],
    e200: list[float | None],
    k: int,
) -> bool:
    if e50[k] is None or e100[k] is None or e200[k] is None:
        return False
    c, f50, f100, f200 = (
        float(closes[k]),
        float(e50[k]),
        float(e100[k]),
        float(e200[k]),
    )
    return c > f200 and f50 > f200 and f100 > f200


def _strict_short_below(
    closes: list[float],
    e50: list[float | None],
    e100: list[float | None],
    e200: list[float | None],
    k: int,
) -> bool:
    if e50[k] is None or e100[k] is None or e200[k] is None:
        return False
    c, f50, f100, f200 = (
        float(closes[k]),
        float(e50[k]),
        float(e100[k]),
        float(e200[k]),
    )
    return c < f200 and f50 < f200 and f100 < f200


def _strict_long_below(
    closes: list[float],
    e50: list[float | None],
    e100: list[float | None],
    e200: list[float | None],
    k: int,
) -> bool:
    if e50[k] is None or e100[k] is None or e200[k] is None:
        return False
    c, f50, f100, f200 = (
        float(closes[k]),
        float(e50[k]),
        float(e100[k]),
        float(e200[k]),
    )
    return c < f200 and f50 < f200 and f100 < f200


def _strict_short_above(
    closes: list[float],
    e50: list[float | None],
    e100: list[float | None],
    e200: list[float | None],
    k: int,
) -> bool:
    if e50[k] is None or e100[k] is None or e200[k] is None:
        return False
    c, f50, f100, f200 = (
        float(closes[k]),
        float(e50[k]),
        float(e100[k]),
        float(e200[k]),
    )
    return c > f200 and f50 > f200 and f100 > f200


def _confirm_close_panel(
    closes: list[float],
    e200: list[float | None],
    i: int,
    *,
    confirm_bars: int,
    side: PanelSide,
) -> bool:
    """3×1h закрепление: только close относительно EMA200."""
    if i < confirm_bars - 1:
        return False
    for k in range(i - confirm_bars + 1, i + 1):
        if side == "long":
            if e200[k] is None or float(closes[k]) <= float(e200[k]) + 1e-12:
                return False
        elif e200[k] is None or float(closes[k]) >= float(e200[k]) - 1e-12:
            return False
    return True


def _close_regime_ok(
    closes: list[float],
    e200: list[float | None],
    k: int,
    *,
    side: PanelSide,
) -> bool:
    if e200[k] is None:
        return False
    c = float(closes[k])
    f200 = float(e200[k])
    if side == "long":
        return c < f200
    return c > f200


def _regime_before_cross(
    closes: list[float],
    e200: list[float | None],
    cross_idx: int,
    *,
    side: PanelSide,
    regime_days: float,
) -> tuple[bool, int]:
    """До пробоя: подряд regime_days только close по нужную сторону EMA200."""
    need = max(8, int(regime_days * 24 * 0.85))
    start = int(cross_idx) - need
    if cross_idx < need or start < 0:
        return False, 0
    for k in range(start, int(cross_idx)):
        if not _close_regime_ok(closes, e200, k, side=side):
            return False, k
    return True, need


def _is_ema200_cross_bar(
    closes: list[float],
    e200: list[float | None],
    k: int,
    *,
    side: PanelSide,
) -> bool:
    if k < 1:
        return False
    e0 = e200[k - 1]
    e1 = e200[k]
    if e0 is None or e1 is None:
        return False
    c0 = float(closes[k - 1])
    c1 = float(closes[k])
    f0 = float(e0)
    f1 = float(e1)
    if side == "long":
        return c0 <= f0 + 1e-12 and c1 > f1 + 1e-12
    return c0 >= f0 - 1e-12 and c1 < f1 - 1e-12


def _last_cross_index(
    closes: list[float],
    e200: list[float | None],
    stamps: list[int],
    *,
    upto_index: int,
    cutoff_ms: int,
    side: PanelSide,
) -> int:
    cross_idx = -1
    for k in range(1, int(upto_index) + 1):
        if int(stamps[k]) < int(cutoff_ms):
            continue
        if _is_ema200_cross_bar(closes, e200, k, side=side):
            cross_idx = k
    return cross_idx


def _cross_and_confirm_in_window(
    closes: list[float],
    e200: list[float | None],
    stamps: list[int],
    i: int,
    *,
    now_ms: int,
    breakout_ms: int,
    confirm_bars: int,
    side: PanelSide,
) -> tuple[bool, int, int, dict[str, Any]]:
    """Пробой и 3×1h закреп — одно событие внутри окна breakout (не «сейчас» отдельно)."""
    cutoff = int(now_ms) - int(breakout_ms)
    meta: dict[str, Any] = {"h1_panel_breakout_cutoff_ms": cutoff}
    confirm = max(1, int(confirm_bars))

    for end_idx in range(int(i), confirm - 2, -1):
        if int(stamps[end_idx]) < cutoff:
            break
        if not _confirm_close_panel(
            closes, e200, end_idx, confirm_bars=confirm, side=side
        ):
            continue
        start_confirm = end_idx - confirm + 1
        if start_confirm < 1 or int(stamps[start_confirm]) < cutoff:
            continue
        cross_idx = _last_cross_index(
            closes,
            e200,
            stamps,
            upto_index=start_confirm,
            cutoff_ms=cutoff,
            side=side,
        )
        if cross_idx < 0:
            continue
        cross_ts = int(stamps[cross_idx])
        meta.update(
            {
                "h1_panel_cross_bar_index": cross_idx,
                "h1_panel_cross_bar_ts": cross_ts,
                "h1_panel_ms_since_cross": int(now_ms) - cross_ts,
                "h1_panel_confirm_end_index": end_idx,
                "h1_panel_confirm_end_ts": int(stamps[end_idx]),
                "h1_panel_confirm_start_ts": int(stamps[start_confirm]),
            }
        )
        return True, cross_idx, end_idx, meta

    meta["h1_panel_reason"] = "no_cross_confirm_in_breakout_window"
    return False, -1, -1, meta


def _cross_in_window(
    closes: list[float],
    e200: list[float | None],
    stamps: list[int],
    i: int,
    *,
    now_ms: int,
    breakout_ms: int,
    side: PanelSide,
) -> tuple[bool, int, dict[str, Any]]:
    """Legacy helper: только пробой в окне (диагностика)."""
    cutoff = int(now_ms) - int(breakout_ms)
    cross_idx = _last_cross_index(
        closes, e200, stamps, upto_index=i, cutoff_ms=cutoff, side=side
    )
    meta: dict[str, Any] = {"h1_panel_breakout_cutoff_ms": cutoff}
    if cross_idx < 0:
        meta["h1_panel_reason"] = "no_cross_in_breakout_window"
        return False, -1, meta
    cross_ts = int(stamps[cross_idx])
    meta.update(
        {
            "h1_panel_cross_bar_index": cross_idx,
            "h1_panel_cross_bar_ts": cross_ts,
            "h1_panel_ms_since_cross": int(now_ms) - cross_ts,
        }
    )
    return True, cross_idx, meta


def evaluate_h1_ema200_panel(
    closes: list[float],
    stamps: list[int],
    bar_index: int,
    *,
    now_ms: int,
    side: PanelSide,
) -> dict[str, Any]:
    regime_days = config.em6_bybit_h1_ema200_panel_regime_days()
    confirm = config.em6_bybit_h1_ema200_panel_confirm_bars()
    breakout_ms = config.em6_bybit_h1_ema200_panel_breakout_ms()
    slope_bars = config.em6_bybit_h1_ema200_slope5_bars()
    min_slope = config.em6_bybit_h1_ema200_slope5_min_pct()
    max_slope = config.em6_bybit_h1_ema200_slope5_max_pct()
    i = bar_index
    meta: dict[str, Any] = {
        "watch_mode": "h1_ema200_panel",
        "h1_panel_side": side,
        "h1_panel_regime_days": regime_days,
        "h1_panel_breakout_days": config.em6_bybit_h1_ema200_panel_breakout_days(),
        "h1_panel_confirm_bars": confirm,
        "h1_ema200_slope_interval": H1_INTERVAL,
        "h1_ema200_slope_bars": slope_bars,
        "h1_ema200_slope_min_pct": min_slope,
        "h1_ema200_slope_max_pct": max_slope,
        "h1_ema200_panel_hit": False,
    }
    need = EMA_LEN + int((regime_days + config.em6_bybit_h1_ema200_panel_breakout_days()) * 24) + confirm + 8
    if len(closes) < need or i < EMA_LEN + confirm:
        meta["h1_panel_reason"] = "warmup"
        return meta

    e200 = ema(closes, EMA_LEN)
    e50 = ema(closes, EMA_MID)
    e100 = ema(closes, EMA_FAST)
    if e200[i] is None or e50[i] is None or e100[i] is None:
        meta["h1_panel_reason"] = "ema_warmup"
        return meta

    slope = ema200_slope_over_bars_pct(e200, i, bars=slope_bars)
    if slope is None:
        meta["h1_panel_reason"] = "slope_warmup"
        return meta
    meta["h1_ema200_slope5_pct"] = round(slope, 4)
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

    ok_x, cross_idx, _confirm_end, x_meta = _cross_and_confirm_in_window(
        closes,
        e200,
        stamps,
        i,
        now_ms=now_ms,
        breakout_ms=breakout_ms,
        confirm_bars=confirm,
        side=side,
    )
    meta.update(x_meta)
    if not ok_x or cross_idx < 0:
        return meta

    ok_days, n_regime = _regime_before_cross(
        closes,
        e200,
        cross_idx,
        side=side,
        regime_days=regime_days,
    )
    meta["h1_panel_regime_bars"] = n_regime
    if not ok_days:
        meta["h1_panel_reason"] = "regime_days_fail"
        return meta

    if side == "long":
        if slope < min_slope - 1e-12:
            meta["h1_panel_reason"] = "ema200_slope_not_up"
            return meta
        if slope > max_slope + 1e-12:
            meta["h1_panel_reason"] = "ema200_slope_too_steep"
            return meta
        meta["h1_ema200_slope_trend"] = "up"
    else:
        if slope > -min_slope + 1e-12:
            meta["h1_panel_reason"] = "ema200_slope_not_down"
            return meta
        if slope < -max_slope - 1e-12:
            meta["h1_panel_reason"] = "ema200_slope_too_steep"
            return meta
        meta["h1_ema200_slope_trend"] = "down"

    meta["h1_panel_reason"] = "ok"
    meta["h1_ema200_panel_hit"] = True
    meta["h1_ema200_slope_hit"] = True
    meta["expected_side"] = side
    return meta


def is_h1_ema200_slope5_panel_row(row: dict[str, Any]) -> bool:
    """Актуальный формат панели EMA200 H1 (не legacy M30 cross)."""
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
        "stretch_column": "H1E200",
        "since_ms": now_ms,
        "pending": False,
        "entry_json": ej,
        "stoch_ok": True,
    }


def _closed_h1_closes(
    http: Any,
    symbol: str,
    now_ms: int,
) -> tuple[list[float], list[int]] | None:
    regime = config.em6_bybit_h1_ema200_panel_regime_days()
    breakout = config.em6_bybit_h1_ema200_panel_breakout_days()
    need = max(
        config.em6_bybit_nw_kline_limit(),
        EMA_LEN + int((regime + breakout) * 24) + 20,
    )
    pack = fetch_klines_ohlc(http, symbol, interval=H1_INTERVAL, limit=need)
    if pack is None:
        return None
    closes, stamps, highs, lows = pack
    bars = [
        Bar(stamps[j], closes[j], highs[j], lows[j], closes[j], 0.0)
        for j in range(len(closes))
    ]
    closed = closed_bars(bars, H1_INTERVAL, now_ms)
    if len(closed) < EMA_LEN + 10:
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
    pack = c_list_ts if c_list_ts is not None else _closed_h1_closes(http, symbol, now_ms)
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
            pack = _closed_h1_closes(http, sym, ts)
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
            log.debug("h1 ema200 panel skip %s", sym, exc_info=True)

    def _sort_key(r: dict[str, Any]) -> float:
        ej = r.get("entry_json") or {}
        return abs(float(ej.get("h1_ema200_slope5_pct") or 0))

    short_hits.sort(key=_sort_key, reverse=True)
    long_hits.sort(key=_sort_key, reverse=True)
    log.info(
        "em6 h1 ema200 panel: short=%s long=%s / %s symbols in %.1fs",
        len(short_hits),
        len(long_hits),
        len(symbols),
        time.time() - t0,
    )
    return short_hits, long_hits