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
    refresh_open_financials_snapshot,
    snapshot_from_db_fallback,
)

_UI_SNAPSHOT_TTL_SEC = 0.75
_ui_lock = threading.Lock()
_ui_cond = threading.Condition(_ui_lock)
_ui_payload: dict[str, Any] | None = None
_ui_payload_at: float = 0.0
_ui_merging = False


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
) -> dict[str, Any]:
    """Тяжёлый merge с Bybit — кэш + singleflight; refresh_open — только uPnL/позиции."""
    global _ui_merging, _ui_payload, _ui_payload_at
    src = engine_cache if engine_cache else engine_cache_from_redis()
    now = time.monotonic()
    with _ui_cond:
        if (
            refresh_open
            and not force_refresh
            and _ui_payload is not None
            and not _ui_merging
        ):
            try:
                payload = refresh_open_financials_snapshot(_ui_payload)
            except Exception:
                payload = None
            if payload is not None:
                _ui_payload = payload
                return copy.deepcopy(payload)
        if (
            not force_refresh
            and not refresh_open
            and _ui_payload is not None
            and now - _ui_payload_at < _UI_SNAPSHOT_TTL_SEC
        ):
            return copy.deepcopy(_ui_payload)
        while _ui_merging:
            _ui_cond.wait(timeout=120.0)
            if (
                not force_refresh
                and not refresh_open
                and _ui_payload is not None
                and time.monotonic() - _ui_payload_at < _UI_SNAPSHOT_TTL_SEC
            ):
                return copy.deepcopy(_ui_payload)
        _ui_merging = True
    try:
        if (
            refresh_open
            and not force_refresh
            and _ui_payload is not None
        ):
            payload = refresh_open_financials_snapshot(_ui_payload)
        else:
            payload = merge_public_snapshot(src)
    finally:
        with _ui_cond:
            _ui_payload = payload
            _ui_payload_at = time.monotonic()
            _ui_merging = False
            _ui_cond.notify_all()
    return payload
