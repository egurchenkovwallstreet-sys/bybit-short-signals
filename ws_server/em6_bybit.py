"""Вкладка EMA6 Bybit: снимок из Redis или SQLite."""

from __future__ import annotations

import copy
import json
import threading
import time
from typing import Any

import config
from signal_engine.live.em6_bybit.board import (
    merge_public_snapshot,
    refresh_dashboard_tick_snapshot,
    refresh_open_financials_snapshot,
    snapshot_from_db_fallback,
    snapshot_shell_from_engine_cache,
)

_UI_SNAPSHOT_TTL_SEC = 0.75
_UI_FULL_MERGE_MIN_SEC = 90.0
_UI_OPEN_REFRESH_MIN_SEC = 0.45
_ui_lock = threading.Lock()
_ui_cond = threading.Condition(_ui_lock)
_ui_payload: dict[str, Any] | None = None
_ui_payload_at: float = 0.0
_ui_merging = False
_last_full_merge_at: float = 0.0
_last_open_refresh_at: float = 0.0

_ENGINE_LIST_KEYS = (
    "candidates",
    "candidate_columns",
    "opposite_candidates",
    "opposite_candidate_columns",
    "m30_ema200_priority_short_candidates",
    "m30_ema200_priority_short_candidate_columns",
    "m30_ema200_priority_long_candidates",
    "m30_ema200_priority_long_candidate_columns",
    "volume_stair_candidates",
    "volume_stair_candidate_columns",
    "h1_ema200_reclaim_long_candidates",
    "h1_ema200_reclaim_long_candidate_columns",
    "h1_ema200_reclaim_short_candidates",
    "h1_ema200_reclaim_short_candidate_columns",
    "amplitude_expand_candidates",
    "amplitude_expand_candidate_columns",
    "amplitude_contract_candidates",
    "amplitude_contract_candidate_columns",
    "triple_stoch_candidates",
    "triple_stoch_columns",
    "quad_stoch_candidates",
    "quad_stoch_columns",
    "nb2_candidates",
    "nb2_columns",
    "nb3_candidates",
    "nb3_candidate_columns",
    "open_trades",
    "nb2_open_trades",
    "nb3_open_trades",
)

_WALLET_SUMMARY_KEYS = frozenset(
    {
        "wallet_usdt",
        "wallet_equity",
        "wallet_available",
        "total_unrealised_pnl",
        "nb1_unrealised_pnl",
        "nb2_unrealised_pnl",
        "nb3_unrealised_pnl",
        "wallet_equity_day_delta",
        "wallet_equity_day_baseline",
        "closed_stats_source",
        "performance",
        "nb1_performance",
        "nb2_performance",
        "nb1_period_unreal_open",
        "nb2_period_unreal_open",
        "session_pnl_usd",
        "exchange_open_positions",
    }
)


_OPEN_OVERLAY_KEYS = frozenset({"open_trades", "nb2_open_trades", "nb3_open_trades"})


def _should_keep_cached_open_lists(
    base: dict[str, Any], src: dict[str, Any], key: str
) -> bool:
    """Redis иногда шлёт open_trades=[] между тиками — не затирать merge с биржей."""
    if key not in _OPEN_OVERLAY_KEYS:
        return False
    incoming = src.get(key)
    if not isinstance(incoming, list) or len(incoming) > 0:
        return False
    cached = base.get(key) or []
    if not isinstance(cached, list) or len(cached) == 0:
        return False
    summ = src.get("summary") or base.get("summary") or {}
    ex_n = int(summ.get("exchange_open_positions") or 0)
    sum_n = int(summ.get("nb1_open_trades") or 0) + int(
        summ.get("nb2_open_trades") or 0
    )
    if ex_n > 0 or sum_n > 0:
        return True
    if summ.get("entry_scan_in_progress") or summ.get("nb2_entry_scan_in_progress"):
        return True
    return False


def overlay_engine_lists(base: dict[str, Any], src: dict[str, Any] | None) -> dict[str, Any]:
    """Списки и флаги движка — из Redis; закрытые и performance оставляем из UI-кэша."""
    if not src:
        return base
    from signal_engine.live.em6_bybit.board import filter_open_rows_superseded_by_closed

    closed_f = list(src.get("closed_trades") or base.get("closed_trades") or [])
    out = copy.deepcopy(base)
    for key in _ENGINE_LIST_KEYS:
        if key in src and isinstance(src[key], list):
            if _should_keep_cached_open_lists(base, src, key):
                if key in _OPEN_OVERLAY_KEYS:
                    cached = list(base.get(key) or [])
                    out[key] = filter_open_rows_superseded_by_closed(cached, closed_f)
                continue
            rows = list(src[key])
            if key in _OPEN_OVERLAY_KEYS:
                rows = filter_open_rows_superseded_by_closed(rows, closed_f)
            out[key] = rows
    bs = out.setdefault("summary", {})
    for key, val in (src.get("summary") or {}).items():
        if key not in _WALLET_SUMMARY_KEYS:
            bs[key] = val
    return out


