"""NB2: очередь претендентов 4TF→3TF и скан входа NW на M3."""

from __future__ import annotations

from typing import Any

from signal_engine.live.em6_bybit.nw_watch import NwCandidateWatch
from signal_engine.live.em6_bybit.rest_nw_universe import (
    StochWatchCandidate,
    scan_stoch_entries_for_watch,
)

NB2_TIER_QUAD = 4
NB2_TIER_TRIPLE = 3


def nb2_unified_queue(
    triple: dict[str, NwCandidateWatch],
    quad: dict[str, NwCandidateWatch],
    *,
    skip_symbols: set[str],
) -> list[tuple[int, NwCandidateWatch]]:
    """Одна очередь: сначала 4TF, затем 3TF без дубликатов символов."""
    ordered: list[tuple[int, NwCandidateWatch]] = []
    seen: set[str] = set()
    for sym, w in quad.items():
        if sym in skip_symbols or sym in seen:
            continue
        if w.phase != "quad_stoch_watch":
            continue
        seen.add(sym)
        ordered.append((NB2_TIER_QUAD, w))
    for sym, w in triple.items():
        if sym in skip_symbols or sym in seen:
            continue
        if w.phase != "triple_stoch_watch":
            continue
        seen.add(sym)
        ordered.append((NB2_TIER_TRIPLE, w))
    return ordered


def nb2_stoch_candidates(
    queue: list[tuple[int, NwCandidateWatch]],
) -> list[StochWatchCandidate]:
    out: list[StochWatchCandidate] = []
    for tier, w in queue:
        ef = dict(w.entry_filters or {})
        ef["nb2_tier"] = tier
        ef["nb2_phase"] = w.phase
        out.append(
            StochWatchCandidate(
                symbol=w.symbol,
                side=w.side,  # type: ignore[arg-type]
                close=float(w.close),
                entry_filters=ef,
            )
        )
    return out


def nb2_entry_snapshot(
    w: NwCandidateWatch,
    tier: int,
    arrow_sig: Any,
) -> dict[str, Any]:
    view = w.to_view() if hasattr(w, "to_view") else {}
    ej = arrow_sig.to_entry_json() if hasattr(arrow_sig, "to_entry_json") else {}
    return {
        "strategy": "NB2",
        "nb2_tier": tier,
        "candidate": view,
        "arrow_signal": ej,
        "entry_filters": dict(w.entry_filters or {}),
    }


def scan_nb2_m3_entries(
    http: Any,
    *,
    now_ms: int,
    candidates: list[StochWatchCandidate],
) -> list[Any]:
    if not candidates:
        return []
    return scan_stoch_entries_for_watch(
        http,
        now_ms=now_ms,
        watch=candidates,
        arrow_interval="3",
    )