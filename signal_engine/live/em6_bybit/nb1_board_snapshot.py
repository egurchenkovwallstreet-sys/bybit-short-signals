"""Сборка панелей претендентов (как NB1) для nb1 / nb3."""

from __future__ import annotations

from typing import Any, Callable

import config
from signal_engine.live.em6_bybit.nw_watch import NwCandidateWatch


def build_nb1_like_candidate_panels(
    *,
    watch_map: dict[str, Any],
    triple_map: dict[str, Any],
    quad_map: dict[str, Any],
    last_universe: dict[str, Any],
    last_triple: dict[str, Any],
    last_quad: dict[str, Any],
    open_symbols: set[str],
    skip_stale: Callable[[dict[str, Any]], bool],
    strategy_line: str,
) -> dict[str, Any]:
    stoch_phase = "nb3_stoch_watch" if strategy_line == "nb3" else "stoch_watch"
    live_stoch = [
        w
        for w in watch_map.values()
        if w.symbol not in open_symbols
        and isinstance(w, NwCandidateWatch)
        and w.phase == stoch_phase
    ]
    if live_stoch:
        watch_snapshot = list(live_stoch)
    elif last_universe:
        watch_snapshot = list(last_universe.values())
    else:
        watch_snapshot = []

    cand_rows: list[dict[str, Any]] = []
    by_column: dict[str, list[dict[str, Any]]] = {}
    if config.em6_bybit_use_nw_entry() or config.em6_bybit_use_nw_smoother():
        from signal_engine.live.em6_bybit.nw_entry_filters import sort_candidates_by_stoch

        for w in watch_snapshot:
            if hasattr(w, "to_view"):
                v = w.to_view()
                v["strategy_line"] = strategy_line
                if skip_stale(v):
                    continue
                col = v.get("stretch_column") or "NW"
                cand_rows.append(v)
                by_column.setdefault(col, []).append(v)
        cand_rows = sort_candidates_by_stoch(cand_rows)
        for col in list(by_column.keys()):
            by_column[col] = sort_candidates_by_stoch(by_column[col])
    else:
        from signal_engine.live.em6_bybit.grid_entry import stretch_column_label

        for w in sorted(
            watch_snapshot,
            key=lambda x: getattr(x, "last_stretch", 0),
            reverse=True,
        ):
            v = w.to_view()
            v["strategy_line"] = strategy_line
            col = stretch_column_label(w.last_stretch)
            v["stretch_column"] = col
            cand_rows.append(v)
            by_column.setdefault(col, []).append(v)

    def _stretch_col_sort_key(s: str) -> float:
        if s.startswith("NW") or s.startswith("STOCH"):
            return 1e9
        try:
            return float(str(s).split("–")[0])
        except ValueError:
            return 1e9

    columns = [
        {"label": label, "candidates": by_column[label]}
        for label in sorted(by_column.keys(), key=_stretch_col_sort_key, reverse=True)
    ]

    triple_rows: list[dict[str, Any]] = []
    triple_columns: list[dict[str, Any]] = []
    quad_rows: list[dict[str, Any]] = []
    quad_columns: list[dict[str, Any]] = []
    if config.em6_bybit_use_nw_smoother():
        from signal_engine.live.em6_bybit.nw_entry_filters import sort_candidates_by_stoch

        triple_snap = [
            w
            for w in triple_map.values()
            if w.symbol not in open_symbols
        ] or list(last_triple.values())
        for w in triple_snap:
            if hasattr(w, "to_view"):
                v = w.to_view()
                v["strategy_line"] = strategy_line
                if skip_stale(v):
                    continue
                triple_rows.append(v)
        triple_rows = sort_candidates_by_stoch(triple_rows)
        triple_columns = [
            {"label": "3TF ▲ long", "candidates": [r for r in triple_rows if r.get("side") == "long"]},
            {"label": "3TF ▼ short", "candidates": [r for r in triple_rows if r.get("side") == "short"]},
        ]
        quad_snap = [
            w for w in quad_map.values() if w.symbol not in open_symbols
        ] or list(last_quad.values())
        for w in quad_snap:
            if hasattr(w, "to_view"):
                v = w.to_view()
                v["strategy_line"] = strategy_line
                if skip_stale(v):
                    continue
                quad_rows.append(v)
        quad_rows = sort_candidates_by_stoch(quad_rows)
        quad_columns = [
            {"label": "4TF ▲ long", "candidates": [r for r in quad_rows if r.get("side") == "long"]},
            {"label": "4TF ▼ short", "candidates": [r for r in quad_rows if r.get("side") == "short"]},
        ]

    return {
        "candidates": cand_rows,
        "candidate_columns": columns,
        "triple_stoch_candidates": triple_rows,
        "triple_stoch_columns": triple_columns,
        "quad_stoch_candidates": quad_rows,
        "quad_stoch_columns": quad_columns,
        "watch_count": len(cand_rows),
        "triple_stoch_count": len(triple_rows),
        "quad_stoch_count": len(quad_rows),
    }