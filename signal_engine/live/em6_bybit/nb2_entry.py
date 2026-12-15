"""НВ2: претенденты EMA200 HTF (4h) → пробой NW smoother на M5 + фильтр EMA200 HTF."""

from __future__ import annotations

from typing import Any, Literal

import config
from signal_engine.indicators import ema
from signal_engine.live.em6_bybit.m30_ema200_priority_watch import (
    EMA_LEN,
    _closed_htf_closes,
    _price_on_breakout_side,
    nv2_ema200_panel_interval,
)
from signal_engine.live.em6_bybit.m30_nw_break_entry import nw_interval_break_entry_signal
from signal_engine.live.em6_bybit.nadaraya_watson import NwArrowSignal, Side
from signal_engine.live.em6_bybit.rest_nw_universe import fetch_klines_ohlc

PanelSide = Literal["long", "short"]

NV2_ENTRY_LOGIC = "nv2_h4_ema200_m5_nw_break"
# Совместимость со сделками/журналом до смены TF входа
NV2_ENTRY_LOGIC_LEGACY = (
    "nv2_h4_ema200_m30_nw_break",
    "nv2_h1_ema200_m30_nw_break",
)


def nv2_htf_stretch_in_trade_dir_pct(*, side: PanelSide, dist_pct: float) -> float:
    """Процент «отрыва» close от EMA200 по стороне сделки (≥0 в сторону long/short)."""
    d = float(dist_pct)
    return d if side == "long" else -d


def nv2_htf_ema200_stretch_blocks_entry(*, side: PanelSide, dist_pct: float) -> bool:
    cap = config.em6_nb2_max_ema200_4h_stretch_pct()
    return nv2_htf_stretch_in_trade_dir_pct(side=side, dist_pct=dist_pct) > cap + 1e-9


def nv2_htf_close_vs_ema200_ok(
    http: Any,
    symbol: str,
    *,
    side: PanelSide,
    now_ms: int,
    interval: str | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Цена на закрытой HTF (4h) по сторону EMA200 (шорт: ниже 200)."""
    htf = interval or nv2_ema200_panel_interval()
    meta: dict[str, Any] = {"nv2_htf_interval": htf}
    pack = _closed_htf_closes(http, symbol, now_ms, interval=htf)
    if pack is None:
        meta["nv2_htf_reason"] = "no_htf_bars"
        return False, meta
    closes, stamps = pack
    if len(closes) < EMA_LEN + 2:
        meta["nv2_htf_reason"] = "htf_warmup"
        return False, meta
    e200 = ema(closes, EMA_LEN)
    i = len(closes) - 1
    if e200[i] is None:
        meta["nv2_htf_reason"] = "ema200_warmup"
        return False, meta
    c = float(closes[i])
    e = float(e200[i])
    meta.update(
        {
            "nv2_htf_close": round(c, 8),
            "nv2_htf_ema200": round(e, 8),
            "nv2_htf_bar_ts": int(stamps[i]),
        }
    )
    dist_pct = (c - e) / abs(e) * 100.0
    meta["nv2_htf_dist_pct"] = round(dist_pct, 4)
    stretch = nv2_htf_stretch_in_trade_dir_pct(side=side, dist_pct=dist_pct)
    meta["nv2_htf_stretch_pct"] = round(stretch, 4)
    meta["nv2_htf_stretch_max_pct"] = config.em6_nb2_max_ema200_4h_stretch_pct()

    ok = _price_on_breakout_side(c, e, side=side)
    if not ok:
        meta["nv2_htf_reason"] = "price_not_vs_ema200"
        return False, meta
    if nv2_htf_ema200_stretch_blocks_entry(side=side, dist_pct=dist_pct):
        meta["nv2_htf_reason"] = "ema200_4h_stretch_over_max"
        return False, meta
    meta["nv2_htf_reason"] = "ok"
    return True, meta


def nv2_pretender_queue(
    short_rows: list[dict[str, Any]],
    long_rows: list[dict[str, Any]],
    *,
    skip_symbols: set[str],
) -> list[dict[str, Any]]:
    """Все претенденты EMA200 HTF (short + long), без открытых символов."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in short_rows + long_rows:
        sym = str(row.get("symbol") or "")
        if not sym or sym in skip_symbols or sym in seen:
            continue
        side = str(row.get("side") or "")
        if side not in ("long", "short"):
            continue
        seen.add(sym)
        out.append(row)
    return out


def nb2_entry_snapshot(
    pretender: dict[str, Any],
    sig: NwArrowSignal | Any,
) -> dict[str, Any]:
    ej = sig.to_entry_json() if hasattr(sig, "to_entry_json") else {}
    pret_ej = pretender.get("entry_json") if isinstance(pretender.get("entry_json"), dict) else {}
    return {
        "strategy": "NV2",
        "entry_logic": NV2_ENTRY_LOGIC,
        "pretender": {
            "symbol": pretender.get("symbol"),
            "side": pretender.get("side"),
            "phase": pretender.get("phase"),
            "signal_bar_ts": pretender.get("signal_bar_ts"),
            "entry_json": dict(pret_ej),
        },
        "arrow_signal": ej,
    }


def scan_nv2_nw_entries(
    http: Any,
    *,
    now_ms: int,
    pretenders: list[dict[str, Any]],
) -> list[NwArrowSignal]:
    if not pretenders:
        return []
    need = config.em6_bybit_nw_kline_limit()
    out: list[NwArrowSignal] = []
    htf = nv2_ema200_panel_interval()
    entry_iv = config.em6_nb2_entry_arrow_interval()
    for row in pretenders:
        sym = str(row.get("symbol") or "")
        side = str(row.get("side") or "")
        if not sym or side not in ("long", "short"):
            continue
        htf_ok, htf_meta = nv2_htf_close_vs_ema200_ok(
            http, sym, side=side, now_ms=now_ms, interval=htf  # type: ignore[arg-type]
        )
        if not htf_ok:
            continue
        pack_nw = fetch_klines_ohlc(http, sym, interval=entry_iv, limit=need)
        if pack_nw is None:
            continue
        pret_ej = row.get("entry_json") if isinstance(row.get("entry_json"), dict) else {}
        prefill: dict[str, Any] = {
            **dict(pret_ej),
            **htf_meta,
            "watch_mode": "nv2_ema200_pretender",
            "strategy_line": "nb2",
            "entry_logic": NV2_ENTRY_LOGIC,
            "nv2_pretender_phase": row.get("phase"),
            "nb2_entry_arrow_interval": entry_iv,
        }
        sig = nw_interval_break_entry_signal(
            sym,
            now_ms,
            interval=entry_iv,
            required_side=side,  # type: ignore[arg-type]
            pack=pack_nw,
            prefill=prefill,
            skip_ema20_veto=True,
            entry_logic=NV2_ENTRY_LOGIC,
        )
        if sig is not None:
            out.append(sig)
    return out


# Совместимость
scan_nv2_m30_entries = scan_nv2_nw_entries