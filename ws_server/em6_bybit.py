"""Вкладка EMA6 Bybit: снимок из Redis или SQLite."""

from __future__ import annotations

import json
from typing import Any

import config
from signal_engine.live.em6_bybit.board import merge_public_snapshot, snapshot_from_db_fallback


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
                    "nb2_open_trades",
                    "nb2_closed_trades",
                    "open_trades",
                    "closed_trades",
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


def snapshot_for_ui(engine_cache: dict[str, Any] | None) -> dict[str, Any]:
    src = engine_cache if engine_cache else engine_cache_from_redis()
    return merge_public_snapshot(src)
