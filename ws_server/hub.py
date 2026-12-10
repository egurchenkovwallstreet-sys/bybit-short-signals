"""Раздача снимков в браузер не чаще 10 Гц. Тикеры пакуются раз в 500 мс.

Пока Redis молчит, на странице пример. Живая доска его заменяет.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import time
from typing import Any

import config
from signal_engine.live.em6_bybit.board import refresh_open_financials_snapshot
from ws_server.cache import MarketCache
from ws_server.em6_bybit import Em6BybitCache, snapshot_for_ui
from ws_server.paper import PaperCache
from ws_server.demo import demo_board, demo_market, demo_stats
from ws_server.stats import compute_stats


log = logging.getLogger(__name__)

# Bybit REST на каждый WS-тик убивает UI; движок и так шлёт кандидатов из Redis.
_EM6_WS_OPEN_REFRESH_MIN_SEC = 2.0
_EM6_OPEN_LIST_KEYS = (
    "open_trades",
    "nb2_open_trades",
    "nb3_open_trades",
)
_EM6_CLOSED_LIST_KEYS = (
    "closed_trades",
    "nb2_closed_trades",
    "nb3_closed_trades",
)
_EM6_OPEN_OVERLAY_SUMMARY_KEYS = (
    "exchange_open_positions",
    "nb1_open_trades",
    "nb2_open_trades",
    "nb3_open_trades",
    "total_unrealised_pnl",
    "nb1_unrealised_pnl",
    "nb2_unrealised_pnl",
    "nb3_unrealised_pnl",
    "data_source",
)

_EM6_STICKY_SUMMARY_KEYS = (
    "wallet_usdt",
    "wallet_equity",
    "wallet_available",
    "total_unrealised_pnl",
    "nb1_unrealised_pnl",
    "nb2_unrealised_pnl",
    "nb3_unrealised_pnl",
    "session_pnl_usd",
    "wallet_equity_day_delta",
    "wallet_equity_day_baseline",
    "wallet_equity_week_baseline",
    "wallet_equity_month_baseline",
    "period_unreal_open",
    "nb1_period_unreal_open",
    "nb2_period_unreal_open",
    "performance",
    "nb1_performance",
    "nb2_performance",
    "win_rate",
    "profit_factor",
    "profit_factor_infinite",
    "total_pnl_closed",
    "nb1_pnl_closed",
    "nb2_pnl_closed",
    "closed_trades",
    "nb1_closed_trades",
    "nb2_closed_trades",
    "closed_stats_source",
)


class Client:
    def __init__(self, websocket: Any) -> None:
        self.websocket = websocket
        self.symbol: str | None = None
        self.interval = "1"
        self.force_detail = False
        self.pump_scan_symbol: str | None = None
        self.pump_scan_interval = "15"
        self.force_pump_scan_detail = False
        self.x2_retrace_symbol: str | None = None
        self.x2_retrace_interval = "60"
        self.force_x2_retrace_detail = False
        self.pump_strategy_symbol: str | None = None
        self.pump_strategy_interval = "15"
        self.force_pump_strategy_detail = False
        self.vacuum_lh_symbol: str | None = None
        self.vacuum_lh_interval = config.VACUUM_LH_DEFAULT_INTERVAL
        self.vacuum_lh_chart_interval = config.VACUUM_LH_DEFAULT_INTERVAL
        self.force_vacuum_lh_detail = False


def _em6_capture_open_overlay(payload: dict[str, Any]) -> dict[str, Any]:
    """Последний merge с Bybit — подмешивать между REST refresh, чтобы WS не слал Redis-only."""
    ov: dict[str, Any] = {}
    for key in _EM6_OPEN_LIST_KEYS:
        rows = payload.get(key)
        if isinstance(rows, list):
            ov[key] = copy.deepcopy(rows)
    for key in _EM6_CLOSED_LIST_KEYS:
        rows = payload.get(key)
        if isinstance(rows, list) and rows:
            ov[key] = copy.deepcopy(rows)
    summ = payload.get("summary") or {}
    ov["summary"] = {
        k: summ[k] for k in _EM6_OPEN_OVERLAY_SUMMARY_KEYS if k in summ
    }
    return ov


def _em6_expected_open_positions(payload: dict[str, Any]) -> int:
    summ = payload.get("summary") or {}
    ex_n = int(summ.get("exchange_open_positions") or 0)
    if ex_n > 0:
        return ex_n
    return (
        int(summ.get("nb1_open_trades") or 0)
        + int(summ.get("nb2_open_trades") or 0)
        + int(summ.get("nb3_open_trades") or 0)
    )


def _em6_apply_open_overlay(payload: dict[str, Any], overlay: dict[str, Any] | None) -> None:
    if not overlay:
        return
    ex_n = _em6_expected_open_positions(payload)
    for key in _EM6_OPEN_LIST_KEYS:
        incoming = payload.get(key)
        if not isinstance(incoming, list):
            incoming = []
        cached = overlay.get(key)
        if not isinstance(cached, list) or not cached:
            continue
        use_cached = False
        if len(incoming) == 0 and (ex_n > 0 or len(cached) > 0):
            use_cached = True
        elif ex_n > 0 and len(incoming) < ex_n and len(cached) > len(incoming):
            use_cached = True
        if use_cached:
            payload[key] = copy.deepcopy(cached)
    for key in _EM6_CLOSED_LIST_KEYS:
        incoming = payload.get(key)
        if isinstance(incoming, list) and incoming:
            continue
        cached = overlay.get(key)
        if isinstance(cached, list) and cached:
            payload[key] = copy.deepcopy(cached)
    bs = payload.setdefault("summary", {})
    for key, val in (overlay.get("summary") or {}).items():
        bs[key] = val


def _em6_apply_sticky_financials(
    payload: dict[str, Any], sticky: dict[str, Any], *, refreshed: bool
) -> dict[str, Any]:
    summ = payload.setdefault("summary", {})
    if refreshed:
        sticky.clear()
        for key in _EM6_STICKY_SUMMARY_KEYS:
            if key in summ:
                sticky[key] = summ[key]
        summ["financials_refreshed"] = True
    elif sticky:
        for key, val in sticky.items():
            if val is not None:
                summ[key] = val
        summ["financials_refreshed"] = False
    return payload


class Hub:
    def __init__(self) -> None:
        self.cache = MarketCache()
        self.paper = PaperCache()
        self.em6_bybit = Em6BybitCache()
        self.clients: set[Client] = set()
        self.paper_dirty = False
        self.em6_bybit_dirty = False
        self.demo = False
        self._had_live_board = False
        self.board_dirty = False
        self.pump_scan_dirty = False
        self.pump_signals_dirty = False
        self.x2_retrace_dirty = False
        self.pump_strategy_dirty = False
        self.vacuum_lh_dirty = False
        self.pump_lab_dirty = False
        self.market_dirty = False
        self._stopped = False
        self._stats_cache: dict[str, Any] | None = None
        self._stats_at = 0.0
        self._last_em6_push = 0.0
        self._last_em6_open_refresh = 0.0
        self._em6_sticky_fin: dict[str, Any] = {}
        self._em6_open_overlay: dict[str, Any] | None = None
        self._em6_live_refresh_sec = 2.0

    def load_demo(self) -> None:
        columns = demo_board()
        self.cache.columns = columns
        self.cache._reindex()
        market = demo_market(columns)
        self.cache.klines = market["klines"]
        from ws_server.cache import _ensure_book_side_maps

        demo_book = dict(market["book"])
        _ensure_book_side_maps(demo_book)
        self.cache.books["BEAMUSDT"] = demo_book
        self.cache.liquidations["BEAMUSDT"] = market["liquidations"]
        self.cache.oi["BEAMUSDT"] = market["oi"]
        self.cache.cvd["BEAMUSDT"] = market["cvd"]
        self.cache.funding["BEAMUSDT"] = market["funding"]
        self.demo = True
        self.board_dirty = True
        self.market_dirty = True
        log.info("Redis недоступен, на странице пример доски")

    def stats(self) -> dict[str, Any]:
        now = time.monotonic()
        if self._stats_cache is not None and now - self._stats_at < 5:
            return self._stats_cache
        calculated = compute_stats(config.PAPER_SQLITE_PATH)
        global_metrics = (calculated.get("global") or {}).get("metrics") or {}
        closed = int(global_metrics.get("closed") or 0)
        if closed == 0 and self.demo:
            calculated = demo_stats()
        self._stats_cache = calculated
        self._stats_at = now
        return calculated

    def snapshot(self, client: Client) -> dict[str, Any]:
        return {
            "type": "snapshot",
            "demo": self.demo,
            "stats": self.stats(),
            "paper_test": self.paper.view(),
            "em6_bybit": snapshot_for_ui(self.em6_bybit.view()),
            "pump_signals": self.cache.view_pump_signals_board(),
        }

    def on_client(self, client: Client, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "ping":
            return
        if kind == "select":
            symbol = str(message.get("symbol") or "")
            if symbol in self.cache.signals:
                client.symbol = symbol
                client.force_detail = True
        elif kind == "interval":
            interval = str(message.get("interval") or "1")
            if interval in {"1", "3", "5", "15", "60", "240", "D"}:
                client.interval = interval
                client.force_detail = True
        elif kind == "select_pump_scan":
            symbol = str(message.get("symbol") or "")
            if symbol in self.cache.pump_scan_signals:
                client.pump_scan_symbol = symbol
                client.force_pump_scan_detail = True
        elif kind == "pump_scan_interval":
            interval = str(message.get("interval") or "15")
            if interval in {"1", "3", "5", "15", "30", "60", "240", "D"}:
                client.pump_scan_interval = interval
                client.force_pump_scan_detail = True
        elif kind == "select_x2_retrace":
            symbol = str(message.get("symbol") or "")
            if symbol in self.cache.x2_retrace_signals:
                client.x2_retrace_symbol = symbol
                client.force_x2_retrace_detail = True
        elif kind == "x2_retrace_interval":
            interval = str(message.get("interval") or "60")
            if interval in {"1", "3", "5", "15", "30", "60", "240", "D"}:
                client.x2_retrace_interval = interval
                client.force_x2_retrace_detail = True
        elif kind == "select_pump_strategy":
            symbol = str(message.get("symbol") or "")
            if symbol in self.cache.pump_strategy_by_symbol:
                client.pump_strategy_symbol = symbol
                client.force_pump_strategy_detail = True
        elif kind == "pump_strategy_interval":
            interval = str(message.get("interval") or "15")
            if interval in {"1", "3", "5", "15", "30", "60", "240", "D"}:
                client.pump_strategy_interval = interval
                client.force_pump_strategy_detail = True
        elif kind == "select_vacuum_lh":
            symbol = str(message.get("symbol") or "").strip().upper()
            if len(symbol) >= 2:
                client.vacuum_lh_symbol = symbol
                client.force_vacuum_lh_detail = True
        elif kind == "vacuum_lh_interval":
            interval = str(message.get("interval") or config.VACUUM_LH_DEFAULT_INTERVAL)
            if interval in config.VACUUM_LH_INTERVALS:
                client.vacuum_lh_interval = interval
                self.cache._reindex_vacuum_lh(interval)
                client.force_vacuum_lh_detail = True
        elif kind == "vacuum_lh_chart_interval":
            interval = str(message.get("interval") or config.VACUUM_LH_DEFAULT_INTERVAL)
            if interval in config.VACUUM_LH_CONFLUENCE_INTERVALS:
                client.vacuum_lh_chart_interval = interval
                client.force_vacuum_lh_detail = True

    async def run(self) -> None:
        flush = asyncio.create_task(self._flush_loop())
        try:
            while not self._stopped:
                try:
                    await self._listen_redis()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    log.warning(
                        "Поток Redis недоступен: %s: %s",
                        type(exc).__name__,
                        exc,
                        exc_info=True,
                    )
                    if not self._had_live_board and not self.cache.signals:
                        self.load_demo()
                    await asyncio.sleep(5)
        finally:
            flush.cancel()
            try:
                await flush
            except asyncio.CancelledError:
                pass

    def stop(self) -> None:
        self._stopped = True

    async def _listen_redis(self) -> None:
        import redis.asyncio as redis_async

        client = redis_async.from_url(
            config.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_keepalive=True,
            health_check_interval=30,
        )
        try:
            await asyncio.wait_for(client.ping(), timeout=2)
        except Exception:
            await client.aclose()
            raise
        pubsub = client.pubsub()
        await pubsub.subscribe(
            config.REDIS_CHANNEL_SIGNALS,
            config.REDIS_CHANNEL_MARKET,
        )
        if self._had_live_board or config.em6_bybit_enabled():
            self.demo = False
            self.board_dirty = True
        log.info("Веб-сервер слушает сигналы и рынок")
        try:
            while not self._stopped:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if not message or message.get("type") != "message":
                    continue
                payload = _decode(message.get("data"))
                if payload is None:
                    continue
                if payload.get("type") == "paper_test":
                    if self.paper.apply(payload):
                        self.paper_dirty = True
                    continue
                if payload.get("type") == "em6_bybit":
                    if self.em6_bybit.apply(payload):
                        self.em6_bybit_dirty = True
                    self.demo = False
                    continue
                kind = self.cache.apply(payload)
                if kind == "board":
                    self.demo = False
                    self._had_live_board = True
                    self.board_dirty = True
                    self._stats_cache = None
                elif kind == "pump_scan":
                    self.demo = False
                    self.pump_scan_dirty = True
                elif kind == "pump_signals":
                    self.demo = False
                    self.pump_signals_dirty = True
                elif kind == "x2_retrace":
                    self.demo = False
                    self.x2_retrace_dirty = True
                elif kind == "pump_strategy":
                    self.demo = False
                    self.pump_strategy_dirty = True
                elif kind == "vacuum_lh":
                    self.demo = False
                    self.vacuum_lh_dirty = True
                elif kind == "pump_lab":
                    self.demo = False
                    self.pump_lab_dirty = True
                elif kind == "market":
                    self.market_dirty = True
        finally:
            await pubsub.unsubscribe(
                config.REDIS_CHANNEL_SIGNALS,
                config.REDIS_CHANNEL_MARKET,
            )
            await pubsub.aclose()
            close = getattr(client, "aclose", None)
            if close is not None:
                await close()

    async def _flush_loop(self) -> None:
        tick = 1 / max(config.WS_MAX_HZ, 1)
        em6_gap = 1.0 / max(config.WS_EM6_PUSH_HZ, 1)
        ticker_gap = config.TICKER_BATCH_INTERVAL_MS / 1000
        last_ticker = 0.0
        while not self._stopped:
            await asyncio.sleep(tick)
            now = time.monotonic()
            paper = self.paper.view() if self.paper_dirty else None
            em6_dirty = self.em6_bybit_dirty
            pump_signals_push = self.pump_signals_dirty
            em6_tick = bool(self.clients) and now - self._last_em6_push >= em6_gap
            self.board_dirty = False
            self.pump_scan_dirty = False
            self.pump_signals_dirty = False
            self.x2_retrace_dirty = False
            self.pump_strategy_dirty = False
            self.vacuum_lh_dirty = False
            self.pump_lab_dirty = False
            self.market_dirty = False
            self.paper_dirty = False
            self.em6_bybit_dirty = False
            em6_payload: dict[str, Any] | None = None
            if em6_dirty or em6_tick:
                cache = self.em6_bybit.view()
                if cache:
                    em6_payload = copy.deepcopy(cache)
                    need_open_refresh = em6_dirty or (
                        now - self._last_em6_open_refresh
                        >= _EM6_WS_OPEN_REFRESH_MIN_SEC
                    )
                    if need_open_refresh:
                        self._last_em6_open_refresh = now
                        em6_payload = await asyncio.to_thread(
                            refresh_open_financials_snapshot, em6_payload
                        )
                        self._em6_open_overlay = _em6_capture_open_overlay(em6_payload)
                        _em6_apply_sticky_financials(
                            em6_payload, self._em6_sticky_fin, refreshed=True
                        )
                    else:
                        _em6_apply_open_overlay(em6_payload, self._em6_open_overlay)
                        _em6_apply_sticky_financials(
                            em6_payload, self._em6_sticky_fin, refreshed=False
                        )
                else:
                    em6_payload = await asyncio.to_thread(
                        snapshot_for_ui, None, force_refresh=True
                    )
                self._last_em6_push = now
            pump_sig = (
                self.cache.view_pump_signals_board() if pump_signals_push else None
            )
            for client in list(self.clients):
                try:
                    if paper is not None:
                        await client.websocket.send_json({"type": "paper_test", "data": paper})
                    if em6_payload is not None:
                        await client.websocket.send_json(
                            {"type": "em6_bybit", "data": em6_payload}
                        )
                    if pump_sig is not None:
                        await client.websocket.send_json(
                            {"type": "pump_signals", "data": pump_sig}
                        )
                except Exception:
                    self.clients.discard(client)


def _first_symbol(columns: list[dict[str, Any]]) -> str | None:
    for column in columns:
        for signal in column.get("signals") or []:
            if signal.get("symbol"):
                return str(signal["symbol"])
    return None


def _decode(raw: object) -> dict[str, Any] | None:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    if not isinstance(raw, str):
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None
