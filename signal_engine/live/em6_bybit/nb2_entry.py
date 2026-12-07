"""NB2: претенденты 3TF/4TF (стох M15+M30+1h [+4h]); вход NW на EM6_NB2_ENTRY_ARROW_INTERVAL."""

from __future__ import annotations

from typing import Any

import config
from signal_engine.live.em6_bybit.nw_watch import NwCandidateWatch
from signal_engine.live.em6_bybit.rest_nw_universe import (
    StochWatchCandidate,
    scan_stoch_entries_for_watch,
)

# Legacy (3TF/4TF очередь) — тесты / старые отчёты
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
    arrow_sig: Any,
) -> dict[str, Any]:
    view = w.to_view() if hasattr(w, "to_view") else {}
    ej = arrow_sig.to_entry_json() if hasattr(arrow_sig, "to_entry_json") else {}
    return {
        "strategy": "NB2",
        "entry_arrow_interval": config.em6_nb2_entry_arrow_interval(),
        "candidate": view,
        "arrow_signal": ej,
        "entry_filters": dict(w.entry_filters or {}),
    }


def scan_nb2_arrow_entries(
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
        arrow_interval=config.em6_nb2_entry_arrow_interval(),
    )
    return entries


def scan_nb2_m3_entries(
    http: Any,
    *,
    now_ms: int,
    candidates: list[StochWatchCandidate],
) -> list[Any]:
    """Устаревшее имя; используйте scan_nb2_arrow_entries."""
    return scan_nb2_arrow_entries(http, now_ms=now_ms, candidates=candidates)