class Em6BybitCache:
    def __init__(self) -> None:
        self.payload: dict[str, Any] | None = None

    def apply(self, envelope: dict[str, Any]) -> bool:
        if envelope.get("type") != "em6_bybit":
            return False
        data = envelope.get("data")
        if not isinstance(data, dict):
            return False
        prev = self.payload
        if prev:
            summ = data.get("summary") or {}
            busy = bool(
                summ.get("watch_scan_in_progress")
                or summ.get("entry_scan_in_progress")
            )
            if busy:
                merged = dict(data)
                for key in (
                    "candidates",
                    "candidate_columns",
                    "volume_stair_candidates",
                    "volume_stair_candidate_columns",
                    "h1_ema200_reclaim_long_candidates",
                    "h1_ema200_reclaim_long_candidate_columns",
                    "h1_ema200_reclaim_short_candidates",
                    "h1_ema200_reclaim_short_candidate_columns",
                    "amplitude_expand_candidates",
                    "amplitude_expand_candidate_columns",
                    "amplitude_contract_candidates",
                    "amplitude_contract_candidate_columns",
                    "triple_stoch_candidates",
                    "triple_stoch_columns",
                    "quad_stoch_candidates",
                    "quad_stoch_columns",
                    "nb2_candidates",
                    "nb2_columns",
                ):
                    if not (merged.get(key) or []) and (prev.get(key) or []):
                        merged[key] = prev[key]
                data = merged
        self.payload = data
        return True

    def view(self) -> dict[str, Any] | None:
        return self.payload


def snapshot_from_db() -> dict[str, Any]:
    return snapshot_from_db_fallback()


def engine_cache_from_redis() -> dict[str, Any] | None:
    """Снимок движка из Redis (если WS-кэш ещё не получил pubsub)."""
    try:
        import redis

        raw = redis.Redis.from_url(
            config.REDIS_URL, decode_responses=True, socket_connect_timeout=2
        ).get(config.REDIS_EM6_SNAPSHOT_KEY)
        if not raw:
            return None
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def warm_ui_snapshot_cache() -> None:
    """Фоновый прогрев после рестарта ws-server (первый клиент не ждёт ~30s merge)."""
    try:
        snapshot_for_ui(engine_cache_from_redis())
    except Exception:
        pass


def snapshot_for_ui(
    engine_cache: dict[str, Any] | None,
    *,
    force_refresh: bool = False,
    refresh_open: bool = False,
    dashboard_tick: bool = False,
) -> dict[str, Any]:
    """Кэш UI: тяжёлый merge редко; dashboard_tick — открытые/закрытые/деньги для UI."""
    global _ui_merging, _ui_payload, _ui_payload_at
    global _last_full_merge_at, _last_open_refresh_at
    src = engine_cache if engine_cache else engine_cache_from_redis()
    now = time.monotonic()
    with _ui_cond:
        if _ui_merging and _ui_payload is not None and not dashboard_tick:
            return copy.deepcopy(overlay_engine_lists(_ui_payload, src))
        if (
            dashboard_tick
            and not force_refresh
            and _ui_payload is not None
        ):
            _ui_merging = True
        elif refresh_open and not force_refresh and not dashboard_tick and _ui_payload is not None:
            if now - _last_open_refresh_at >= _UI_OPEN_REFRESH_MIN_SEC:
                base = overlay_engine_lists(_ui_payload, src)
                _ui_merging = True
            else:
                merged = overlay_engine_lists(_ui_payload, src)
                return copy.deepcopy(merged)
        elif (
            not force_refresh
            and not refresh_open
            and _ui_payload is not None
            and now - _ui_payload_at < _UI_SNAPSHOT_TTL_SEC
        ):
            merged = overlay_engine_lists(_ui_payload, src)
            return copy.deepcopy(merged)
        elif (
            not force_refresh
            and not refresh_open
            and _ui_payload is not None
            and now - _last_full_merge_at < _UI_FULL_MERGE_MIN_SEC
        ):
            merged = overlay_engine_lists(_ui_payload, src)
            return copy.deepcopy(merged)
        else:
            _ui_merging = True
    try:
        if dashboard_tick and not force_refresh:
            if _ui_payload is not None:
                base = overlay_engine_lists(_ui_payload, src)
            elif src:
                base = snapshot_shell_from_engine_cache(src)
            else:
                base = merge_public_snapshot(src)
            payload = refresh_dashboard_tick_snapshot(base)
            _last_open_refresh_at = time.monotonic()
        elif refresh_open and not force_refresh and _ui_payload is not None:
            base = overlay_engine_lists(_ui_payload, src)
            payload = refresh_open_financials_snapshot(base)
            _last_open_refresh_at = time.monotonic()
        else:
            payload = merge_public_snapshot(src)
            _last_full_merge_at = time.monotonic()
    finally:
        with _ui_cond:
            _ui_payload = payload
            _ui_payload_at = time.monotonic()
            _ui_merging = False
            _ui_cond.notify_all()
    return copy.deepcopy(payload)