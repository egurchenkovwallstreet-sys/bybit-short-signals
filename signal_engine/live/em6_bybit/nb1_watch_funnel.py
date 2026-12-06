"""Классификация NB1 после флэта для UI-воронки последнего watch-скана."""

from __future__ import annotations

from typing import Any

from signal_engine.live.em6_bybit.nadaraya_watson import Side
from signal_engine.live.em6_bybit.rest_nw_universe import StochWatchCandidate

NB1_FUNNEL_STAGE_WATCH_OK = "watch_ok"
NB1_FUNNEL_STAGE_FAIL_HTF = "fail_htf_nw"
NB1_FUNNEL_STAGE_FAIL_EMA_M15 = "fail_ema_m15"
NB1_FUNNEL_STAGE_FAIL_EMA_1H = "fail_ema_1h"

NB1_FUNNEL_PANELS: list[tuple[str, str]] = [
    ("Watch OK · NW+EMA", NB1_FUNNEL_STAGE_WATCH_OK),
    ("NW 1h не в сторону", NB1_FUNNEL_STAGE_FAIL_HTF),
    ("EMA M15", NB1_FUNNEL_STAGE_FAIL_EMA_M15),
    ("EMA 1h", NB1_FUNNEL_STAGE_FAIL_EMA_1H),
]

_REASON_TO_STAGE: dict[str, str] = {
    "htf_nw": NB1_FUNNEL_STAGE_FAIL_HTF,
    "ema_m15": NB1_FUNNEL_STAGE_FAIL_EMA_M15,
    "ema_1h": NB1_FUNNEL_STAGE_FAIL_EMA_1H,
}


def nb1_funnel_stage_from_pretender(
    pret_ok: bool, pret_meta: dict[str, Any]
) -> str | None:
    """Стадия воронки только если монета не флэт и в зоне %D (иначе None)."""
    reason = str(pret_meta.get("nb1_reason") or "")
    if reason in ("flat_m15", "stoch_d_zone", "stoch_d_entry", "warmup"):
        return None
    if pret_ok:
        return NB1_FUNNEL_STAGE_WATCH_OK
    return _REASON_TO_STAGE.get(reason)


def funnel_candidate_view(cand: StochWatchCandidate, stage: str) -> dict[str, Any]:
    ef = dict(cand.entry_filters or {})
    em15 = ef.get("ema_m15") if isinstance(ef.get("ema_m15"), dict) else {}
    em1h = ef.get("ema_1h") if isinstance(ef.get("ema_1h"), dict) else {}
    return {
        "symbol": cand.symbol,
        "side": cand.side,
        "close": round(float(cand.close), 8),
        "phase": "nb1_funnel",
        "nb1_funnel_stage": stage,
        "stoch_d": ef.get("stoch_d"),
        "flat_range_pct": ef.get("flat_range_pct"),
        "htf_ok": bool(ef.get("htf_ok")),
        "htf_last_side": ef.get("htf_last_side"),
        "htf_interval": ef.get("htf_interval"),
        "ema_m15_ok": em15.get("ema_ok"),
        "ema_1h_ok": em1h.get("ema_ok"),
        "ema_1h_fail": em1h.get("ema_fail"),
        "entry_json": ef,
    }