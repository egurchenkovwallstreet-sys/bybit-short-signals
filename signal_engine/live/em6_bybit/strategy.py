"""EMA6 Bybit Demo: вход NW Envelope 1h (или legacy EMA60 stretch)."""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import config
from signal_engine.live.em6_bybit.broker import Em6BybitBroker, stop_command_ok
from signal_engine.live.em6_bybit.history import (
    attach_wallet_equity_day_baseline,
    closed_stats_source_from_rows,
    ensure_period_unreal_snapshots,
    load_closed_for_dashboard,
    performance_periods,
    resolve_stats_since_ms,
    resolve_wallet_baseline_usd,
    closed_rows_breakdown,
    filter_nb1_closed_for_stats,
    summary_from_closed,
)
from signal_engine.live.em6_bybit.grid_entry import (
    entry_price_ok,
    CandidateWatch,
    band_lo,
    build_grid_levels,
    pick_top_candidates,
    stretch_at_price,
    stretch_column_label,
)
from signal_engine.live.em6_bybit.nw_watch import NwCandidateWatch
from signal_engine.live.em6_bybit.em6_scan_schedule import (
    entry_scan_slot_key,
    entry_arrow_bar_open_ms,
    nb2_entry_arrow_bar_open_ms,
    nb3_entry_arrow_bar_open_ms,
    smoother_entry_m5_bar_open_ms,
    smoother_entry_scans_due,
    smoother_entry_scan_due,
)
from signal_engine.live.em6_bybit.nb3_entry import (
    Nb3QueueState,
    fetch_nb3_stoch_bars,
    nb3_entry_candidates,
    nb3_entry_snapshot,
    scan_nb3_arrow_entries,
    update_nb3_queue_state,
)
from signal_engine.live.em6_bybit.nb2_entry import (
    nb2_entry_snapshot,
    nv2_pretender_queue,
    scan_nv2_nw_entries,
)
from signal_engine.live.em6_bybit.nb2_stats import (
    filter_nb2_closed_for_stats,
    nb2_summary_stats,
    resolve_nb2_stats_since_ms,
)
from signal_engine.live.em6_bybit.nb2_store import Nb2Store
from signal_engine.live.em6_bybit.nb3_store import Nb3Store
from signal_engine.live.em6_bybit.nb1_line_runtime import (
    Nb1LineId,
    ORDER_PREFIX,
    nb1_line_bundle,
)
from signal_engine.live.em6_bybit.h1_ema200_reclaim_watch import (
    scan_h1_ema200_reclaim_universe,
)
from signal_engine.live.em6_bybit.m15_amplitude_monitor import (
    scan_m15_amplitude_universe,
)
from signal_engine.live.em6_bybit.m15_volume_stair_watch import (
    scan_m15_volume_stair_universe,
)
from signal_engine.live.em6_bybit.nb1_board_snapshot import (
    build_nb1_like_candidate_panels,
)
from signal_engine.live.em6_bybit.rest_nw_universe import (
    StochWatchCandidate,
    scan_nw_arrows,
    scan_nw_signals,
    scan_stoch_entries_for_watch,
    scan_stoch_nw_universe,
    scan_stoch_watch_universe,
    top_linear_usdt_symbols,
)
from signal_engine.live.em6_bybit.unified_watch import scan_unified_watch_universe
from signal_engine.live.em6_bybit.stoch_trail import m15_stoch_cross_event
from signal_engine.live.em6_bybit.store import Em6BybitStore
from signal_engine.paper.ema60_stretch_detect import evaluate_ema60_stretch
from signal_engine.live.em6_bybit.rest_stretch import scan_top_stretches
from signal_engine.live.em6_bybit.stops import (
    em6_bybit_active_trail_roe_pct,
    em6_bybit_be_plus_stop_price,
    em6_bybit_initial_trail_roe_pct,
    em6_bybit_next_trail_milestone,
    hard_stop_price,
    chart_stop_line_price,
    excursion_roe_for_display,
    em6_bybit_stop_with_be_plus_floor,
    em6_bybit_trailing_stop_price,
    infer_trail_ladder_step,
    normalize_locked_trail_gap,
    stop_price_for_trail_gap,
    trail_roe_pct_from_trailing_distance,
)
from signal_engine.paper.position import long_roe_pct, roe_pct
from signal_engine.state import SymbolState

log = logging.getLogger(__name__)
BOARD_TYPE = "em6_bybit"
VARIANT = config.PAPER_EM6_VARIANT


@dataclass
class LiveOpen:
    id: int
    symbol: str
    side: str
    entry_price: float
    qty: float
    margin: float
    leverage: int
    stop_price: float
    best_price: float
    worst_price: float
    opened_at: int
    last_exchange_stop: float = 0.0
    last_trail_roe_pct: float = 0.0
    profit_lock_armed: bool = False
    locked_trail_gap_roe: float = 50.0
    ema60: float = 0.0
    peak_stretch: float = 0.0
    grid_levels: list[dict[str, float]] = field(default_factory=list)
    trail_ladder_step: int = 0
    stoch_trail_armed: bool = False
    stoch_last_m15_bar_ts: int = 0
    be_plus_armed: bool = False
    be_plus_stop_price: float = 0.0
    entry_order_id: str = ""
    entry_json: dict[str, Any] = field(default_factory=dict)
    trade_line: str = "nb1"  # nb1 | nb2 | nb3


@dataclass
class Em6BybitStrategy:
    store: Em6BybitStore = field(default_factory=Em6BybitStore)
    nb2_store: Nb2Store = field(default_factory=Nb2Store)
    nb3_store: Nb3Store = field(default_factory=Nb3Store)
    broker: Em6BybitBroker = field(default_factory=Em6BybitBroker)
    open_trades: dict[str, LiveOpen] = field(default_factory=dict)
    _conn: Any = None
    _recovered: bool = False
    _last_status_log_ms: int = 0
    _watch: dict[str, CandidateWatch | NwCandidateWatch] = field(default_factory=dict)
    _acted_signal_bar: dict[str, int] = field(default_factory=dict)
    _last_universe_ms: int = -1
    _last_universe_done_ms: int = -1
    _universe_scan_running: bool = False
    _entry_scan_running: bool = False
    _last_entry_done_ms: int = -1
    _last_watch_slot: str = ""
    _last_entry_slot: str = ""
    _last_entry_m5_bar_ms: int = -1
    _last_entry_arrow_bar_ms: dict[str, int] = field(default_factory=dict)
    _entry_scan_bar_ms: int = -1
    _last_nb2_entry_bar_ms: int = -1
    _nb2_last_scan_start_ms: int = 0
    _nb2_entry_scan_running: bool = False
    _last_nb3_entry_bar_ms: int = -1
    _nb3_entry_scan_running: bool = False
    _entry_scan_bar_ms_nb3: int = -1
    _nb3_entry_queue: dict[str, Nb3QueueState] = field(default_factory=dict)
    _last_entry_fill_sync_ms: dict[str, int] = field(default_factory=dict)
    _acted_signal_bar_nb2: dict[str, int] = field(default_factory=dict)
    _acted_signal_bar_nb3: dict[str, int] = field(default_factory=dict)
    _watch_nb3: dict[str, CandidateWatch | NwCandidateWatch] = field(
        default_factory=dict
    )
    _last_universe_watch_nb3: dict[str, NwCandidateWatch] = field(
        default_factory=dict
    )
    _triple_stoch_watch_nb3: dict[str, NwCandidateWatch] = field(default_factory=dict)
    _last_triple_stoch_watch_nb3: dict[str, NwCandidateWatch] = field(
        default_factory=dict
    )
    _quad_stoch_watch_nb3: dict[str, NwCandidateWatch] = field(default_factory=dict)
    _last_quad_stoch_watch_nb3: dict[str, NwCandidateWatch] = field(
        default_factory=dict
    )
    _hard_stop_reentry_until: dict[str, int] = field(default_factory=dict)
    _open_exec_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _last_universe_watch: dict[str, NwCandidateWatch] = field(default_factory=dict)
    _triple_stoch_watch: dict[str, NwCandidateWatch] = field(default_factory=dict)
    _last_triple_stoch_watch: dict[str, NwCandidateWatch] = field(
        default_factory=dict
    )
    _quad_stoch_watch: dict[str, NwCandidateWatch] = field(default_factory=dict)
    _last_quad_stoch_watch: dict[str, NwCandidateWatch] = field(
        default_factory=dict
    )
    _watch_opposite_nb1: dict[str, NwCandidateWatch] = field(default_factory=dict)
    _last_opposite_watch_nb1: dict[str, NwCandidateWatch] = field(
        default_factory=dict
    )
    _volume_stair_candidates: list[dict[str, Any]] = field(default_factory=list)
    _amplitude_expand_candidates: list[dict[str, Any]] = field(
        default_factory=list
    )
    _amplitude_contract_candidates: list[dict[str, Any]] = field(
        default_factory=list
    )
    _h1_ema200_reclaim_long: list[dict[str, Any]] = field(default_factory=list)
    _h1_ema200_reclaim_short: list[dict[str, Any]] = field(default_factory=list)
    _m30_ema200_priority_short: list[dict[str, Any]] = field(default_factory=list)
    _m30_ema200_priority_long: list[dict[str, Any]] = field(default_factory=list)
    _watch_scan_found: int = 0
    _watch_scan_universe: int = 0
    _watch_ranked: list[str] = field(default_factory=list)
    _watch_ranked_ms: int = 0
    _watch_batch_offset: int = 0
    _watch_batch_from: int = 0
    _watch_batch_to: int = 0
    _universe_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _pending_entry_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _pending_entry_arrows: list[tuple[Any, ...]] = field(default_factory=list, repr=False)
    _last_candidate_ms: int = -1
    _last_open_ms: int = -1
    _nw_m30_exit_acted_bar: dict[str, int] = field(default_factory=dict)
    _last_peak_ms: int = -1
    _last_journal_sync_ms: int = -1
    _wallet_avail: float = 0.0

    def open(self) -> None:
        if not self.broker.configured():
            log.warning("EMA6 Bybit: выключен (нет Demo API ключей или EM6_BYBIT_ENABLED=0)")
            return
        self._conn = self.store.open()
        self._recover()
        if config.em6_bybit_use_nw_smoother():
            self._restore_watch_snapshot()
            mode = "NW Smoothers 1h"
        elif config.em6_bybit_use_nw_entry():
            mode = "NW Envelope 1h"
        else:
            mode = "EMA60 stretch"
        log.info(
            "EMA6 Bybit (%s): бот активен, восстановлено позиций %s",
            mode,
            len(self.open_trades),
        )

    def _update_open_journal(self, live: LiveOpen, fields: dict[str, Any]) -> None:
        if self._conn is None:
            return
        if live.trade_line == "nb2":
            nb2_keys = {
                k: v
                for k, v in fields.items()
                if k
                in {
                    "stop_price",
                    "best_price",
                    "worst_price",
                    "max_roe",
                    "min_roe",
                    "last_exchange_stop",
                    "margin",
                    "entry_price",
                    "qty",
                    "opened_at",
                    "entry_json",
                    "entry_snapshot",
                }
            }
            if nb2_keys:
                self.nb2_store.update_open(self._conn, live.id, nb2_keys)
        elif live.trade_line == "nb3":
            nb3_keys = {
                k: v
                for k, v in fields.items()
                if k
                in {
                    "stop_price",
                    "best_price",
                    "worst_price",
                    "max_roe",
                    "min_roe",
                    "last_exchange_stop",
                    "margin",
                    "entry_price",
                    "qty",
                    "opened_at",
                    "entry_json",
                    "entry_snapshot",
                }
            }
            if nb3_keys:
                self.nb3_store.update_open(self._conn, live.id, nb3_keys)
        else:
            self.store.update_open(self._conn, live.id, fields)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _restore_watch_snapshot(self) -> None:
        if self._conn is None:
            return
        from signal_engine.live.em6_bybit.watch_persist import load_watch_snapshot

        now_ms = int(time.time() * 1000)
        watch, triple, quad = load_watch_snapshot(
            self.store, self._conn, now_ms=now_ms
        )
        if not watch and not triple and not quad:
            return
        with self._universe_lock:
            for sym, w in watch.items():
                if sym not in self.open_trades:
                    self._watch[sym] = w
            for sym, w in triple.items():
                if sym not in self.open_trades:
                    self._triple_stoch_watch[sym] = w
            for sym, w in quad.items():
                if sym not in self.open_trades:
                    self._quad_stoch_watch[sym] = w
            nb1_phases = self._nb1_watch_phases("nb1")
            self._last_universe_watch = {
                sym: w
                for sym, w in self._watch.items()
                if isinstance(w, NwCandidateWatch) and w.phase in nb1_phases
            }
            self._last_triple_stoch_watch = dict(self._triple_stoch_watch)
            self._last_quad_stoch_watch = dict(self._quad_stoch_watch)

    def _persist_watch_snapshot(self, now_ms: int) -> None:
        if self._conn is None:
            return
        from signal_engine.live.em6_bybit.watch_persist import save_watch_snapshot

        nb1_phases = self._nb1_watch_phases("nb1")
        with self._universe_lock:
            watch = {
                sym: w
                for sym, w in self._watch.items()
                if sym not in self.open_trades
                and isinstance(w, NwCandidateWatch)
                and w.phase in nb1_phases
            }
            triple = {
                sym: w
                for sym, w in self._triple_stoch_watch.items()
                if sym not in self.open_trades
            }
            quad = {
                sym: w
                for sym, w in self._quad_stoch_watch.items()
                if sym not in self.open_trades
            }
        save_watch_snapshot(
            self.store,
            self._conn,
            watch=watch,
            triple=triple,
            quad=quad,
            saved_at_ms=now_ms,
        )

    def _facts_from_exchange_pos(
        self, pos: dict[str, Any]
    ) -> tuple[float, float, int, float]:
        entry = float(pos.get("avg_price") or 0)
        qty = float(pos.get("size") or 0)
        lev = int(pos.get("leverage") or config.em6_bybit_leverage())
        im = float(pos.get("position_im") or 0)
        margin = im if im > 0 else (qty * entry / lev if lev and entry > 0 else 0.0)
        if margin > 0 and qty > 0 and entry > 0:
            eff = max(1, int(round(qty * entry / margin)))
            if abs(eff - lev) > 1:
                lev = eff
        return qty, margin, lev, entry

    def _leg_entry_anchor(self, live: LiveOpen) -> float:
        ej = live.entry_json if isinstance(live.entry_json, dict) else {}
        return float((ej or {}).get("leg_entry_price") or live.entry_price or 0)

    def _reset_live_leg_excursion(self, live: LiveOpen, entry: float) -> None:
        from signal_engine.live.em6_bybit.entry_leg import arm_leg_in_entry_json

        if entry <= 0:
            return
        live.entry_json = arm_leg_in_entry_json(live.entry_json, entry)
        live.best_price = entry
        live.worst_price = entry

    def _sync_live_from_exchange_pos(
        self, live: LiveOpen, pos: dict[str, Any] | None
    ) -> None:
        if not pos:
            return
        from signal_engine.live.em6_bybit.entry_leg import entry_leg_changed

        qty, margin, lev, entry = self._facts_from_exchange_pos(pos)
        if entry > 0 and entry_leg_changed(
            exchange_entry=entry,
            live_entry=float(live.entry_price or 0),
            leg_entry=self._leg_entry_anchor(live),
        ):
            self._reset_live_leg_excursion(live, entry)
        if entry > 0:
            live.entry_price = entry
        if qty > 0:
            live.qty = qty
        if margin > 0:
            live.margin = margin
        if lev > 0:
            live.leverage = lev

    def _stop_for_exchange_pos(self, pos: dict[str, Any]) -> float:
        side = str(pos["side"])
        qty, margin, lev, entry = self._facts_from_exchange_pos(pos)
        if config.em6_bybit_use_nw_smoother():
            return hard_stop_price(
                side,
                entry,
                margin,
                qty,
                stop_roe=config.em6_bybit_hard_stop_roe(),
                leverage=lev,
            )
        return self._compute_stop_for(side, entry, entry, margin, qty)

    def _heal_orphan_bot_position(self, sym: str, pos: dict[str, Any]) -> bool:
        """Позиция на бирже от e6b-/e6b2-, но журнал не записался (часто — таймаут SL)."""
        if self._conn is None:
            return False
        ex_ms = int(pos.get("open_time_ms") or int(time.time() * 1000))
        link = self.broker.find_latest_e6b_entry_link(
            sym, center_ms=ex_ms + 60_000, window_ms=30 * 60_000
        )
        if not self._is_bot_open_order(link):
            return False
        if link.startswith("e6b2-"):
            trade_line = "nb2"
        elif link.startswith("e6b3-"):
            trade_line = "nb3"
        else:
            trade_line = "nb1"
        if trade_line == "nb2":
            if self.nb2_store.open_by_symbol(self._conn, sym):
                return False
        elif trade_line == "nb3":
            if self.nb3_store.open_by_symbol(self._conn, sym):
                return False
        elif self.store.open_by_symbol(self._conn, sym):
            return False
        side = str(pos["side"])
        entry = float(pos["avg_price"] or pos.get("avgPrice") or 0)
        qty = float(pos["size"] or 0)
        if entry <= 0 or qty <= 0:
            return False
        _, margin, lev, _ = self._facts_from_exchange_pos(pos)
        stop = self._stop_for_exchange_pos(pos)
        fill_ms = self.broker.entry_fill_ms_for_link(sym, link) or ex_ms
        ej: dict[str, Any] = {
            "entry_fill_ms": fill_ms,
            "exchange_opened_ms": ex_ms,
            "strategy_line": trade_line,
            "healed_orphan": True,
            "entry_order_id": link,
        }
        if trade_line == "nb1":
            prior = self.store.entry_json_by_order_link(self._conn, link)
            if prior:
                ej.update(prior)
                ej["healed_orphan"] = True
                ej["entry_order_id"] = link
            elif config.em6_bybit_use_nw_smoother():
                from signal_engine.live.em6_bybit.nb1_entry_audit import (
                    ensure_nb1_entry_snapshot_for_journal,
                )

                try:
                    ensure_nb1_entry_snapshot_for_journal(
                        self._em6_async_http(),
                        ej,
                        symbol=sym,
                        side=side,
                        now_ms=fill_ms,
                    )
                except RuntimeError:
                    log.error(
                        "em6 bybit heal %s: mandatory entry snapshot failed (link=%s)",
                        sym,
                        link,
                    )
                    return False
            from signal_engine.live.em6_bybit.entry_snapshot import (
                journal_has_required_nb1_snapshot,
            )

            if config.em6_bybit_use_nw_smoother() and not journal_has_required_nb1_snapshot(
                ej
            ):
                log.error(
                    "em6 bybit heal %s: refuse journal row without nb1 snapshot",
                    sym,
                )
                return False
        open_row = {
            "symbol": sym,
            "side": side,
            "opened_at": fill_ms,
            "entry_price": entry,
            "qty": qty,
            "margin": margin,
            "leverage": lev,
            "stop_price": stop,
            "best_price": entry,
            "worst_price": entry,
            "max_roe": 0.0,
            "min_roe": 0.0,
            "entry_order_id": link,
            "last_exchange_stop": float(pos.get("stop_loss") or 0),
            "entry_json": ej,
        }
        if trade_line == "nb2":
            tid = self.nb2_store.insert_open(self._conn, open_row)
        elif trade_line == "nb3":
            tid = self.nb3_store.insert_open(self._conn, open_row)
        else:
            tid = self.store.insert_open(self._conn, open_row)
        live = LiveOpen(
            id=tid,
            symbol=sym,
            side=side,
            entry_price=entry,
            qty=qty,
            margin=margin,
            leverage=lev,
            stop_price=stop,
            best_price=entry,
            worst_price=entry,
            opened_at=fill_ms,
            last_exchange_stop=float(pos.get("stop_loss") or 0),
            entry_order_id=link,
            entry_json=ej,
            trade_line=trade_line,
        )
        self.open_trades[sym] = live
        self._update_live(live, None, exchange_pos=pos)
        if config.em6_bybit_use_nw_smoother():
            self._ensure_nw_hard_stop(live, pos)
        log.warning(
            "em6 bybit: healed orphan bot position %s %s link=%s",
            sym,
            side,
            link,
        )
        return True

    def _adopt_exchange_position(self, sym: str, pos: dict[str, Any]) -> None:
        if self._conn is None:
            return
        side = str(pos["side"])
        qty, margin, lev, entry = self._facts_from_exchange_pos(pos)
        stop = self._stop_for_exchange_pos(pos)
        exchange_ms = int(pos.get("open_time_ms") or 0)
        sync_ms = int(time.time() * 1000)
        oid = "exchange_sync"
        ej = {
            "exchange_opened_ms": exchange_ms,
            "journal_synced_ms": sync_ms,
        }
        tid = self.store.insert_open(
            self._conn,
            {
                "symbol": sym,
                "side": side,
                "opened_at": sync_ms,
                "entry_price": entry,
                "qty": qty,
                "margin": margin,
                "leverage": lev,
                "stop_price": stop,
                "best_price": entry,
                "worst_price": entry,
                "entry_order_id": oid,
                "entry_json": ej,
            },
        )
        live = LiveOpen(
            id=tid,
            symbol=sym,
            side=side,
            entry_price=entry,
            qty=qty,
            margin=margin,
            leverage=lev,
            stop_price=stop,
            best_price=entry,
            worst_price=entry,
            opened_at=sync_ms,
            entry_order_id=oid,
            entry_json=ej,
        )
        self.open_trades[sym] = live
        self._update_live(live, None, exchange_pos=pos)
        if config.em6_bybit_use_nw_smoother():
            self._ensure_nw_hard_stop(live, pos)
        log.info(
            "em6 bybit: journal synced from exchange %s %s qty=%s",
            sym,
            side,
            qty,
        )

    def _reconcile_exchange_positions(
        self, positions: list[dict[str, Any]] | None = None
    ) -> None:
        """На бирже открыто → в памяти бота. Закрытый журнал не читаем."""
        if self._conn is None or not self.broker.configured():
            return
        try:
            pos_list = (
                positions
                if positions is not None
                else self.broker.linear_positions()
            )
        except Exception:
            log.exception("em6 bybit: reconcile positions")
            return
        by_sym = {str(p["symbol"]): p for p in pos_list if float(p.get("size") or 0) > 0}

        if config.em6_nb2_enabled():
            for row in self.nb2_store.all_open(self._conn):
                sym = str(row["symbol"])
                if sym not in by_sym or sym in self.open_trades:
                    continue
                row_d = row if isinstance(row, dict) else dict(row)
                self._load_live(row_d)
                live = self.open_trades.get(sym)
                if live is not None:
                    self._update_live(live, None, exchange_pos=by_sym[sym])

        for row in self.store.all_open(self._conn):
            sym = str(row["symbol"])
            if sym not in by_sym:
                continue
            live = self.open_trades.get(sym)
            if live is not None and live.trade_line == "nb2":
                continue
            row_d = row if isinstance(row, dict) else dict(row)
            if sym not in self.open_trades:
                if self._reject_invalid_journal_open(sym, row_d):
                    continue
                self._load_live(row_d)
                live = self.open_trades.get(sym)
            if live is None or live.trade_line == "nb2":
                continue
            pos = by_sym[sym]
            self._update_live(live, None, exchange_pos=pos)

        if config.em6_nb3_enabled():
            for row in self.nb3_store.all_open(self._conn):
                sym = str(row["symbol"])
                if sym not in by_sym or sym in self.open_trades:
                    continue
                row_d = row if isinstance(row, dict) else dict(row)
                self._load_live(row_d)
                live = self.open_trades.get(sym)
                if live is not None:
                    self._update_live(live, None, exchange_pos=by_sym[sym])

        if config.em6_bybit_use_nw_smoother():
            for sym, live in list(self.open_trades.items()):
                pos = by_sym.get(sym)
                if pos:
                    self._ensure_nw_hard_stop(live, pos)

        for sym, pos in by_sym.items():
            if sym in self.open_trades:
                continue
            if self._heal_orphan_bot_position(sym, pos):
                continue
            if config.em6_bybit_recover_adopt_exchange():
                self._adopt_exchange_position(sym, pos)
            else:
                log.warning(
                    "em6 bybit: exchange position %s not in bot journal (adopt off)",
                    sym,
                )

    def _recover(self) -> None:
        if self._recovered or self._conn is None:
            return
        self._recovered = True
        self.open_trades.clear()
        db_open = {r["symbol"]: r for r in self.store.all_open(self._conn)}
        try:
            positions = {p["symbol"]: p for p in self.broker.linear_positions()}
        except Exception:
            log.exception("em6 bybit: recover positions")
            return

        self._reconcile_exchange_positions(list(positions.values()))

        for sym, live in list(self.open_trades.items()):
            pos = positions.get(sym)
            if pos and float(pos.get("size") or 0) > 0:
                self._last_entry_fill_sync_ms.pop(sym, None)
                self._ensure_open_fill_time(live)

        for sym, live in list(self.open_trades.items()):
            if sym not in positions or float(positions[sym].get("size") or 0) <= 0:
                row = db_open.get(sym) or self.store.open_by_symbol(self._conn, sym)
                if not row and config.em6_nb2_enabled():
                    row = self.nb2_store.open_by_symbol(self._conn, sym)
                if not row and config.em6_nb3_enabled():
                    row = self.nb3_store.open_by_symbol(self._conn, sym)
                if row:
                    row = row if isinstance(row, dict) else dict(row)
                    self._finalize_closed(
                        sym,
                        row,
                        reason="exchange_flat",
                    )

    @staticmethod
    def _parse_entry_json(row: dict[str, Any]) -> dict[str, Any]:
        raw = row.get("entry_json")
        if not raw:
            return {}
        if isinstance(raw, dict):
            return raw
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return {}

    @staticmethod
    def _trade_line_from_row(row: dict[str, Any]) -> str:
        ej = row.get("entry_json")
        if isinstance(ej, str):
            try:
                ej = json.loads(ej) if ej.strip() else {}
            except (json.JSONDecodeError, TypeError):
                ej = {}
        if isinstance(ej, dict) and str(ej.get("strategy_line") or "") in (
            "nb1",
            "nb2",
            "nb3",
        ):
            return str(ej["strategy_line"])
        oid = str(row.get("entry_order_id") or "")
        if oid.startswith("e6b2-"):
            return "nb2"
        if oid.startswith("e6b3-"):
            return "nb3"
        return "nb1"

    def _load_live(self, row: dict[str, Any]) -> None:
        sym = str(row["symbol"])
        self.open_trades[sym] = LiveOpen(
            id=int(row["id"]),
            symbol=sym,
            side=str(row["side"]),
            entry_price=float(row["entry_price"]),
            qty=float(row["qty"]),
            margin=float(row["margin"] or 0),
            leverage=int(row["leverage"]),
            stop_price=float(row["stop_price"]),
            best_price=float(row["best_price"]),
            worst_price=float(row["worst_price"]),
            opened_at=int(row["opened_at"]),
            last_exchange_stop=float(row["last_exchange_stop"] or 0),
            profit_lock_armed=bool(int(row.get("profit_lock_armed") or 0)),
            locked_trail_gap_roe=normalize_locked_trail_gap(row.get("locked_stop_roe")),
            last_trail_roe_pct=normalize_locked_trail_gap(row.get("locked_stop_roe")),
            trail_ladder_step=int(row.get("trail_ladder_step") or 0)
            or infer_trail_ladder_step(
                float(row.get("locked_stop_roe") or 0),
                float(row.get("max_roe") or 0),
            ),
            entry_order_id=str(row.get("entry_order_id") or ""),
            entry_json=self._parse_entry_json(row),
            stoch_trail_armed=bool(
                (self._parse_entry_json(row) or {}).get("stoch_trail_armed")
            ),
            stoch_last_m15_bar_ts=int(
                (self._parse_entry_json(row) or {}).get("stoch_last_m15_bar_ts") or 0
            ),
            be_plus_armed=bool(
                (self._parse_entry_json(row) or {}).get("be_plus_armed")
            ),
            be_plus_stop_price=float(
                (self._parse_entry_json(row) or {}).get("be_plus_stop_price") or 0
            ),
            trade_line=self._trade_line_from_row(row),
        )
        live = self.open_trades[sym]
        if (
            live.be_plus_armed
            and config.em6_bybit_use_nw_smoother()
            and float(row.get("max_roe") or 0) + 1e-6
            < config.em6_bybit_smoother_trail_arm_roe()
        ):
            self._clear_local_trail_state_for_be_plus_hold(live)
        self._try_relink_e6b_order(live)
        self._ensure_open_fill_time(live)

    def _entry_fee(self, entry: float, qty: float) -> float:
        return qty * entry * config.PAPER_FEE_RATE_TAKER

    def _compute_stop_for(
        self,
        side: str,
        entry: float,
        best: float,
        margin: float,
        qty: float,
        *,
        locked_trail_gap_roe: float | None = None,
        ref_price: float | None = None,
        current_roe: float | None = None,
    ) -> float:
        fee = self._entry_fee(entry, qty)
        ref = ref_price if ref_price and ref_price > 0 else best
        return em6_bybit_trailing_stop_price(
            entry,
            best,
            side=side,
            margin=margin,
            entry_fee=fee,
            locked_trail_gap_roe=locked_trail_gap_roe,
            ref_price=ref,
            current_roe=current_roe,
        )

    def _max_roe(self, live: LiveOpen) -> float:
        if live.side == "long":
            return long_roe_pct(live.entry_price, live.best_price, live.leverage)
        return roe_pct(live.entry_price, live.best_price, live.leverage)

    def _min_roe(self, live: LiveOpen) -> float:
        if live.side == "long":
            return long_roe_pct(live.entry_price, live.worst_price, live.leverage)
        return roe_pct(live.entry_price, live.worst_price, live.leverage)

    def _ref_price(self, live: LiveOpen, state: SymbolState | None) -> float:
        if state is not None and state.last_price:
            return float(state.last_price)
        return live.entry_price

    def _current_roe(self, live: LiveOpen, state: SymbolState | None) -> float:
        ref = self._ref_price(live, state)
        if live.side == "long":
            return long_roe_pct(live.entry_price, ref, live.leverage)
        return roe_pct(live.entry_price, ref, live.leverage)

    def _roe_from_upnl(self, upnl: float, margin: float) -> float:
        if margin <= 0:
            return 0.0
        return upnl / margin * 100.0

    @staticmethod
    def _margin_from_position(pos: dict[str, Any]) -> float:
        entry = float(pos.get("avg_price") or 0)
        qty = float(pos.get("size") or 0)
        lev = float(pos.get("leverage") or config.em6_bybit_leverage())
        im = float(pos.get("position_im") or 0)
        if im > 0:
            return im
        return qty * entry / lev if lev else 0.0

    def _roe_from_position(self, pos: dict[str, Any]) -> float:
        margin = self._margin_from_position(pos)
        upnl = float(pos.get("unrealised_pnl") or 0)
        return self._roe_from_upnl(upnl, margin)

    @staticmethod
    def _trail_fields_for_position(
        pos: dict[str, Any],
        *,
        max_roe: float,
        locked_trail_gap_roe: float | None = None,
    ) -> dict[str, float]:
        from signal_engine.live.em6_bybit.stops import em6_bybit_display_trail_fields

        return em6_bybit_display_trail_fields(
            pos, max_roe=max_roe, locked_trail_gap_roe=locked_trail_gap_roe
        )

    def _strategy_line_for_position(
        self,
        sym: str,
        live: LiveOpen | None,
        entry_order_id: str,
        entry_json: dict[str, Any] | None,
    ) -> str:
        if live is not None:
            return str(live.trade_line or "nb1")
        ej = entry_json or {}
        line = str(ej.get("strategy_line") or "")
        if line in ("nb1", "nb2", "nb3"):
            return line
        oid = str(entry_order_id or ej.get("entry_order_id") or "")
        if oid.startswith("e6b2-"):
            return "nb2"
        if oid.startswith("e6b3-"):
            return "nb3"
        if oid.startswith("e6b-"):
            return "nb1"
        if config.em6_nb2_enabled() and self._conn is not None:
            try:
                if self.nb2_store.open_by_symbol(self._conn, sym):
                    return "nb2"
            except Exception:
                pass
        if config.em6_nb3_enabled() and self._conn is not None:
            try:
                if self.nb3_store.open_by_symbol(self._conn, sym):
                    return "nb3"
            except Exception:
                pass
        return "nb1"

    def _open_rows_from_exchange(self, positions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for pos in positions:
            sym = str(pos["symbol"])
            live = self.open_trades.get(sym)
            entry = float(pos["avg_price"])
            mark = float(pos["mark_price"])
            qty = float(pos["size"])
            lev = float(pos.get("leverage") or config.em6_bybit_leverage())
            margin = self._margin_from_position(pos)
            pv = float(pos.get("position_value") or 0)
            notional = pv if pv > 0 else qty * mark
            upnl = float(pos.get("unrealised_pnl") or 0)
            roe = self._roe_from_upnl(upnl, margin)
            trail_dist_pre = float(pos.get("trailing_stop") or 0)
            locked_gap = (
                live.locked_trail_gap_roe
                if live and trail_dist_pre > 0
                else None
            )
            if live:
                peak, trough = excursion_roe_for_display(
                    side=pos["side"],
                    entry=entry,
                    best=live.best_price,
                    worst=live.worst_price,
                    leverage=int(lev),
                    current_roe=roe,
                )
                peak = max(peak, self._max_roe(live))
            else:
                mark_px = mark if mark > 0 else entry
                if pos["side"] == "long":
                    best_p, worst_p = max(entry, mark_px), min(entry, mark_px)
                else:
                    best_p, worst_p = min(entry, mark_px), max(entry, mark_px)
                peak, trough = excursion_roe_for_display(
                    side=pos["side"],
                    entry=entry,
                    best=best_p,
                    worst=worst_p,
                    leverage=int(lev),
                    current_roe=roe,
                )
            max_roe, min_roe = peak, trough
            trail_fields = self._trail_fields_for_position(
                pos, max_roe=max_roe, locked_trail_gap_roe=locked_gap
            )
            gap_roe = float(trail_fields["gap_roe"])
            ref_px = live.best_price if live and live.best_price > 0 else mark
            fee = self._entry_fee(entry, qty) if qty > 0 else 0.0
            ej = (live.entry_json or {}) if live else {}
            be_armed = bool(ej.get("be_plus_armed"))
            be_px = float(ej.get("be_plus_stop_price") or 0)
            trail_dist = float(pos.get("trailing_stop") or 0)
            sl_px = float(pos.get("stop_loss") or 0)
            chart_trail = chart_stop_line_price(
                pos["side"],
                entry=entry,
                mark=mark,
                margin=margin,
                qty=qty,
                gap_roe=gap_roe,
                max_roe=max_roe,
                ref_best=ref_px,
                stop_loss=sl_px,
                be_armed=be_armed,
                be_px=be_px,
                entry_fee=fee,
                trailing_active_exchange=trail_dist > 0,
            )
            trail_armed = trail_dist > 0
            from signal_engine.live.em6_bybit.stops import em6_bybit_stop_hint_text

            stop_hint = em6_bybit_stop_hint_text(
                gap_roe=gap_roe,
                max_roe=max_roe,
                trailing_active=trail_dist > 0,
                stop_loss=sl_px,
                be_armed=be_armed or (live.be_plus_armed if live else False),
                be_px=be_px,
                stoch_trail_armed=bool(
                    (live.stoch_trail_armed if live else False)
                    or ej.get("stoch_trail_armed")
                ),
            )
            if live is not None and live.ema60 > 0:
                self._refresh_live_grid(live, live.ema60, mark)
            grid = live.grid_levels if live else []
            exchange_ms = int(pos.get("open_time_ms") or 0)
            resolved_fill = self._resolve_open_fill_ms(pos, live)
            if live is not None and resolved_fill > 0:
                self._persist_open_fill_ms(live, resolved_fill, exchange_ms)
            opened_pair = self._opened_at_for_row(
                exchange_ms=exchange_ms,
                bot_ms=int(live.opened_at if live else 0),
                entry_order_id=live.entry_order_id if live else "",
                entry_fill_ms=resolved_fill,
            )
            if live is not None:
                row_entry_json = self._ensure_entry_json_meta(live)
                if resolved_fill > 0:
                    row_entry_json["entry_fill_ms"] = resolved_fill
                sb = int(row_entry_json.get("signal_bar_ts") or 0)
                if (
                    sb > 0
                    and resolved_fill > 0
                    and sb
                    < resolved_fill - config.em6_bybit_smoother_signal_max_age_ms()
                ):
                    row_entry_json.pop("signal_bar_ts", None)
                    row_entry_json.pop("entry_arrow_bar_ts", None)
            elif resolved_fill > 0:
                row_entry_json = {
                    "entry_fill_ms": resolved_fill,
                    "exchange_opened_ms": exchange_ms,
                }
            else:
                row_entry_json = {}
            row: dict[str, Any] = {
                "id": live.id if live else None,
                "symbol": sym,
                "side": pos["side"],
                "variant": "em6_bybit",
                "entry_price": entry,
                "mark_price": mark,
                "qty": qty,
                "margin": round(margin, 4),
                "leverage": int(lev),
                "notional_usd": round(notional, 2),
                "unrealised_pnl": round(upnl, 4),
                "roe_pct": round(roe, 2),
                "stop_loss": float(pos.get("stop_loss") or 0),
                "trailing_stop": float(pos.get("trailing_stop") or 0),
                "take_profit": float(pos.get("take_profit") or 0),
                "liq_price": float(pos.get("liq_price") or 0),
                "max_roe": max_roe,
                "min_roe": min_roe,
                "opened_at": opened_pair[0],
                "opened_at_exchange": opened_pair[1],
                "trail_armed": trail_armed,
                "stop_hint": stop_hint,
                "chart_trail_price": round(chart_trail, 8),
                "source": "bybit",
                "ema60": live.ema60 if live else 0.0,
                "grid_levels": grid,
                "entry_json": row_entry_json,
                "entry_order_id": live.entry_order_id if live else "",
                "nw_out": (live.entry_json or {}).get("nw_out") if live else None,
                "nw_upper": (live.entry_json or {}).get("nw_upper") if live else None,
                "nw_lower": (live.entry_json or {}).get("nw_lower") if live else None,
                "nw_cross": (live.entry_json or {}).get("cross") if live else None,
                "signal_bar_ts": int(row_entry_json.get("signal_bar_ts") or 0)
                if live
                else 0,
                "adopted": bool(
                    live
                    and not self._is_bot_managed_open(
                        live.entry_order_id,
                        bot_opened_ms=live.opened_at,
                        exchange_opened_ms=int(pos.get("open_time_ms") or 0),
                    )
                ),
                "strategy_line": self._strategy_line_for_position(
                    sym, live, live.entry_order_id if live else "", row_entry_json
                ),
                **trail_fields,
            }
            rows.append(row)
        rows.sort(key=lambda r: int(r.get("opened_at") or 0), reverse=True)
        return rows

    @staticmethod
    def _is_bot_open_order(order_id: str | None) -> bool:
        oid = str(order_id or "")
        return oid.startswith(("e6b-", "e6b2-", "e6b3-"))

    @staticmethod
    def _is_bot_managed_open(
        entry_order_id: str | None,
        *,
        bot_opened_ms: int = 0,
        exchange_opened_ms: int = 0,
    ) -> bool:
        """Управляем только входы бота (e6b- / e6b2-…), не чужие позиции с биржи."""
        oid = str(entry_order_id or "")
        return oid.startswith(("e6b-", "e6b2-", "e6b3-"))

    @staticmethod
    def _is_rule_based_journal_open(row: dict[str, Any]) -> bool:
        oid = str(row.get("entry_order_id") or "")
        if not oid.startswith("e6b-"):
            return False
        if config.em6_bybit_use_nw_smoother():
            ej = Em6BybitStrategy._parse_entry_json(row)
            if int(ej.get("signal_bar_ts") or 0) <= 0:
                return False
        return True

    def _symbol_open_on_exchange(self, sym: str) -> bool:
        if not self.broker.configured():
            return False
        try:
            pos = self.broker.position_by_symbol(sym)
            return bool(pos and float(pos.get("size") or 0) > 0)
        except Exception:
            return False

    def _reject_invalid_journal_open(self, sym: str, row: dict[str, Any]) -> bool:
        """Снять из журнала только если позиции на бирже уже нет."""
        if self._is_rule_based_journal_open(row):
            return False
        if self._symbol_open_on_exchange(sym):
            return False
        log.warning(
            "em6 bybit: invalid journal open %s order_id=%s — closing journal row",
            sym,
            row.get("entry_order_id"),
        )
        self._finalize_closed(sym, row, reason="invalid_journal")
        return True

    def _try_relink_e6b_order(self, live: LiveOpen) -> None:
        oid = str(live.entry_order_id or "")
        if oid.startswith(("e6b-", "e6b2-", "e6b3-")):
            return
        if self._conn is None:
            return
        center = int(live.opened_at or 0)
        ej = dict(live.entry_json or {})
        if center <= 0:
            center = int(ej.get("journal_synced_ms") or 0)
        link = self.broker.find_latest_e6b_entry_link(
            live.symbol, center_ms=center or int(time.time() * 1000)
        )
        if not link:
            return
        fill = (
            self.broker.entry_fill_ms_for_link(
                live.symbol, link, lookback_ms=7 * 86_400_000
            )
            or center
        )
        live.entry_order_id = link
        ej["entry_fill_ms"] = int(fill)
        ej["relinked_from"] = "exchange_sync"
        live.entry_json = ej
        if fill > 0:
            live.opened_at = int(fill)
        self._update_open_journal(
            live,
            {
                "entry_order_id": link,
                "opened_at": live.opened_at,
                "entry_json": ej,
            },
        )
        log.info(
            "em6 bybit %s: journal relinked %s → %s fill_ms=%s",
            live.symbol,
            "exchange_sync",
            link,
            fill,
        )

    def _skip_stale_candidate_view(self, view: dict[str, Any]) -> bool:
        """Не показывать претендента по уже отработанному signal_bar или при открытой позиции."""
        sym = str(view.get("symbol") or "")
        if sym in self.open_trades:
            return True
        sb = int(view.get("signal_bar_ts") or 0)
        if sb > 0 and self._acted_signal_bar.get(sym) == sb:
            return True
        return False

    def _ensure_entry_json_meta(self, live: LiveOpen) -> dict[str, Any]:
        ej = dict(live.entry_json or {})
        if self._is_bot_managed_open(
            live.entry_order_id, bot_opened_ms=live.opened_at
        ) and not ej.get("entry_mode"):
            ej["entry_mode"] = config.EM6_BYBIT_ENTRY_MODE
        return ej

    def _patch_entry_json(self, live: LiveOpen, patch: dict[str, Any]) -> None:
        base = self._ensure_entry_json_meta(live)
        live.entry_json = {**base, **patch}
        self._update_open_journal(live, {"entry_json": live.entry_json})

    def _sync_live_entry_link_from_exchange(self, live: LiveOpen) -> None:
        if self._conn is None or not self.broker.configured():
            return
        now_ms = int(time.time() * 1000)
        last_sync = self._last_entry_fill_sync_ms.get(live.symbol, 0)
        if now_ms - last_sync < 30_000:
            return
        self._last_entry_fill_sync_ms[live.symbol] = now_ms
        recent = self.broker.find_latest_e6b_entry_link(
            live.symbol, center_ms=now_ms, window_ms=5 * 86_400_000
        )
        if not recent:
            return
        oid = str(live.entry_order_id or "")
        recent_fill = self.broker.entry_fill_ms_for_link(
            live.symbol, recent, lookback_ms=7 * 86_400_000
        )
        if recent_fill <= 0:
            return
        journal_fill = int(
            (live.entry_json or {}).get("entry_fill_ms") or live.opened_at or 0
        )
        if oid == recent and journal_fill >= recent_fill:
            return
        if recent_fill >= journal_fill or not oid.startswith(
            ("e6b-", "e6b2-", "e6b3-")
        ):
            live.entry_order_id = recent
            ej = dict(live.entry_json or {})
            ej["entry_fill_ms"] = recent_fill
            ej["entry_link_synced_ms"] = now_ms
            live.opened_at = recent_fill
            live.entry_json = ej
            self._update_open_journal(
                live,
                {
                    "entry_order_id": recent,
                    "opened_at": recent_fill,
                    "entry_json": ej,
                },
            )

    def _resolve_open_fill_ms(
        self, pos: dict[str, Any], live: LiveOpen | None
    ) -> int:
        from signal_engine.live.em6_bybit.entry_time import pick_open_entry_fill_ms

        if live is not None:
            self._sync_live_entry_link_from_exchange(live)

        ej = dict((live.entry_json or {}) if live else {})
        journal_fill = int(ej.get("entry_fill_ms") or (live.opened_at if live else 0) or 0)
        sym = str(pos.get("symbol") or (live.symbol if live else ""))
        side = str(pos.get("side") or (live.side if live else ""))
        avg = float(pos.get("avg_price") or (live.entry_price if live else 0))
        size = float(pos.get("size") or (live.qty if live else 0))
        ex_created = int(pos.get("open_time_ms") or 0)
        link = str(live.entry_order_id or "") if live else ""
        link_fill = 0
        if link.startswith(("e6b-", "e6b2-", "e6b3-")):
            link_fill = self.broker.entry_fill_ms_for_link(
                sym, link, lookback_ms=7 * 86_400_000
            )
        lookback = 5 * 86_400_000
        exchange_fill = max(
            self.broker.entry_fill_ms_for_open_position(
                sym, side, avg, size, lookback_ms=lookback
            ),
            self.broker.latest_bot_entry_fill_ms(sym, side, lookback_ms=lookback),
            self.broker.latest_side_entry_fill_ms(sym, side, lookback_ms=lookback),
        )
        bot_managed = bool(
            live
            and self._is_bot_managed_open(
                link,
                bot_opened_ms=int(live.opened_at or 0),
                exchange_opened_ms=ex_created,
            )
        )
        return pick_open_entry_fill_ms(
            journal_fill_ms=journal_fill,
            link_fill_ms=link_fill,
            exchange_fill_ms=exchange_fill,
            exchange_created_ms=ex_created,
            bot_managed=bot_managed,
        )

    def _persist_open_fill_ms(
        self, live: LiveOpen, fill_ms: int, exchange_ms: int
    ) -> None:
        if self._conn is None or fill_ms <= 0:
            return
        ej = dict(live.entry_json or {})
        prev = int(ej.get("entry_fill_ms") or live.opened_at or 0)
        if prev == fill_ms and int(live.opened_at or 0) == fill_ms:
            return
        new_leg = prev > 0 and fill_ms > prev + 60_000
        ej["entry_fill_ms"] = fill_ms
        ej.setdefault("exchange_opened_ms", int(exchange_ms or 0))
        if prev > 0 and fill_ms > prev:
            sb = int(ej.get("signal_bar_ts") or 0)
            lag = config.em6_bybit_smoother_signal_max_age_ms()
            if sb > 0 and sb < fill_ms - lag:
                ej.pop("signal_bar_ts", None)
        live.opened_at = fill_ms
        live.entry_json = ej
        patch: dict[str, Any] = {"opened_at": fill_ms, "entry_json": ej}
        if new_leg:
            ep = float(live.entry_price or 0)
            if ep > 0:
                live.best_price = ep
                live.worst_price = ep
            patch.update(
                {
                    "best_price": live.best_price,
                    "worst_price": live.worst_price,
                    "max_roe": 0.0,
                    "min_roe": 0.0,
                    "entry_price": live.entry_price,
                }
            )
        self._update_open_journal(live, patch)

    def _ensure_open_fill_time(self, live: LiveOpen) -> None:
        """Сверить entry_fill_ms с биржей (последний вход), обновить журнал если свежее."""
        if self._conn is None:
            return
        pos = self.broker.position_by_symbol(live.symbol)
        if not pos:
            return
        fill = self._resolve_open_fill_ms(pos, live)
        if fill <= 0:
            return
        self._persist_open_fill_ms(
            live, fill, int(pos.get("open_time_ms") or 0)
        )

    @staticmethod
    def _opened_at_for_row(
        *,
        exchange_ms: int,
        bot_ms: int,
        entry_order_id: str,
        entry_fill_ms: int = 0,
    ) -> tuple[int, int]:
        """Своё время входа сделки; opened_at_exchange — справочно createdTime."""
        ex = int(exchange_ms or 0)
        fill = int(entry_fill_ms or 0)
        bot = int(bot_ms or 0)
        display = fill or bot or ex
        return display, ex

    def _repair_adopted_timestamps(self, live: LiveOpen, pos: dict[str, Any]) -> None:
        if self._conn is None:
            return
        oid = str(live.entry_order_id or "")
        if oid.startswith("e6b-"):
            return
        ex = int(pos.get("open_time_ms") or 0)
        bot = int(live.opened_at or 0)
        if ex <= 0 or bot <= 0:
            return
        if abs(bot - ex) > 120_000 and oid not in ("exchange_sync", "recovered", ""):
            return
        if oid not in ("exchange_sync", "recovered") and abs(bot - ex) <= 120_000:
            return
        ej = dict(live.entry_json or {})
        ej.setdefault("exchange_opened_ms", ex)
        sync_ms = int(ej.get("journal_synced_ms") or 0)
        if sync_ms <= 0 or abs(sync_ms - ex) < 120_000:
            sync_ms = int(time.time() * 1000)
            ej["journal_synced_ms"] = sync_ms
        if bot == ex or abs(bot - ex) < 120_000:
            live.opened_at = sync_ms
            live.entry_json = ej
            self.store.update_open(
                self._conn,
                live.id,
                {"opened_at": sync_ms, "entry_json": ej},
            )

    def _be_plus_floor_price(
        self,
        live: LiveOpen,
        *,
        max_roe: float | None = None,
        net_roe: float | None = None,
    ) -> float:
        fee = self._entry_fee(live.entry_price, live.qty)
        mr = max_roe if max_roe is not None else self._max_roe(live)
        target = net_roe
        if target is None:
            target = config.em6_bybit_profit_lock_net_roe_for_peak(mr)
        if target is None:
            target = config.em6_bybit_be_plus_net_roe()
        return em6_bybit_be_plus_stop_price(
            live.side,
            live.entry_price,
            live.margin,
            qty=live.qty,
            leverage=live.leverage,
            entry_fee=fee,
            net_roe=target,
        )

    @staticmethod
    def _nw_in_be_plus_hold_zone(live: LiveOpen, max_roe: float) -> bool:
        """После BE+ и до порога трейла: только фикс. SL +2% net, без биржевого trailing."""
        if not config.em6_bybit_use_nw_smoother():
            return False
        if not live.be_plus_armed:
            return False
        return max_roe + 1e-6 < config.em6_bybit_smoother_trail_arm_roe()

    def _infer_journal_exit_reason(self, live: LiveOpen | None, row: dict[str, Any]) -> str:
        """Причина закрытия для журнала (NW smoother), без дефолтного trailing_stop."""
        if not config.em6_bybit_use_nw_smoother():
            return "trailing_stop"
        side = str(live.side if live else row.get("side") or "")
        max_roe = float(
            self._max_roe(live) if live else row.get("max_roe") or 0.0
        )
        trail_arm = config.em6_bybit_smoother_trail_arm_roe()
        be_plus = bool(live.be_plus_armed) if live else False
        if not be_plus:
            ej_raw = (live.entry_json if live else None) or row.get("entry_json")
            if isinstance(ej_raw, dict):
                be_plus = bool(ej_raw.get("be_plus_armed"))
            elif isinstance(ej_raw, str) and ej_raw:
                try:
                    import json

                    be_plus = bool(json.loads(ej_raw).get("be_plus_armed"))
                except json.JSONDecodeError:
                    pass
        if max_roe + 1e-6 >= trail_arm:
            return "trailing_stop"
        first_lock = config.em6_bybit_profit_lock_first_arm_roe()
        if be_plus and max_roe + 1e-6 >= first_lock:
            return "be_plus_sl"
        return "initial_stop"

    def _exchange_sl_weaker_than_be_plus_floor(
        self,
        live: LiveOpen,
        ex_sl: float,
        floor: float,
        tol: float,
    ) -> bool:
        if ex_sl <= 0:
            return True
        if live.side == "long" and floor > live.entry_price:
            return ex_sl < floor - tol
        if live.side == "short" and floor < live.entry_price:
            return ex_sl > floor + tol
        return abs(ex_sl - floor) > tol

    def _clear_local_trail_state_for_be_plus_hold(self, live: LiveOpen) -> None:
        live.profit_lock_armed = False
        live.locked_trail_gap_roe = 0.0
        live.last_trail_roe_pct = 0.0
        live.stoch_trail_armed = False
        live.trail_ladder_step = 0
        self._patch_entry_json(
            live,
            {
                "nw_exit_stoch_trail_set": False,
                "nw_exit_trail_15_set": False,
            },
        )

    def _exchange_trailing_active(self, exchange_pos: dict[str, Any] | None) -> bool:
        return float((exchange_pos or {}).get("trailing_stop") or 0) > 0

    def _clear_stale_trail_state_if_needed(
        self, live: LiveOpen, exchange_pos: dict[str, Any] | None, *, max_roe: float
    ) -> None:
        """Журнал «трейл стоит», а на бирже trailing=0 — сброс, чтобы снова выставить 15%."""
        if self._exchange_trailing_active(exchange_pos):
            return
        min_arm = (
            config.em6_bybit_smoother_trail_arm_roe()
            if config.em6_bybit_use_nw_smoother()
            else config.em6_bybit_trail_be_arm_roe()
        )
        if max_roe + 1e-6 < min_arm:
            return
        ej = self._parse_entry_json({"entry_json": live.entry_json})
        stale = (
            live.trail_ladder_step >= 1
            or ej.get("nw_exit_stoch_trail_set")
            or ej.get("nw_exit_trail_15_set")
            or ej.get("nw_exit_trail_set")
        )
        if not stale:
            return
        live.trail_ladder_step = 0
        live.profit_lock_armed = False
        live.locked_trail_gap_roe = 0.0
        live.last_trail_roe_pct = 0.0
        live.stoch_trail_armed = False
        self._patch_entry_json(
            live,
            {"nw_exit_stoch_trail_set": False, "nw_exit_trail_15_set": False},
        )
        try:
            self.store.update_open(
                self._conn,
                live.id,
                {
                    "profit_lock_armed": 0,
                    "locked_stop_roe": 0.0,
                    "trail_ladder_step": 0,
                    "entry_json": live.entry_json,
                },
            )
            log.warning(
                "em6 bybit %s: stale trail flags — биржа trailing=0, max ROE %.2f%%, re-arm 15%%",
                live.symbol,
                max_roe,
            )
        except Exception:
            log.exception("em6 bybit stale trail reset %s", live.symbol)

    def _stop_until_exchange_confirmed(
        self, symbol: str, label: str, send: Any
    ) -> dict[str, Any]:
        """Один проход set SL/трейл (лимит раундов в broker); при неудаче — следующий tick_open."""
        resp = send()
        if not stop_command_ok(resp):
            log.warning(
                "em6 bybit %s %s — биржа не подтвердила, повтор на след. тике: %s",
                symbol,
                label,
                resp.get("position_confirm"),
            )
        return resp

    def _set_exchange_trailing(
        self,
        live: LiveOpen,
        ref_price: float,
        trail_gap: float,
        *,
        max_roe: float | None = None,
        max_rounds: int | None = None,
    ) -> dict[str, Any]:
        mr = float(max_roe if max_roe is not None else self._max_roe(live))
        if self._nw_in_be_plus_hold_zone(live, mr):
            floor = live.be_plus_stop_price or self._be_plus_floor_price(
                live, max_roe=mr
            )
            log.warning(
                "em6 bybit %s: block trail %.0f%% in BE+ hold (max %.2f%%) → fixed SL",
                live.symbol,
                trail_gap,
                mr,
            )
            return self.broker.set_stop_loss(
                live.symbol,
                floor,
                side=live.side,
                ref_price=ref_price,
                entry_price=live.entry_price,
                max_rounds=max_rounds,
            )
        floor = live.be_plus_stop_price if live.be_plus_armed else None
        return self.broker.set_trailing_stop_roe(
            live.symbol,
            ref_price=ref_price,
            side=live.side,
            trail_roe_pct=trail_gap,
            floor_stop_price=floor,
            floor_entry_price=live.entry_price if floor else None,
            max_rounds=max_rounds,
        )

    def _rearm_exchange_hard_stop(
        self,
        live: LiveOpen,
        exchange_pos: dict[str, Any] | None,
        *,
        ref_price: float,
    ) -> None:
        """После сбоя BE+/trading-stop — снова loss SL по hard −ROE на бирже."""
        if not config.em6_bybit_use_nw_smoother():
            return
        hard = self._nw_hard_stop_price(live)
        ref = ref_price
        if ref <= 0 and exchange_pos:
            ref = float(exchange_pos.get("mark_price") or live.entry_price)
        if ref <= 0:
            ref = float(live.entry_price)
        try:
            resp = self._stop_until_exchange_confirmed(
                live.symbol,
                "hard SL rearm",
                lambda: self.broker.set_stop_loss(
                    live.symbol,
                    hard,
                    side=live.side,
                    ref_price=ref,
                    entry_price=live.entry_price,
                ),
            )
            if stop_command_ok(resp):
                live.stop_price = hard
                live.last_exchange_stop = hard
                self.store.update_open(
                    self._conn,
                    live.id,
                    {
                        "stop_price": hard,
                        "last_exchange_stop": hard,
                        "entry_json": live.entry_json,
                    },
                )
        except Exception:
            log.exception("em6 bybit hard rearm %s", live.symbol)

    def _set_nw_be_plus_on_exchange(
        self, live: LiveOpen, floor: float, *, ref_price: float
    ) -> dict[str, Any]:
        """NW BE+: SL на пол +10% net (long и short); без take profit."""
        ref = ref_price if ref_price > 0 else float(live.entry_price)
        return self._stop_until_exchange_confirmed(
            live.symbol,
            "BE+ SL",
            lambda: self.broker.set_stop_loss(
                live.symbol,
                floor,
                side=live.side,
                ref_price=ref,
                entry_price=live.entry_price,
                clear_take_profit=True,
            ),
        )

    def _maybe_be_plus_arm(
        self,
        live: LiveOpen,
        state: SymbolState | None,
        *,
        ref_price: float,
        max_roe: float,
        exchange_pos: dict[str, Any] | None = None,
    ) -> None:
        """По пику ROE: жёсткий SL +3% / +10% net (NW) или trail+пол (legacy)."""
        first_arm = config.em6_bybit_profit_lock_first_arm_roe()
        if max_roe + 1e-6 < first_arm:
            return
        target_net = config.em6_bybit_profit_lock_net_roe_for_peak(max_roe)
        if target_net is None:
            return
        ref = ref_price if ref_price > 0 else self._ref_price(live, state)
        if ref <= 0:
            return
        floor = self._be_plus_floor_price(live, max_roe=max_roe, net_roe=target_net)
        if live.be_plus_armed and live.be_plus_stop_price > 0:
            tol = max(live.entry_price * 1e-8, 1e-12)
            if live.side == "long":
                if floor <= live.be_plus_stop_price + tol:
                    return
            elif floor >= live.be_plus_stop_price - tol:
                return
        try:
            if config.em6_bybit_use_nw_smoother():
                resp = self._set_nw_be_plus_on_exchange(live, floor, ref_price=ref)
                new_stop = floor
            else:
                gap = (
                    live.locked_trail_gap_roe
                    if live.locked_trail_gap_roe > 0
                    else em6_bybit_initial_trail_roe_pct()
                )
                resp = self._stop_until_exchange_confirmed(
                    live.symbol,
                    "BE+ trail",
                    lambda: self._set_exchange_trailing(live, ref, gap),
                )
                fee = self._entry_fee(live.entry_price, live.qty)
                trail_hint = stop_price_for_trail_gap(
                    live.side,
                    live.entry_price,
                    ref,
                    live.margin,
                    gap,
                    entry_fee=fee,
                )
                new_stop = em6_bybit_stop_with_be_plus_floor(
                    live.side, trail_hint, floor
                )
            if not stop_command_ok(resp):
                self._rearm_exchange_hard_stop(
                    live, exchange_pos, ref_price=ref
                )
                return
            live.be_plus_armed = True
            live.be_plus_stop_price = floor
            if config.em6_bybit_use_nw_smoother():
                self._clear_local_trail_state_for_be_plus_hold(live)
                live.stop_price = new_stop
                live.last_exchange_stop = new_stop
            else:
                live.stop_price = new_stop
                live.last_exchange_stop = live.stop_price
            upd: dict[str, Any] = {
                "stop_price": live.stop_price,
                "last_exchange_stop": live.last_exchange_stop,
                "max_roe": max_roe,
            }
            if config.em6_bybit_use_nw_smoother():
                upd["profit_lock_armed"] = 0
                upd["locked_stop_roe"] = 0.0
            self.store.update_open(
                self._conn,
                live.id,
                upd,
            )
            self._patch_entry_json(
                live,
                {
                    "be_plus_armed": True,
                    "be_plus_stop_price": floor,
                    "be_plus_net_roe": target_net,
                },
            )
            log.info(
                "em6 bybit %s: profit-lock max ROE %.2f%% → SL нетто +%.1f%% (%.8g)",
                live.symbol,
                max_roe,
                target_net,
                floor,
            )
        except Exception:
            log.exception("em6 bybit be+ %s", live.symbol)
            self._rearm_exchange_hard_stop(
                live, exchange_pos, ref_price=ref
            )

    def _enforce_be_plus_exchange_stop(
        self,
        live: LiveOpen,
        *,
        exchange_pos: dict[str, Any] | None,
        ref_price: float,
        max_roe: float,
    ) -> None:
        """Между BE+ (+12%) и трейлом (+25%): на бирже только фикс. SL +2% net."""
        if not config.em6_bybit_use_nw_smoother():
            return
        if not live.be_plus_armed or live.be_plus_stop_price <= 0:
            return
        if max_roe + 1e-6 >= config.em6_bybit_smoother_trail_arm_roe():
            return
        pos = exchange_pos or {}
        ex_sl = float(pos.get("stop_loss") or 0)
        ex_tr = float(pos.get("trailing_stop") or 0)
        floor = float(live.be_plus_stop_price)
        new_floor = self._be_plus_floor_price(live, max_roe=max_roe)
        if live.side == "long":
            floor = max(floor, new_floor)
        else:
            floor = min(floor, new_floor)
        if abs(floor - live.be_plus_stop_price) > max(live.entry_price * 1e-8, 1e-12):
            live.be_plus_stop_price = floor
            lock_net = config.em6_bybit_profit_lock_net_roe_for_peak(max_roe)
            self._patch_entry_json(
                live,
                {
                    "be_plus_stop_price": floor,
                    "be_plus_net_roe": lock_net or config.em6_bybit_be_plus_net_roe(),
                },
            )
        entry = float(live.entry_price)
        ref = ref_price if ref_price > 0 else float(pos.get("mark_price") or entry)
        tol = max(entry * 0.00015, 1e-8)
        ex_tp = float(pos.get("take_profit") or 0)
        needs = (
            ex_tr > 0
            or ex_tp > 0
            or live.profit_lock_armed
            or (live.locked_trail_gap_roe or 0) > 0.05
            or live.stoch_trail_armed
            or self._exchange_sl_weaker_than_be_plus_floor(live, ex_sl, floor, tol)
        )
        if not needs:
            return
        try:
            resp = self._set_nw_be_plus_on_exchange(live, floor, ref_price=ref)
            if not stop_command_ok(resp):
                self._rearm_exchange_hard_stop(
                    live, exchange_pos, ref_price=ref
                )
                return
            live.stop_price = floor
            live.last_exchange_stop = floor
            self._clear_local_trail_state_for_be_plus_hold(live)
            self.store.update_open(
                self._conn,
                live.id,
                {
                    "stop_price": floor,
                    "last_exchange_stop": floor,
                    "locked_stop_roe": 0.0,
                    "profit_lock_armed": 0,
                },
            )
        except Exception:
            log.exception("em6 bybit be+ hold %s", live.symbol)
            self._rearm_exchange_hard_stop(
                live, exchange_pos, ref_price=ref
            )

    def _maybe_stoch_trail_tighten(
        self,
        live: LiveOpen,
        state: SymbolState | None,
        *,
        ref_price: float,
        max_roe: float,
        now_ms: int,
    ) -> None:
        """M15 stoch trail (не NB1 NW smoother — выход по M30 flip + стопы)."""
        if config.em6_bybit_use_nw_smoother():
            return
        if self._nw_in_be_plus_hold_zone(live, max_roe):
            return
        ej = self._parse_entry_json({"entry_json": live.entry_json})
        if ej.get("nw_exit_stoch_trail_set"):
            return
        target_gap = config.em6_bybit_stoch_trail_dist_roe()
        if live.locked_trail_gap_roe > 0 and live.locked_trail_gap_roe <= target_gap + 0.05:
            return
        msg = self.broker.fetch_kline_envelope(live.symbol, "15", limit=80)
        if not msg:
            return
        candles = (msg.get("data") or {}).get("candles") or []
        ok, meta = m15_stoch_cross_event(candles, live.side, now_ms=now_ms)
        bar_ts = int(meta.get("stoch_m15_bar_ts") or 0)
        if bar_ts <= 0 or bar_ts <= live.stoch_last_m15_bar_ts:
            return
        live.stoch_last_m15_bar_ts = bar_ts
        self._patch_entry_json(
            live,
            {
                "stoch_last_m15_bar_ts": bar_ts,
                "stoch_k_prev": meta.get("stoch_k_prev"),
                "stoch_k_now": meta.get("stoch_k_now"),
            },
        )
        if not ok:
            return
        ref = ref_price if ref_price > 0 else self._ref_price(live, state)
        if ref <= 0:
            return
        try:
            resp = self._stop_until_exchange_confirmed(
                live.symbol,
                "stoch trail",
                lambda: self._set_exchange_trailing(
                    live, ref, target_gap, max_roe=max_roe
                ),
            )
            from signal_engine.live.em6_bybit.broker import trail_command_ok

            if not trail_command_ok(resp):
                return
            if self._nw_in_be_plus_hold_zone(live, max_roe):
                return
            live.stoch_trail_armed = True
            live.locked_trail_gap_roe = target_gap
            live.last_trail_roe_pct = target_gap
            live.trail_ladder_step = max(live.trail_ladder_step, 1)
            live.profit_lock_armed = True
            fee = self._entry_fee(live.entry_price, live.qty)
            trail_hint = stop_price_for_trail_gap(
                live.side,
                live.entry_price,
                ref,
                live.margin,
                target_gap,
                entry_fee=fee,
            )
            live.stop_price = em6_bybit_stop_with_be_plus_floor(
                live.side,
                trail_hint,
                live.be_plus_stop_price if live.be_plus_armed else 0.0,
            )
            self.store.update_open(
                self._conn,
                live.id,
                {
                    "stop_price": live.stop_price,
                    "last_exchange_stop": live.stop_price,
                    "profit_lock_armed": 1,
                    "locked_stop_roe": target_gap,
                    "trail_ladder_step": live.trail_ladder_step,
                    "max_roe": max_roe,
                },
            )
            self._patch_entry_json(
                live,
                {
                    "stoch_trail_armed": True,
                    "stoch_trail_reason": "m15_cross",
                    "stoch_trail_gap_roe": target_gap,
                    "nw_exit_stoch_trail_set": True,
                },
            )
            log.info(
                "em6 bybit %s: stoch M15 → trail %.0f%% ROE (K %s→%s)",
                live.symbol,
                target_gap,
                meta.get("stoch_k_prev"),
                meta.get("stoch_k_now"),
            )
        except Exception:
            log.exception("em6 bybit stoch trail %s", live.symbol)

    def _ensure_trailing(
        self,
        live: LiveOpen,
        state: SymbolState | None = None,
        *,
        ref_price: float | None = None,
        cur_roe: float | None = None,
        exchange_pos: dict[str, Any] | None = None,
    ) -> None:
        from signal_engine.live.em6_bybit.broker import trail_command_ok

        initial = em6_bybit_initial_trail_roe_pct()
        ex_trail = float((exchange_pos or {}).get("trailing_stop") or 0)
        if live.stoch_trail_armed and ex_trail > 0 and not config.em6_bybit_use_nw_smoother():
            return
        ref = ref_price if ref_price is not None and ref_price > 0 else self._ref_price(
            live, state
        )
        if ref <= 0:
            return
        roe = cur_roe if cur_roe is not None else self._current_roe(live, state)
        max_roe = max(self._max_roe(live), roe)
        live.locked_trail_gap_roe = normalize_locked_trail_gap(live.locked_trail_gap_roe)
        if config.em6_bybit_use_nw_smoother():
            self._clear_stale_trail_state_if_needed(
                live, exchange_pos, max_roe=max_roe
            )
        if config.em6_bybit_use_nw_smoother():
            if (
                live.trail_ladder_step <= 0
                and ex_trail <= 0
                and max_roe + 1e-6 < config.em6_bybit_smoother_trail_arm_roe()
            ):
                return
        if live.trail_ladder_step <= 0 and ex_trail <= 0:
            if config.em6_bybit_use_nw_smoother():
                nxt = em6_bybit_next_trail_milestone(max_roe, 0)
                if nxt is None:
                    return
                step, target_gap = nxt
            else:
                step, target_gap = 0, initial
        else:
            nxt = em6_bybit_next_trail_milestone(max_roe, live.trail_ladder_step)
            if nxt is None:
                return
            step, target_gap = nxt
            if step == live.trail_ladder_step and ex_trail > 0:
                return
            locked_gap = normalize_locked_trail_gap(live.locked_trail_gap_roe)
            if locked_gap > 0 and target_gap > locked_gap + 1e-6:
                return
        try:
            resp = self._stop_until_exchange_confirmed(
                live.symbol,
                f"trail step {step}",
                lambda: self._set_exchange_trailing(
                    live, ref, target_gap, max_roe=max_roe
                ),
            )
            if config.em6_bybit_use_nw_smoother():
                if not trail_command_ok(resp):
                    return
            elif not stop_command_ok(resp):
                return
            prev = live.last_trail_roe_pct if live.last_trail_roe_pct > 0 else initial
            live.trail_ladder_step = step
            live.locked_trail_gap_roe = target_gap
            live.last_trail_roe_pct = target_gap
            live.profit_lock_armed = step >= 1
            fee = self._entry_fee(live.entry_price, live.qty)
            trail_hint = stop_price_for_trail_gap(
                live.side,
                live.entry_price,
                ref,
                live.margin,
                target_gap,
                entry_fee=fee,
            )
            live.stop_price = em6_bybit_stop_with_be_plus_floor(
                live.side,
                trail_hint,
                live.be_plus_stop_price if live.be_plus_armed else 0.0,
            )
            self.store.update_open(
                self._conn,
                live.id,
                {
                    "stop_price": live.stop_price,
                    "last_exchange_stop": live.stop_price,
                    "profit_lock_armed": 1 if live.profit_lock_armed else 0,
                    "locked_stop_roe": target_gap,
                    "trail_ladder_step": step,
                    "max_roe": max_roe,
                },
            )
            log.info(
                "em6 bybit %s: ladder step %s → trail %.0f%% ROE (max ROE %.2f%%, was %.0f%%)",
                live.symbol,
                step,
                target_gap,
                max_roe,
                prev,
            )
            if config.em6_bybit_use_nw_smoother():
                self._patch_entry_json(live, {"nw_exit_trail_set": True})
        except Exception:
            log.exception("em6 bybit: trailing %s", live.symbol)

    def _nw_hard_stop_price(self, live: LiveOpen) -> float:
        return hard_stop_price(
            live.side,
            live.entry_price,
            live.margin,
            live.qty,
            stop_roe=config.em6_bybit_hard_stop_roe(),
            leverage=live.leverage,
        )

    def _enforce_nw_exchange_stop_guard(
        self,
        live: LiveOpen,
        exchange_pos: dict[str, Any] | None,
        *,
        ref_price: float,
        max_roe: float,
    ) -> None:
        """Обязательная проверка: на бирже есть SL/трейл по фазе правил; иначе выставить."""
        if not config.em6_bybit_use_nw_smoother():
            return
        from signal_engine.live.em6_bybit.stop_guard import (
            exchange_stop_guard_violation,
            nw_stop_guard_expectation,
            repair_target_stop_price,
        )

        fee = self._entry_fee(live.entry_price, live.qty)
        ok, reason = exchange_stop_guard_violation(
            side=live.side,
            entry=live.entry_price,
            margin=live.margin,
            qty=live.qty,
            leverage=live.leverage,
            max_roe=max_roe,
            be_plus_armed=live.be_plus_armed,
            be_plus_stop_price=live.be_plus_stop_price,
            exchange_pos=exchange_pos,
            entry_fee=fee,
        )
        if ok:
            return
        exp = nw_stop_guard_expectation(
            side=live.side,
            entry=live.entry_price,
            margin=live.margin,
            qty=live.qty,
            leverage=live.leverage,
            max_roe=max_roe,
            be_plus_armed=live.be_plus_armed,
            be_plus_stop_price=live.be_plus_stop_price,
            entry_fee=fee,
        )
        if (
            exp.allow_trailing
            and reason == "no_exchange_stop"
            and max_roe + 1e-6 >= config.em6_bybit_smoother_trail_arm_roe()
        ):
            return
        target = repair_target_stop_price(exp, live.side)
        ref = ref_price
        if ref <= 0:
            ref = float((exchange_pos or {}).get("mark_price") or live.entry_price)
        if reason == "be_plus_not_armed":
            self._maybe_be_plus_arm(
                live,
                None,
                ref_price=ref,
                max_roe=max_roe,
                exchange_pos=exchange_pos,
            )
            return
        try:
            from signal_engine.live.em6_bybit.broker import stop_command_ok

            def _repair_send() -> dict[str, Any]:
                clear_tp = exp.mode == "be_plus_sl" and exp.be_plus_floor > 0
                return self.broker.set_stop_loss(
                    live.symbol,
                    target,
                    side=live.side,
                    ref_price=ref,
                    entry_price=live.entry_price,
                    clear_take_profit=clear_tp,
                )

            resp = self._stop_until_exchange_confirmed(
                live.symbol,
                f"stop guard {reason}",
                _repair_send,
            )
            if not stop_command_ok(resp):
                log.error(
                    "em6 bybit %s: stop guard %s NOT confirmed on exchange (target %g)",
                    live.symbol,
                    reason,
                    target,
                )
                self._patch_entry_json(
                    live,
                    {
                        "stop_guard_last_fail": reason,
                        "stop_guard_target": target,
                    },
                )
                return
            live.stop_price = target
            live.last_exchange_stop = target
            if reason == "trail_forbidden_in_phase":
                self._clear_local_trail_state_for_be_plus_hold(live)
            self.store.update_open(
                self._conn,
                live.id,
                {
                    "stop_price": target,
                    "last_exchange_stop": target,
                    "entry_json": live.entry_json,
                },
            )
            self._patch_entry_json(
                live,
                {
                    "stop_guard_last_ok_ms": int(time.time() * 1000),
                    "stop_guard_reason": reason,
                },
            )
            log.warning(
                "em6 bybit %s: stop guard repaired (%s) → SL %g",
                live.symbol,
                reason,
                target,
            )
        except Exception:
            log.exception("em6 bybit stop guard %s", live.symbol)

    def _ensure_nw_hard_stop(
        self, live: LiveOpen, exchange_pos: dict[str, Any] | None
    ) -> None:
        mark = float((exchange_pos or {}).get("mark_price") or live.entry_price)
        max_roe = self._max_roe(live)
        self._enforce_nw_exchange_stop_guard(
            live, exchange_pos, ref_price=mark, max_roe=max_roe
        )

    def _stop_changed(self, live: LiveOpen, new_stop: float) -> bool:
        if live.last_exchange_stop <= 0:
            return True
        ref = max(abs(live.entry_price), 1e-12)
        return abs(new_stop - live.last_exchange_stop) / ref > 0.00005

    def _refresh_live_grid(self, live: LiveOpen, ema: float, ref_price: float) -> None:
        if ema <= 0 or ref_price <= 0:
            return
        for px in (ref_price, live.best_price, live.worst_price, live.entry_price):
            s = stretch_at_price(float(px), ema)
            if s > live.peak_stretch + 1e-6:
                live.peak_stretch = s
        cur = stretch_at_price(ref_price, ema)
        live.grid_levels = build_grid_levels(
            ema, live.side, live.peak_stretch, cur
        )

    def _update_live(
        self,
        live: LiveOpen,
        state: SymbolState | None,
        exchange_pos: dict[str, Any] | None = None,
    ) -> None:
        self._sync_live_from_exchange_pos(live, exchange_pos)
        mark = float(exchange_pos["mark_price"]) if exchange_pos else 0.0
        if state is not None and state.last_price:
            last = float(state.last_price)
        else:
            last = live.entry_price
        if mark > 0:
            last = mark
        if live.side == "long":
            live.best_price = max(live.best_price, last)
            live.worst_price = min(live.worst_price, last)
        else:
            live.best_price = min(live.best_price, last)
            live.worst_price = max(live.worst_price, last)
        if state is not None:
            row = self._stretch_row(live.symbol, state, int(time.time() * 1000))
            if row is not None:
                ema = row[3]
                if ema > 0:
                    live.ema60 = ema
                    self._refresh_live_grid(live, ema, last)
        elif live.ema60 > 0 and mark > 0:
            self._refresh_live_grid(live, live.ema60, mark)
        ex_roe_pre = self._roe_from_position(exchange_pos) if exchange_pos else None
        new_stop = self._compute_stop_for(
            live.side,
            live.entry_price,
            live.best_price,
            live.margin,
            live.qty,
            locked_trail_gap_roe=live.locked_trail_gap_roe,
            ref_price=mark if mark > 0 else last,
            current_roe=ex_roe_pre,
        )
        if live.be_plus_armed and live.be_plus_stop_price > 0:
            new_stop = em6_bybit_stop_with_be_plus_floor(
                live.side, new_stop, live.be_plus_stop_price
            )
        live.stop_price = new_stop
        peak_exc, trough_exc = excursion_roe_for_display(
            side=live.side,
            entry=live.entry_price,
            best=live.best_price,
            worst=live.worst_price,
            leverage=live.leverage,
            current_roe=ex_roe_pre,
        )
        fields = {
            "entry_price": live.entry_price,
            "qty": live.qty,
            "margin": live.margin,
            "leverage": live.leverage,
            "best_price": live.best_price,
            "worst_price": live.worst_price,
            "stop_price": live.stop_price,
            "max_roe": peak_exc,
            "min_roe": trough_exc,
            "entry_json": live.entry_json,
        }
        self._update_open_journal(live, fields)
        ex_roe = self._roe_from_position(exchange_pos) if exchange_pos else None
        now_ms = int(time.time() * 1000)
        ref_tick = mark if mark > 0 else last
        max_roe = max(self._max_roe(live), ex_roe or 0.0)
        self._maybe_be_plus_arm(
            live,
            state,
            ref_price=ref_tick,
            max_roe=max_roe,
            exchange_pos=exchange_pos,
        )
        self._enforce_be_plus_exchange_stop(
            live,
            exchange_pos=exchange_pos,
            ref_price=ref_tick,
            max_roe=max_roe,
        )
        if config.em6_bybit_use_nw_smoother():
            self._clear_stale_trail_state_if_needed(
                live, exchange_pos, max_roe=max_roe
            )
            self._ensure_trailing(
                live,
                state,
                ref_price=mark if mark > 0 else None,
                cur_roe=ex_roe,
                exchange_pos=exchange_pos,
            )
            self._maybe_stoch_trail_tighten(
                live,
                state,
                ref_price=ref_tick,
                max_roe=max_roe,
                now_ms=now_ms,
            )
        else:
            self._ensure_trailing(
                live,
                state,
                ref_price=mark if mark > 0 else None,
                cur_roe=ex_roe,
                exchange_pos=exchange_pos,
            )
        if config.em6_bybit_use_nw_smoother():
            self._enforce_nw_exchange_stop_guard(
                live,
                exchange_pos,
                ref_price=ref_tick,
                max_roe=max_roe,
            )

    def _is_initial_stop_close(self, live: LiveOpen | None, row: dict[str, Any]) -> bool:
        arm = config.em6_bybit_profit_lock_first_arm_roe()
        if live is not None:
            return self._max_roe(live) + 1e-6 < arm
        max_roe = row.get("max_roe")
        if max_roe is None:
            return False
        return float(max_roe) + 1e-6 < arm

    def _is_hard_stop_loss_close(
        self,
        live: LiveOpen | None,
        row: dict[str, Any],
        *,
        pnl: float | None,
        roe_val: float | None,
        margin: float,
    ) -> bool:
        """Убыток по hard stop ROE: пик < BE+ arm и просадка близка к −HARD_STOP%."""
        if pnl is None or pnl >= -0.01:
            return False
        max_roe = self._max_roe(live) if live else float(row.get("max_roe") or 0)
        if max_roe + 1e-6 >= config.em6_bybit_profit_lock_first_arm_roe():
            return False
        hard = config.em6_bybit_hard_stop_roe()
        roe = roe_val
        if roe is None and margin > 0:
            roe = pnl / margin * 100.0
        if roe is not None and roe <= -hard + 5.0:
            return True
        min_roe = float(row.get("min_roe") or 0)
        if live:
            _, trough = excursion_roe_for_display(
                side=live.side,
                entry=live.entry_price,
                best=live.best_price,
                worst=live.worst_price,
                leverage=live.leverage,
                current_roe=roe,
            )
            min_roe = min(min_roe, trough)
        return min_roe <= -hard + 8.0

    def _hard_stop_reentry_blocked(self, symbol: str, now_ms: int) -> bool:
        until = self._hard_stop_reentry_until.get(symbol, 0)
        if now_ms < until:
            return True
        w = self._watch.get(symbol)
        if w is not None and now_ms < int(getattr(w, "cooldown_until_ms", 0) or 0):
            return True
        return False

    def _apply_hard_stop_reentry_cooldown(
        self, symbol: str, now_ms: int, side: str
    ) -> None:
        ms = config.em6_bybit_initial_stop_cooldown_ms()
        if ms <= 0:
            return
        self._hard_stop_reentry_until[symbol] = now_ms + ms
        w = self._watch.get(symbol)
        if isinstance(w, NwCandidateWatch):
            w.start_cooldown(now_ms, ms)
        elif config.em6_bybit_use_nw_entry():
            self._watch[symbol] = NwCandidateWatch(
                symbol=symbol,
                side=side,
                since_ms=now_ms,
                signal_bar_ts=0,
                cross="",
                cooldown_until_ms=now_ms + ms,
            )
        else:
            cw = self._watch.get(symbol)
            if isinstance(cw, CandidateWatch):
                cw.start_cooldown(now_ms)
        log.info(
            "em6 bybit: %s hard stop loss — no entries %.1f min",
            symbol,
            ms / 60_000.0,
        )

    def _finalize_closed(self, symbol: str, row: dict[str, Any], *, reason: str) -> None:
        if self.broker.configured():
            try:
                for p in self.broker.linear_positions():
                    if p["symbol"] != symbol:
                        continue
                    if float(p.get("size") or 0) > 0:
                        log.warning(
                            "em6 bybit: skip journal close %s (%s) — exchange still open",
                            symbol,
                            reason,
                        )
                        self._reconcile_exchange_positions()
                        return
            except Exception:
                log.exception("em6 bybit: finalize exchange guard")
        live = self.open_trades.pop(symbol, None)
        now = int(time.time() * 1000)
        opened_at = int(live.opened_at if live else row.get("opened_at") or 0)
        entry_p = float(live.entry_price if live else row.get("entry_price") or 0)
        exit_p = entry_p
        pnl: float | None = None
        if self.broker.api_available() and opened_at and entry_p > 0:
            ex = self.broker.match_closed_pnl(
                symbol,
                opened_at,
                entry_p,
                closed_at_ms=now,
            )
            if not ex:
                side_s = str(live.side if live else row.get("side") or "")
                margin_est = float(live.margin if live else row.get("margin") or 0)
                qty_est = float(live.qty if live else row.get("qty") or 0)
                if qty_est <= 0 and margin_est > 0:
                    qty_est = margin_est * float(config.em6_bybit_leverage()) / entry_p
                ex = self.broker.close_pnl_from_executions(
                    symbol,
                    side_s,
                    entry_price=entry_p,
                    qty=qty_est,
                    margin=margin_est or float(config.em6_bybit_margin_usd()),
                    opened_ms=opened_at,
                    closed_ms=now,
                )
            if ex and ex.get("exit_price"):
                exit_p = float(ex["exit_price"])
                pnl = float(ex.get("pnl_usd") or 0)
                if ex.get("closed_at_ms"):
                    now = int(ex["closed_at_ms"])
        margin = float(live.margin if live else row.get("margin") or 0)
        roe_val: float | None = None
        if pnl is not None and margin > 0:
            roe_val = pnl / margin * 100.0
        if self._is_hard_stop_loss_close(
            live, row, pnl=pnl, roe_val=roe_val, margin=margin
        ):
            side_s = str(live.side if live else row.get("side") or "short")
            self._apply_hard_stop_reentry_cooldown(symbol, now, side_s)
        if live and live.entry_json:
            sb = int((live.entry_json or {}).get("signal_bar_ts") or 0)
            if sb > 0:
                if live.trade_line == "nb2":
                    self._acted_signal_bar_nb2[symbol] = sb
                elif live.trade_line == "nb3":
                    self._acted_signal_bar_nb3[symbol] = sb
                else:
                    self._acted_signal_bar[symbol] = sb
        trade_line = (
            live.trade_line if live else self._trade_line_from_row(row)
        )
        close_payload = {
                "closed_at": now,
                "exit_price": exit_p,
                "exit_reason": reason if pnl is not None else f"{reason}_await_exchange",
                "pnl_usd": pnl if pnl is not None else None,
                "roe_pct": roe_val,
                "max_roe": (
                    excursion_roe_for_display(
                        side=live.side,
                        entry=live.entry_price,
                        best=live.best_price,
                        worst=live.worst_price,
                        leverage=live.leverage,
                        current_roe=roe_val,
                    )[0]
                    if live
                    else row.get("max_roe")
                ),
                "min_roe": (
                    min(
                        excursion_roe_for_display(
                            side=live.side,
                            entry=live.entry_price,
                            best=live.best_price,
                            worst=live.worst_price,
                            leverage=live.leverage,
                            current_roe=roe_val,
                        )[1],
                        roe_val if roe_val is not None else 0.0,
                        float(row.get("min_roe") or 0.0),
                    )
                    if live
                    else row.get("min_roe")
                ),
                "stop_price": live.stop_price if live else row.get("stop_price"),
                "best_price": live.best_price if live else row.get("best_price"),
                "worst_price": live.worst_price if live else row.get("worst_price"),
        }
        if trade_line == "nb2":
            self.nb2_store.close_trade(self._conn, int(row["id"]), close_payload)
        elif trade_line == "nb3":
            self.nb3_store.close_trade(self._conn, int(row["id"]), close_payload)
        else:
            self.store.close_trade(self._conn, int(row["id"]), close_payload)
        if pnl is None:
            self._sync_closed_journal_from_exchange()

    def _sync_closures(self) -> None:
        try:
            on_ex = {p["symbol"] for p in self.broker.linear_positions()}
        except Exception:
            log.exception("em6 bybit: positions poll")
            return
        for sym in list(self.open_trades.keys()):
            if sym not in on_ex:
                live = self.open_trades[sym]
                if live.trade_line == "nb2":
                    row = self.nb2_store.open_by_symbol(self._conn, sym)
                elif live.trade_line == "nb3":
                    row = self.nb3_store.open_by_symbol(self._conn, sym)
                else:
                    row = self.store.open_by_symbol(self._conn, sym)
                row = row or {
                    "id": live.id,
                    "symbol": sym,
                    "entry_order_id": live.entry_order_id,
                }
                reason = self._infer_journal_exit_reason(live, row)
                self._finalize_closed(sym, row, reason=reason)
        if config.em6_nb2_enabled():
            for row in self.nb2_store.all_open(self._conn):
                sym = str(row["symbol"])
                if sym in on_ex or sym in self.open_trades:
                    continue
                row_d = row if isinstance(row, dict) else dict(row)
                self._finalize_closed(sym, row_d, reason="exchange_flat")

    def _sync_closed_journal_from_exchange(self) -> None:
        from signal_engine.live.em6_bybit.closed_sync import (
            sync_orphan_bot_closed_from_exchange,
            sync_pending_closed_pnl,
        )

        if self._conn is None:
            return
        sync_pending_closed_pnl(self.broker, self.store, self._conn, limit=500)
        sync_pending_closed_pnl(self.broker, self.nb2_store, self._conn, limit=500)
        if config.em6_nb3_enabled():
            sync_pending_closed_pnl(
                self.broker, self.nb3_store, self._conn, limit=500
            )
        sync_orphan_bot_closed_from_exchange(
            self.broker, self.store, self.nb2_store, self._conn, limit=200
        )

    def _journal_has_pending_sync(self) -> bool:
        from signal_engine.live.em6_bybit.closed_sync import _needs_exchange_sync

        if self._conn is None:
            return False
        for row in self.store.list_trades(self._conn, "closed", 200):
            if _needs_exchange_sync(row):
                return True
        for row in self.nb2_store.list_trades(self._conn, "closed", 200):
            if _needs_exchange_sync(row):
                return True
        if config.em6_nb3_enabled():
            for row in self.nb3_store.list_trades(self._conn, "closed", 200):
                if _needs_exchange_sync(row):
                    return True
        return False

    def _stretch_row(
        self, symbol: str, state: SymbolState, now_ms: int
    ) -> tuple[str, str, float, float] | None:
        ev = evaluate_ema60_stretch(state, now_ms)
        if not ev.checks.get("ema_ready", {}).get("ok"):
            return None
        if ev.side not in ("long", "short"):
            return None
        ema = float(ev.metrics.get("ema60") or 0)
        stretch = float(ev.metrics.get("stretch_pct") or 0)
        floor = config.EM6_BYBIT_STRETCH_FLOOR_PCT
        if ema <= 0 or stretch + 1e-9 < floor:
            return None
        return symbol, ev.side, stretch, ema

    def _stretch_row_live(
        self,
        w: CandidateWatch,
        state: SymbolState,
        now_ms: int,
    ) -> tuple[str, str, float, float] | None:
        row = self._stretch_row(w.symbol, state, now_ms)
        if row is not None:
            return row
        price = float(state.last_price or 0)
        ema = float(w.ema60 or 0)
        if price <= 0 or ema <= 0:
            return None
        stretch = stretch_at_price(price, ema)
        floor = config.EM6_BYBIT_STRETCH_FLOOR_PCT
        if stretch + 1e-9 < floor:
            return None
        side = w.side if w.side in ("long", "short") else "short"
        if price < ema:
            side = "long"
        elif price > ema:
            side = "short"
        return w.symbol, side, stretch, ema

    @staticmethod
    def _last_closed_1m(state: SymbolState, now_ms: int) -> tuple[int, float] | None:
        for bar in reversed(state.bars_1m):
            if bar.timestamp + 60_000 <= now_ms:
                return bar.timestamp, float(bar.close)
        return None

    def _bootstrap_5m(self, states: dict[str, SymbolState], symbol: str) -> None:
        state = states.setdefault(symbol, SymbolState(symbol))
        if len(state.bars_htf.get("5") or []) >= 62:
            return
        msg = self.broker.fetch_kline_envelope(symbol, "5")
        if msg:
            state.ingest(msg)

    def _bootstrap_1m(self, states: dict[str, SymbolState], symbol: str) -> None:
        state = states.setdefault(symbol, SymbolState(symbol))
        closed = 0
        for bar in state.bars_1m:
            if bar.timestamp + 60_000 <= int(time.time() * 1000):
                closed += 1
        if closed >= 2:
            return
        msg = self.broker.fetch_kline_envelope(symbol, "1", limit=120)
        if msg:
            state.ingest(msg)

    def _refresh_universe(self, states: dict[str, SymbolState], now_ms: int) -> None:
        if config.em6_bybit_use_nw_entry():
            self._refresh_universe_nw(states, now_ms)
            return
        rows: list[tuple[str, str, float, float]] = []
        for symbol, state in states.items():
            if not state.last_price:
                continue
            self._bootstrap_5m(states, symbol)
            row = self._stretch_row(symbol, state, now_ms)
            if row is not None:
                rows.append(row)
        if self.broker.configured():
            try:
                rest = scan_top_stretches(
                    self.broker._client(),
                    symbol_limit=80,
                )
                for sym, side, stretch, ema_v, price in rest:
                    self._bootstrap_5m(states, sym)
                    st = states[sym]
                    if st.last_price is None or st.last_price <= 0:
                        st.last_price = price
                    row = self._stretch_row(sym, st, now_ms)
                    if row is not None:
                        rows.append(row)
                    elif stretch + 1e-9 >= config.EM6_BYBIT_STRETCH_FLOOR_PCT:
                        rows.append((sym, side, stretch, ema_v))
            except Exception:
                log.exception("em6 bybit REST stretch scan")
        merged: dict[str, tuple[str, str, float, float]] = {}
        for sym, side, stretch, ema_v in rows:
            prev = merged.get(sym)
            if prev is None or stretch > prev[2]:
                merged[sym] = (sym, side, stretch, ema_v)
        rows = list(merged.values())
        ema_by_sym = {s: e for s, _, _, e in rows}
        top = pick_top_candidates(
            [(s, side, st, e) for s, side, st, e in rows],
            limit=config.EM6_BYBIT_TOP_CANDIDATES,
        )
        keep = {s for s, _, _ in top} | set(self.open_trades.keys())
        for sym in list(self._watch.keys()):
            if sym not in keep:
                del self._watch[sym]
        for symbol, side, stretch in top:
            if symbol in self.open_trades:
                continue
            w = self._watch.get(symbol)
            if w is None:
                w = CandidateWatch(symbol=symbol, side=side, since_ms=now_ms)
                w.peak_stretch = stretch
                w.last_stretch = stretch
                bl = band_lo(stretch)
                w.last_band_lo = bl
                w.away_max_band_lo = bl
                w.stall_band_lo = bl
                w.stall_band_hi = bl + config.EM6_BYBIT_BAND_STEP_PCT
                w.phase = "stalled"
                st = states.get(symbol)
                w.peak_price = float(st.last_price if st else 0)
                w.ema60 = float(ema_by_sym.get(symbol) or (st and w.ema60) or 0)
                self._watch[symbol] = w
            else:
                w.side = side
                ema_v = float(ema_by_sym.get(symbol) or 0)
                if ema_v > 0:
                    w.ema60 = ema_v
                if stretch > w.peak_stretch + 1e-6:
                    st = states.get(symbol)
                    px = float(st.last_price or 0) if st else 0.0
                    w.update_peak(now_ms, stretch, px, w.ema60 or ema_v)

    def _open_count(self) -> int:
        return len(self.open_trades)

    def _close_live_market(self, symbol: str, *, reason: str) -> bool:
        live = self.open_trades.get(symbol)
        if live is None:
            return False
        link = f"e6b-x-{symbol}-{int(time.time() * 1000)}"[:36]
        try:
            resp = self.broker.close_market(symbol, live.side, live.qty, link)
            if resp.get("retCode") not in (0, "0", None):
                log.warning("em6 bybit close %s: %s", symbol, resp)
                return False
        except Exception:
            log.exception("em6 bybit close %s", symbol)
            return False
        row = self.store.open_by_symbol(self._conn, symbol) or {"id": live.id, "symbol": symbol}
        self._finalize_closed(symbol, row, reason=reason)
        return True

    def _handle_closed_arrow(
        self,
        states: dict[str, SymbolState],
        sig: Any,
        now_ms: int,
        *,
        trade_line: Nb1LineId = "nb1",
    ) -> None:
        from signal_engine.live.em6_bybit.nadaraya_watson import NwArrowSignal

        if trade_line == "nb3" and not config.em6_nb3_trading_enabled():
            return
        if trade_line == "nb1" and not config.em6_bybit_trading_enabled():
            return
        acted = nb1_line_bundle(self, trade_line).acted_signal_bar

        if not isinstance(sig, NwArrowSignal) or sig.pending:
            return
        if (sig.entry_filters or {}).get("stoch_ok") is False:
            log.debug(
                "em6 nw skip open %s: stoch_k=%s",
                sig.symbol,
                (sig.entry_filters or {}).get("stoch_k"),
            )
            return
        if config.em6_bybit_use_nw_smoother():
            bars_ago = (sig.entry_filters or {}).get("entry_arrow_bars_ago")
            if bars_ago is not None and int(bars_ago) != 0:
                log.debug(
                    "em6 nw skip open %s: arrow not on last bar (bars_ago=%s)",
                    sig.symbol,
                    bars_ago,
                )
                return
        arrow_tf = str((sig.entry_filters or {}).get("arrow_tf") or "").strip()
        if not arrow_tf:
            arrow_tf = str(
                (sig.entry_filters or {}).get("entry_arrow_chosen") or ""
            ).strip()
        if not arrow_tf:
            arrow_tf = config.em6_bybit_entry_arrow_interval()
        bar_close_ms = int(sig.bar_ts) + config.em6_bybit_arrow_bar_ms_for(arrow_tf)
        max_age = (
            config.em6_bybit_smoother_signal_max_age_ms()
            if config.em6_bybit_use_nw_smoother()
            else config.em6_bybit_signal_max_age_ms()
        )
        if now_ms > bar_close_ms + max_age:
            return
        if self._hard_stop_reentry_blocked(sig.symbol, now_ms):
            log.info(
                "em6 bybit skip open %s: hard-stop reentry cooldown",
                sig.symbol,
            )
            acted[sig.symbol] = sig.bar_ts
            return
        if acted.get(sig.symbol) == sig.bar_ts:
            return
        st = states.setdefault(sig.symbol, SymbolState(sig.symbol))
        if not st.last_price or st.last_price <= 0:
            st.last_price = sig.close
        live = self.open_trades.get(sig.symbol)
        if live is not None:
            if live.side == sig.side:
                acted[sig.symbol] = sig.bar_ts
                return
            if live.trade_line != trade_line:
                acted[sig.symbol] = sig.bar_ts
                return
            acted[sig.symbol] = sig.bar_ts
            return
        if self._open_count() >= config.em6_bybit_max_open_trades():
            return
        if self._symbol_open_on_exchange(sig.symbol):
            log.warning(
                "em6 bybit skip arrow %s: exchange position exists, not in journal",
                sig.symbol,
            )
            acted[sig.symbol] = sig.bar_ts
            return
        acted[sig.symbol] = sig.bar_ts
        self._execute_open_from_arrow(sig, st, now_ms, trade_line=trade_line)

    def _execute_open_from_arrow(
        self,
        sig: Any,
        state: SymbolState,
        now_ms: int,
        *,
        trade_line: Nb1LineId = "nb1",
    ) -> None:
        ej = sig.to_entry_json() if hasattr(sig, "to_entry_json") else {}
        ej = dict(ej)
        ej["strategy_line"] = trade_line
        self._execute_open(
            sig.symbol,
            state,
            sig.side,
            now_ms,
            0.0,
            entry_json=ej,
            nw_arrow=True,
            trade_line=trade_line,
        )

    def _apply_stoch_watch_list(
        self,
        watch: list[StochWatchCandidate],
        now_ms: int,
        *,
        partial_scope: set[str] | None = None,
        line: Nb1LineId = "nb1",
    ) -> None:
        """Скан: добавить/обновить прошедших; снять не прошедших (при partial — только в scope)."""
        if line == "nb3" and not config.em6_nb3_enabled():
            return
        nb1_pretender_phases = self._nb1_watch_phases("nb1")
        stoch_phase = (
            "nb3_stoch_watch"
            if line == "nb3"
            else "nb1_price_move_pretender"
            if line == "nb1"
            else "stoch_watch"
        )

        def _watch_list_phase(phase: str) -> bool:
            if line == "nb1":
                return phase in nb1_pretender_phases
            return phase == stoch_phase

        bundle = nb1_line_bundle(self, line)
        watch_map = bundle.watch
        with self._universe_lock:
            cached_stoch = sum(
                1
                for w in watch_map.values()
                if w.symbol not in self.open_trades
                and isinstance(w, NwCandidateWatch)
                and _watch_list_phase(w.phase)
            )
        if not watch and cached_stoch > 0:
            if partial_scope is None and line != "nb3":
                log.warning(
                    "em6 watch list %s: scan returned 0 (cached %s); keep list",
                    line,
                    cached_stoch,
                )
                return
        built: dict[str, NwCandidateWatch] = {}
        for cand in watch:
            if cand.symbol in self.open_trades:
                continue
            prev = watch_map.get(cand.symbol)
            since = prev.since_ms if isinstance(prev, NwCandidateWatch) else now_ms
            phase = "stoch_watch"
            wm = (cand.entry_filters or {}).get("watch_mode")
            if wm == "nb1_m15_pretender":
                phase = "nb1_m15_pretender"
            elif wm == "nb1_m30_pretender":
                phase = "nb1_m30_pretender"
            elif wm in (
                "nb1_h1_ema200_slope",
                "nb1_m30_ema200_slope",
                "nb1_price_move_6h",
            ):
                phase = "nb1_price_move_pretender"
            elif line == "nb3" or wm == "nb3_stoch_m3_m5_m15":
                phase = "nb3_stoch_watch"
            built[cand.symbol] = NwCandidateWatch.from_stoch(
                cand, now_ms, since_ms=since, phase=phase
            )
        with self._universe_lock:
            before = {
                sym
                for sym, w in watch_map.items()
                if sym not in self.open_trades
                and isinstance(w, NwCandidateWatch)
                and _watch_list_phase(w.phase)
            }
            merged: dict[str, CandidateWatch | NwCandidateWatch] = {
                sym: w for sym, w in watch_map.items() if sym in self.open_trades
            }
            for sym, w in watch_map.items():
                if sym in merged:
                    continue
                if not isinstance(w, NwCandidateWatch):
                    continue
                if w.phase != stoch_phase:
                    if line == "nb1" and partial_scope is None:
                        continue
                    merged[sym] = w
                elif partial_scope is not None and sym not in partial_scope:
                    merged[sym] = w
            merged.update(built)
            after = set(built.keys())
            if partial_scope is not None:
                removed = (before & partial_scope) - after
            else:
                removed = before - after
            if line == "nb1":
                self._watch_scan_found = sum(
                    1
                    for w in merged.values()
                    if isinstance(w, NwCandidateWatch)
                    and _watch_list_phase(w.phase)
                    and w.symbol not in self.open_trades
                )
                if partial_scope is None:
                    self._watch_scan_universe = config.em6_bybit_nw_universe_top()
            bundle.last_universe = {
                sym: w
                for sym, w in merged.items()
                if isinstance(w, NwCandidateWatch) and _watch_list_phase(w.phase)
            }
            for sym in removed:
                merged.pop(sym, None)
            bundle.watch = merged  # type: ignore[assignment]
            if line == "nb3":
                self._watch_nb3 = merged  # type: ignore[assignment]
                self._last_universe_watch_nb3 = bundle.last_universe
            else:
                self._watch = merged  # type: ignore[assignment]
                self._last_universe_watch = bundle.last_universe
            if removed:
                log.info(
                    "em6 watch list %s: removed %s (conditions fail), kept/added %s",
                    line,
                    len(removed),
                    len(built),
                )

    def _apply_triple_stoch_list(
        self,
        watch: list[StochWatchCandidate],
        now_ms: int,
        *,
        partial_scope: set[str] | None = None,
        line: Nb1LineId = "nb1",
    ) -> None:
        if line == "nb3" and not config.em6_nb3_enabled():
            return
        bundle = nb1_line_bundle(self, line)
        triple_map = bundle.triple
        with self._universe_lock:
            cached_triple = len(triple_map) - sum(
                1 for s in triple_map if s in self.open_trades
            )
        if partial_scope is not None and not watch and cached_triple > 0:
            log.warning(
                "em6 triple-3TF %s: partial scan 0 (cached %s); keep list",
                line,
                cached_triple,
            )
            return
        built: dict[str, NwCandidateWatch] = {}
        for cand in watch:
            if cand.symbol in self.open_trades:
                continue
            prev = triple_map.get(cand.symbol)
            since = prev.since_ms if isinstance(prev, NwCandidateWatch) else now_ms
            built[cand.symbol] = NwCandidateWatch.from_stoch(
                cand,
                now_ms,
                since_ms=since,
                phase="triple_stoch_watch",
            )
        with self._universe_lock:
            before = set(triple_map.keys()) - set(self.open_trades.keys())
            if partial_scope is not None:
                merged = {
                    sym: w
                    for sym, w in triple_map.items()
                    if sym not in self.open_trades
                }
                merged.update(built)
                removed = (before & partial_scope) - set(built.keys())
                for sym in removed:
                    merged.pop(sym, None)
            else:
                merged = dict(built)
                removed = before - set(built.keys())
            if line == "nb3":
                self._triple_stoch_watch_nb3 = merged
                self._last_triple_stoch_watch_nb3 = dict(merged)
            else:
                self._triple_stoch_watch = merged
                self._last_triple_stoch_watch = dict(merged)
            if removed:
                log.info(
                    "em6 triple-3TF list %s: removed %s, kept/added %s",
                    line,
                    len(removed),
                    len(built),
                )

    def _apply_quad_stoch_list(
        self,
        watch: list[StochWatchCandidate],
        now_ms: int,
        *,
        partial_scope: set[str] | None = None,
        line: Nb1LineId = "nb1",
    ) -> None:
        if line == "nb3" and not config.em6_nb3_enabled():
            return
        bundle = nb1_line_bundle(self, line)
        quad_map = bundle.quad
        with self._universe_lock:
            cached_quad = len(quad_map) - sum(
                1 for s in quad_map if s in self.open_trades
            )
        if partial_scope is not None and not watch and cached_quad > 0:
            log.warning(
                "em6 quad-4TF %s: partial scan 0 (cached %s); keep list",
                line,
                cached_quad,
            )
            return
        built: dict[str, NwCandidateWatch] = {}
        for cand in watch:
            if cand.symbol in self.open_trades:
                continue
            prev = quad_map.get(cand.symbol)
            since = prev.since_ms if isinstance(prev, NwCandidateWatch) else now_ms
            built[cand.symbol] = NwCandidateWatch.from_stoch(
                cand,
                now_ms,
                since_ms=since,
                phase="quad_stoch_watch",
            )
        with self._universe_lock:
            before = set(quad_map.keys()) - set(self.open_trades.keys())
            if partial_scope is not None:
                merged = {
                    sym: w
                    for sym, w in quad_map.items()
                    if sym not in self.open_trades
                }
                merged.update(built)
                removed = (before & partial_scope) - set(built.keys())
                for sym in removed:
                    merged.pop(sym, None)
            else:
                merged = dict(built)
                removed = before - set(built.keys())
            if line == "nb3":
                self._quad_stoch_watch_nb3 = merged
                self._last_quad_stoch_watch_nb3 = dict(merged)
            else:
                self._quad_stoch_watch = merged
                self._last_quad_stoch_watch = dict(merged)
            if removed:
                log.info(
                    "em6 quad-4TF list %s: removed %s, kept/added %s",
                    line,
                    len(removed),
                    len(built),
                )

    def _nb1_watch_phases(self, line: Nb1LineId = "nb1") -> frozenset[str]:
        if line == "nb1":
            return frozenset(
                {
                    "nb1_m15_pretender",
                    "nb1_m30_pretender",
                    "nb1_h1_ema200_pretender",
                    "nb1_m30_ema200_pretender",
                    "nb1_price_move_pretender",
                    "stoch_watch",
                }
            )
        if line == "nb3":
            return frozenset({"nb3_stoch_watch"})
        return frozenset({"stoch_watch"})

    def _stoch_watch_for_entry_scan(
        self, line: Nb1LineId = "nb1"
    ) -> list[StochWatchCandidate]:
        phases = self._nb1_watch_phases(line)
        out: list[StochWatchCandidate] = []
        watch_map = nb1_line_bundle(self, line).watch
        with self._universe_lock:
            for sym, w in watch_map.items():
                if sym in self.open_trades:
                    continue
                if not isinstance(w, NwCandidateWatch):
                    continue
                if w.phase not in phases:
                    continue
                out.append(
                    StochWatchCandidate(
                        symbol=w.symbol,
                        side=w.side,  # type: ignore[arg-type]
                        close=float(w.close),
                        entry_filters=dict(w.entry_filters or {}),
                    )
                )
        return out

    def _nb2_mtf_snapshots(
        self,
    ) -> tuple[list[NwCandidateWatch], list[NwCandidateWatch]]:
        """3TF и 4TF претенденты NB2 (живые или last при скане)."""
        skip = set(self.open_trades.keys())
        with self._universe_lock:
            triple_live = [
                w
                for w in self._triple_stoch_watch.values()
                if w.symbol not in skip
            ]
            quad_live = [
                w
                for w in self._quad_stoch_watch.values()
                if w.symbol not in skip
            ]
            triple_snap = (
                list(triple_live)
                if triple_live
                else list(self._last_triple_stoch_watch.values())
            )
            quad_snap = (
                list(quad_live)
                if quad_live
                else list(self._last_quad_stoch_watch.values())
            )
        return triple_snap, quad_snap

    def _nb2_pretender_rows(self) -> list[dict[str, Any]]:
        skip = set(self.open_trades.keys())
        with self._universe_lock:
            short_rows = list(self._m30_ema200_priority_short)
            long_rows = list(self._m30_ema200_priority_long)
        return nv2_pretender_queue(short_rows, long_rows, skip_symbols=skip)

    def _handle_nb2_closed_arrow(
        self,
        states: dict[str, SymbolState],
        sig: Any,
        now_ms: int,
        *,
        pretender: dict[str, Any],
    ) -> None:
        from signal_engine.live.em6_bybit.nadaraya_watson import NwArrowSignal

        if not isinstance(sig, NwArrowSignal) or sig.pending:
            return
        if sig.symbol in self.open_trades:
            return
        if self._symbol_open_on_exchange(sig.symbol):
            log.warning(
                "em6 bybit NB2 skip arrow %s: exchange position exists, not in journal",
                sig.symbol,
            )
            self._acted_signal_bar_nb2[sig.symbol] = sig.bar_ts
            return
        bars_ago = (sig.entry_filters or {}).get("entry_arrow_bars_ago")
        if bars_ago is not None and int(bars_ago) != 0:
            return
        bar_ms = config.em6_nb2_arrow_bar_ms()
        bar_close_ms = int(sig.bar_ts) + bar_ms
        if now_ms > bar_close_ms + config.em6_nb2_signal_max_age_ms():
            log.info(
                "em6 bybit NB2 skip open %s: signal bar stale (age %sms > %sms)",
                sig.symbol,
                now_ms - bar_close_ms,
                config.em6_nb2_signal_max_age_ms(),
            )
            return
        bar_open = nb2_entry_arrow_bar_open_ms(now_ms)
        if bar_open is not None and int(sig.bar_ts) != int(bar_open):
            log.info(
                "em6 bybit NB2 skip open %s: signal bar_ts %s != last closed %s",
                sig.symbol,
                sig.bar_ts,
                bar_open,
            )
            return
        if self._hard_stop_reentry_blocked(sig.symbol, now_ms):
            log.info(
                "em6 bybit NB2 skip open %s: hard-stop reentry cooldown",
                sig.symbol,
            )
            self._acted_signal_bar_nb2[sig.symbol] = sig.bar_ts
            return
        if self._acted_signal_bar_nb2.get(sig.symbol) == sig.bar_ts:
            return
        st = states.setdefault(sig.symbol, SymbolState(sig.symbol))
        if not st.last_price or st.last_price <= 0:
            st.last_price = sig.close
        if self._open_count() >= config.em6_bybit_max_open_trades():
            return
        from signal_engine.live.em6_bybit.nb2_entry import (
            NV2_ENTRY_LOGIC,
            nv2_htf_close_vs_ema200_ok,
        )

        trade_side = str(pretender.get("side") or sig.side or "")
        if trade_side not in ("long", "short"):
            return
        http = self._em6_async_http()
        htf_ok, htf_meta = nv2_htf_close_vs_ema200_ok(
            http,
            sig.symbol,
            side=trade_side,  # type: ignore[arg-type]
            now_ms=now_ms,
        )
        if not htf_ok:
            log.info(
                "em6 bybit NB2 skip open %s: htf %s",
                sig.symbol,
                htf_meta.get("nv2_htf_reason"),
            )
            return
        ej = sig.to_entry_json()
        ej.update(htf_meta)
        ej["strategy_line"] = "nb2"
        ej["nb2_entry_arrow_interval"] = config.em6_nb2_entry_arrow_interval()
        ej.setdefault("watch_mode", "nv2_ema200_pretender")
        ej["entry_logic"] = NV2_ENTRY_LOGIC
        snap = nb2_entry_snapshot(pretender, sig)
        self._acted_signal_bar_nb2[sig.symbol] = sig.bar_ts
        self._execute_open(
            sig.symbol,
            st,
            sig.side,
            now_ms,
            0.0,
            entry_json=ej,
            nw_arrow=True,
            trade_line="nb2",
            nb2_snapshot=snap,
        )

    def _refresh_nv2_ema200_panels(self, http: Any, now_ms: int) -> None:
        if not config.em6_nb2_enabled():
            return
        if not config.em6_bybit_m30_ema200_priority_enabled():
            return
        from signal_engine.live.em6_bybit.m30_ema200_priority_watch import (
            scan_m30_ema200_priority_universe,
        )
        from signal_engine.live.em6_bybit.rest_nw_universe import watch_universe_symbols

        sym_list = watch_universe_symbols(
            http, limit=config.em6_bybit_nw_universe_top()
        )
        pr_short, pr_long = scan_m30_ema200_priority_universe(
            http, now_ms=now_ms, symbols=sym_list
        )
        with self._universe_lock:
            self._m30_ema200_priority_short = pr_short
            self._m30_ema200_priority_long = pr_long

    def _nb2_entry_scan_worker(
        self, states: dict[str, SymbolState], now_ms: int
    ) -> None:
        try:
            http = self._em6_async_http()
            scan_ms = int(time.time() * 1000)
            self._refresh_nv2_ema200_panels(http, scan_ms)
            pretenders = self._nb2_pretender_rows()
            if not pretenders:
                return
            pret_by_sym = {str(r["symbol"]): r for r in pretenders if r.get("symbol")}
            entries = scan_nv2_nw_entries(
                http, now_ms=scan_ms, pretenders=pretenders
            )
            queued_ms = int(time.time() * 1000)
            for sig in entries:
                if sig.symbol in self.open_trades:
                    continue
                pret = pret_by_sym.get(sig.symbol)
                if pret is None:
                    continue
                with self._pending_entry_lock:
                    self._pending_entry_arrows.append(
                        ("nb2", sig, queued_ms, pret),
                    )
        except Exception:
            log.exception("em6 bybit NV2 entry scan")
        finally:
            with self._universe_lock:
                self._nb2_entry_scan_running = False
                if self._entry_scan_bar_ms_nb2 >= 0:
                    self._last_nb2_entry_bar_ms = self._entry_scan_bar_ms_nb2
                    self._entry_scan_bar_ms_nb2 = -1

    def _schedule_nb2_entry_scan_if_slot(
        self, states: dict[str, SymbolState], now_ms: int
    ) -> None:
        if not config.em6_nb2_enabled() or not self.broker.configured():
            return
        bar_open = nb2_entry_arrow_bar_open_ms(now_ms)
        if bar_open is None:
            return
        bar_ms = config.em6_nb2_arrow_bar_ms()
        bar_close_ms = int(bar_open) + bar_ms
        if now_ms > bar_close_ms + config.em6_nb2_signal_max_age_ms():
            return
        retry_ms = config.em6_nb2_entry_scan_retry_ms()
        with self._universe_lock:
            if self._nb2_entry_scan_running:
                return
            if bar_open == self._last_nb2_entry_bar_ms:
                if now_ms - self._nb2_last_scan_start_ms < retry_ms:
                    return
            else:
                self._last_nb2_entry_bar_ms = int(bar_open)
            self._nb2_entry_scan_running = True
            self._nb2_last_scan_start_ms = now_ms
            self._entry_scan_bar_ms_nb2 = int(bar_open)
        threading.Thread(
            target=self._nb2_entry_scan_worker,
            args=(states, now_ms),
            daemon=True,
            name="em6-nb2-entry-scan",
        ).start()

    def _nb3_entry_symbols(self) -> set[str]:
        skip = set(self.open_trades.keys())
        out = {s for s in self._watch_nb3 if s not in skip}
        out |= {s for s in self._nb3_entry_queue if s not in skip}
        return out

    def _nb3_refresh_entry_queues(self, http: Any, now_ms: int) -> None:
        if not config.em6_nb3_enabled():
            return
        long_max = config.em6_nb3_stoch_long_max()
        short_min = config.em6_nb3_stoch_short_min()
        for sym in self._nb3_entry_symbols():
            bars = fetch_nb3_stoch_bars(http, sym, now_ms=now_ms)
            if bars is None:
                continue
            prev = self._nb3_entry_queue.get(sym)
            new_st = update_nb3_queue_state(
                prev,
                bars,
                long_max=long_max,
                short_min=short_min,
                now_ms=now_ms,
            )
            if new_st.phase == "none":
                if sym in self._nb3_entry_queue:
                    self._nb3_entry_queue.pop(sym, None)
                continue
            old_phase = prev.phase if prev else "none"
            self._nb3_entry_queue[sym] = new_st
            if new_st.phase != old_phase:
                log.info(
                    "em6 nb3 queue %s %s → %s side=%s",
                    sym,
                    old_phase,
                    new_st.phase,
                    new_st.side,
                )

    def _handle_nb3_closed_arrow(
        self,
        states: dict[str, SymbolState],
        sig: Any,
        now_ms: int,
        *,
        watch: NwCandidateWatch | None,
        queue: Nb3QueueState,
    ) -> None:
        from signal_engine.live.em6_bybit.nadaraya_watson import NwArrowSignal

        if not isinstance(sig, NwArrowSignal) or sig.pending:
            return
        if sig.symbol in self.open_trades:
            return
        if queue.phase != "await_arrow" or not queue.side:
            return
        if sig.side != queue.side:
            return
        if self._symbol_open_on_exchange(sig.symbol):
            log.warning(
                "em6 bybit NB3 skip arrow %s: exchange position exists, not in journal",
                sig.symbol,
            )
            self._acted_signal_bar_nb3[sig.symbol] = sig.bar_ts
            return
        bars_ago = (sig.entry_filters or {}).get("entry_arrow_bars_ago")
        if bars_ago is not None and int(bars_ago) != 0:
            return
        bar_ms = config.em6_nb3_arrow_bar_ms()
        bar_close_ms = int(sig.bar_ts) + bar_ms
        if now_ms > bar_close_ms + config.em6_bybit_smoother_signal_max_age_ms():
            return
        if self._hard_stop_reentry_blocked(sig.symbol, now_ms):
            log.info(
                "em6 bybit NB3 skip open %s: hard-stop reentry cooldown",
                sig.symbol,
            )
            self._acted_signal_bar_nb3[sig.symbol] = sig.bar_ts
            return
        if self._acted_signal_bar_nb3.get(sig.symbol) == sig.bar_ts:
            return
        st = states.setdefault(sig.symbol, SymbolState(sig.symbol))
        if not st.last_price or st.last_price <= 0:
            st.last_price = sig.close
        if self._open_count() >= config.em6_bybit_max_open_trades():
            return
        ej = sig.to_entry_json()
        ej["strategy_line"] = "nb3"
        ej["nb3_entry_arrow_interval"] = config.em6_nb3_entry_arrow_interval()
        ej["nb3_entry_snapshot"] = nb3_entry_snapshot(watch, queue, sig)
        self._acted_signal_bar_nb3[sig.symbol] = sig.bar_ts
        self._nb3_entry_queue.pop(sig.symbol, None)
        self._execute_open(
            sig.symbol,
            st,
            sig.side,
            now_ms,
            0.0,
            entry_json=ej,
            nw_arrow=True,
            trade_line="nb3",
        )

    def _nb3_entry_scan_worker(
        self, states: dict[str, SymbolState], now_ms: int
    ) -> None:
        try:
            for _ in range(90):
                with self._universe_lock:
                    if not self._entry_scan_running:
                        break
                time.sleep(0.5)
            else:
                log.warning("em6 bybit NB3 entry scan: NB1 scan still running, skip bar")
                return
            http = self._em6_async_http()
            self._nb3_refresh_entry_queues(http, now_ms)
            watch_map = {
                w.symbol: w
                for w in self._watch_nb3.values()
                if isinstance(w, NwCandidateWatch)
            }
            with self._universe_lock:
                queue_snap = dict(self._nb3_entry_queue)
            candidates = nb3_entry_candidates(queue_snap, watch_map)
            if not candidates:
                return
            entries = scan_nb3_arrow_entries(http, now_ms=now_ms, candidates=candidates)
            for sig in entries:
                if sig.symbol in self.open_trades:
                    continue
                qst = queue_snap.get(sig.symbol)
                if qst is None or qst.phase != "await_arrow":
                    continue
                w = watch_map.get(sig.symbol)
                with self._pending_entry_lock:
                    self._pending_entry_arrows.append(
                        ("nb3", sig, now_ms, w, qst),
                    )
        except Exception:
            log.exception("em6 bybit NB3 entry scan")
        finally:
            with self._universe_lock:
                self._nb3_entry_scan_running = False
                if self._entry_scan_bar_ms_nb3 >= 0:
                    self._last_nb3_entry_bar_ms = self._entry_scan_bar_ms_nb3
                    self._entry_scan_bar_ms_nb3 = -1

    def _schedule_nb3_entry_scan_if_slot(
        self, states: dict[str, SymbolState], now_ms: int
    ) -> None:
        if not config.em6_nb3_enabled() or not self.broker.configured():
            return
        bar_open = nb3_entry_arrow_bar_open_ms(now_ms)
        if bar_open is None or bar_open == self._last_nb3_entry_bar_ms:
            return
        with self._universe_lock:
            if (
                self._nb3_entry_scan_running
                or self._entry_scan_running
                or self._nb2_entry_scan_running
            ):
                return
            self._nb3_entry_scan_running = True
            self._entry_scan_bar_ms_nb3 = bar_open
        threading.Thread(
            target=self._nb3_entry_scan_worker,
            args=(states, now_ms),
            daemon=True,
            name="em6-nb3-entry-scan",
        ).start()

    def _refresh_universe_nw(
        self,
        states: dict[str, SymbolState],
        now_ms: int,
        *,
        http: Any | None = None,
        symbols: list[str] | None = None,
        partial_scope: set[str] | None = None,
    ) -> None:
        if not self.broker.configured():
            return
        client = http if http is not None else self.broker._client()
        scope = partial_scope if partial_scope is not None else (
            set(symbols) if symbols is not None else None
        )
        try:
            if config.em6_bybit_use_nw_smoother():

                def _apply_unified_scan(
                    unified_result: Any,
                    *,
                    batch_scope: set[str] | None,
                ) -> None:
                    self._apply_stoch_watch_list(
                        unified_result.nb1_watch,
                        now_ms,
                        partial_scope=batch_scope,
                        line="nb1",
                    )
                    if config.em6_nb3_enabled():
                        self._apply_stoch_watch_list(
                            unified_result.nb3_watch,
                            now_ms,
                            partial_scope=batch_scope,
                            line="nb3",
                        )
                        self._apply_triple_stoch_list(
                            [], now_ms, partial_scope=batch_scope, line="nb3"
                        )
                        self._apply_quad_stoch_list(
                            [], now_ms, partial_scope=batch_scope, line="nb3"
                        )

                if symbols is None:
                    from signal_engine.live.em6_bybit.rest_nw_universe import (
                        watch_universe_symbols,
                    )

                    sym_list = watch_universe_symbols(
                        client, limit=config.em6_bybit_nw_universe_top()
                    )
                    batch_sz = config.em6_bybit_watch_batch_size()
                    n_sym = len(sym_list)
                    with self._universe_lock:
                        self._watch_scan_universe = n_sym
                    log.info(
                        "em6 watch scan batched: %s symbols, batch %s",
                        n_sym,
                        batch_sz,
                    )
                    for i in range(0, n_sym, batch_sz):
                        chunk = sym_list[i : i + batch_sz]
                        with self._universe_lock:
                            self._watch_batch_from = i + 1
                            self._watch_batch_to = min(i + batch_sz, n_sym)
                        unified = scan_unified_watch_universe(
                            client,
                            now_ms=now_ms,
                            symbols=chunk,
                            include_nb3=config.em6_nb3_enabled(),
                        )
                        _apply_unified_scan(
                            unified, batch_scope=set(chunk)
                        )
                    if config.em6_nb3_enabled():
                        try:
                            self._nb3_refresh_entry_queues(client, now_ms)
                        except Exception:
                            log.exception("em6 nb3 entry queue refresh")
                    if config.em6_bybit_m15_volume_stair_enabled():
                        try:
                            stairs = scan_m15_volume_stair_universe(
                                client, now_ms=now_ms, symbols=sym_list
                            )
                            with self._universe_lock:
                                self._volume_stair_candidates = stairs
                        except Exception:
                            log.exception("em6 m15 volume stair scan")
                    if config.em6_bybit_h1_ema200_reclaim_monitor_enabled():
                        try:
                            recl_long, recl_short = scan_h1_ema200_reclaim_universe(
                                client, now_ms=now_ms, symbols=sym_list
                            )
                            with self._universe_lock:
                                self._h1_ema200_reclaim_long = recl_long
                                self._h1_ema200_reclaim_short = recl_short
                        except Exception:
                            log.exception("em6 h1 ema200 reclaim scan")
                    if config.em6_bybit_m15_amplitude_monitor_enabled():
                        try:
                            amp_exp, amp_con = scan_m15_amplitude_universe(
                                client, now_ms=now_ms, symbols=sym_list
                            )
                            with self._universe_lock:
                                self._amplitude_expand_candidates = amp_exp
                                self._amplitude_contract_candidates = amp_con
                        except Exception:
                            log.exception("em6 m15 amplitude scan")
                    if config.em6_bybit_m30_ema200_priority_enabled():
                        try:
                            from signal_engine.live.em6_bybit.m30_ema200_priority_watch import (
                                scan_m30_ema200_priority_universe,
                            )

                            pr_short, pr_long = scan_m30_ema200_priority_universe(
                                client, now_ms=now_ms, symbols=sym_list
                            )
                            with self._universe_lock:
                                self._m30_ema200_priority_short = pr_short
                                self._m30_ema200_priority_long = pr_long
                        except Exception:
                            log.exception("em6 m30 ema200 priority scan")
                    if self._conn is not None:
                        self._persist_watch_snapshot(now_ms)
                    return

                unified = scan_unified_watch_universe(
                    client,
                    now_ms=now_ms,
                    symbols=symbols,
                    include_nb3=config.em6_nb3_enabled(),
                )
                watch = unified.nb1_watch
                triple_stoch = unified.triple_stoch
                quad_stoch = unified.quad_stoch
                nb3_from_scan = unified.nb3_watch
            else:
                watch = None
                triple_stoch = []
                quad_stoch = []
                signals = scan_nw_signals(client, now_ms=now_ms)
        except Exception:
            log.exception("em6 bybit NW universe scan")
            return
        if config.em6_bybit_use_nw_smoother():
            assert watch is not None
            self._apply_stoch_watch_list(watch, now_ms, partial_scope=scope, line="nb1")
            if config.em6_nb3_enabled():
                self._apply_stoch_watch_list(
                    nb3_from_scan, now_ms, partial_scope=scope, line="nb3"
                )
                self._apply_triple_stoch_list(
                    [], now_ms, partial_scope=scope, line="nb3"
                )
                self._apply_quad_stoch_list(
                    [], now_ms, partial_scope=scope, line="nb3"
                )
                try:
                    self._nb3_refresh_entry_queues(client, now_ms)
                except Exception:
                    log.exception("em6 nb3 entry queue refresh")
            if scope is None and self._conn is not None:
                self._persist_watch_snapshot(now_ms)
            return
        keep = {s.symbol for s in signals} | set(self.open_trades.keys())
        for sym in list(self._watch.keys()):
            if sym not in keep:
                del self._watch[sym]
        for sig in signals:
            if sig.symbol in self.open_trades:
                continue
            if self._acted_signal_bar.get(sig.symbol) == sig.bar_ts:
                continue
            prev = self._watch.get(sig.symbol)
            if isinstance(prev, NwCandidateWatch) and prev.signal_bar_ts >= sig.bar_ts:
                continue
            st = states.setdefault(sig.symbol, SymbolState(sig.symbol))
            if not st.last_price or st.last_price <= 0:
                st.last_price = sig.close
            self._watch[sig.symbol] = NwCandidateWatch.from_signal(sig, now_ms)

    @staticmethod
    def _em6_async_http() -> Any:
        from pybit.unified_trading import HTTP

        return HTTP(
            testnet=False,
            demo=True,
            api_key=config.BYBIT_DEMO_API_KEY,
            api_secret=config.BYBIT_DEMO_API_SECRET,
        )

    def _attach_htf_stoch_cross_journal(
        self, entry_json: dict[str, Any], symbol: str, now_ms: int
    ) -> None:
        if not config.em6_bybit_use_nw_smoother():
            return
        try:
            from signal_engine.live.em6_bybit.stoch_htf_cross import (
                capture_htf_stoch_kd_cross_journal,
            )

            entry_json["stoch_htf_kd_cross"] = capture_htf_stoch_kd_cross_journal(
                self._em6_async_http(), symbol, now_ms=now_ms
            )
        except Exception:
            log.exception("em6 bybit journal htf stoch kd cross %s", symbol)

    def _watch_scan_worker(
        self, states: dict[str, SymbolState], now_ms: int
    ) -> None:
        try:
            http = self._em6_async_http()
            if config.em6_bybit_use_nw_smoother():
                top = config.em6_bybit_nw_universe_top()
                with self._universe_lock:
                    self._watch_batch_from = 0
                    self._watch_batch_to = top
                    self._watch_scan_universe = top
            with self._universe_lock:
                priority = sorted(
                    (
                        set(self._watch)
                        | set(self._triple_stoch_watch)
                        | set(self._quad_stoch_watch)
                    )
                    - set(self.open_trades.keys())
                )
            if priority:
                log.info(
                    "em6 watch scan: re-check %s cached pretenders before top-%s",
                    len(priority),
                    top,
                )
                self._refresh_universe_nw(
                    states,
                    now_ms,
                    http=http,
                    symbols=priority,
                    partial_scope=set(priority),
                )
            self._refresh_universe_nw(
                states, now_ms, http=http, symbols=None, partial_scope=None
            )
        except Exception:
            log.exception("em6 bybit watch scan (async)")
        finally:
            try:
                if (
                    config.em6_bybit_use_nw_smoother()
                    and config.em6_bybit_nb1_opposite_pretender_monitor_enabled()
                ):
                    from signal_engine.live.em6_bybit.nb1_opposite_pretender import (
                        refresh_nb1_opposite_watch,
                    )

                    http = self._em6_async_http()
                    ts = int(time.time() * 1000)
                    with self._universe_lock:
                        ot = dict(self.open_trades)
                    refreshed = refresh_nb1_opposite_watch(
                        http, now_ms=ts, open_trades=ot
                    )
                    with self._universe_lock:
                        self._watch_opposite_nb1 = refreshed
                        self._last_opposite_watch_nb1 = dict(refreshed)
                elif config.em6_bybit_use_nw_smoother():
                    with self._universe_lock:
                        self._watch_opposite_nb1.clear()
                        self._last_opposite_watch_nb1.clear()
            except Exception:
                log.exception("em6 nb1 opposite watch refresh")
            with self._universe_lock:
                self._universe_scan_running = False
                self._last_universe_done_ms = int(time.time() * 1000)
                self._last_universe_ms = self._last_universe_done_ms

    def _schedule_entry_research_capture(
        self,
        trade_id: int,
        *,
        symbol: str,
        side: str,
        opened_at_ms: int,
        entry_json: dict[str, Any],
    ) -> None:
        def _worker() -> None:
            from signal_engine.live.em6_bybit.entry_research import (
                ENTRY_RESEARCH_SCHEMA_VERSION,
                STOCH_INTERVALS,
                build_entry_research,
            )

            try:
                http = self._em6_async_http()
                row = build_entry_research(
                    http,
                    symbol=symbol,
                    side=side,
                    opened_at_ms=opened_at_ms,
                    entry_json=entry_json,
                )
                conn = self.store.open()
                try:
                    self.store.insert_entry_research(conn, trade_id, row)
                    ej_patch = dict(entry_json)
                    ctx = row.get("context_json") or {}
                    stoch_zones = {
                        iv: (row.get("stoch_by_tf") or {}).get(iv, {}).get("zone")
                        for iv in STOCH_INTERVALS
                    }
                    nw_last_sides = {
                        iv: (ctx.get("nw_by_tf") or {})
                        .get(iv, {})
                        .get("last_arrow_side")
                        for iv in STOCH_INTERVALS
                    }
                    v4 = ctx.get("entry_context_v4") or {}
                    ej_patch["entry_research"] = {
                        "schema_version": ENTRY_RESEARCH_SCHEMA_VERSION,
                        "captured_at": row["captured_at"],
                        "ms_after_arrow_close": row.get("ms_after_arrow_close"),
                        "entry_arrow_bar_ts": row.get("entry_arrow_bar_ts"),
                        "stoch_zones": stoch_zones,
                        "nw_last_sides": nw_last_sides,
                        "btc_ret_last_bar": (ctx.get("btc") or {}).get(
                            "ret_last_bar_by_tf"
                        ),
                        "symbol_returns": ctx.get("symbol_returns"),
                        "exchange": ctx.get("exchange"),
                        "alt_market": ctx.get("alt_market"),
                        "arrow_counts": {
                            iv: len((row.get("arrows_by_tf") or {}).get(iv) or [])
                            for iv in STOCH_INTERVALS
                        },
                        "entry_context_v4": bool(v4),
                    }
                    if v4:
                        ej_patch["entry_context_v4"] = {
                            "schema": v4.get("schema"),
                            "bars_per_tf": v4.get("bars_per_tf"),
                            "captured_ms": v4.get("captured_ms"),
                            "full_in_table": "em6_bybit_entry_research.context_json",
                        }
                    self.store.update_open(conn, trade_id, {"entry_json": ej_patch})
                finally:
                    conn.close()
                log.info(
                    "em6 entry research saved trade=%s %s lag_ms=%s zones=%s",
                    trade_id,
                    symbol,
                    row.get("ms_after_arrow_close"),
                    stoch_zones,
                )
            except Exception:
                log.exception("em6 entry research trade=%s %s", trade_id, symbol)

        threading.Thread(
            target=_worker,
            daemon=True,
            name=f"em6-entry-research-{symbol}",
        ).start()

    def _entry_scan_worker(
        self,
        states: dict[str, SymbolState],
        now_ms: int,
        arrow_intervals: list[str],
    ) -> None:
        if not config.em6_bybit_nb1_entry_allowed():
            with self._universe_lock:
                self._entry_scan_running = False
            return
        scanned: list[str] = []
        try:
            http = self._em6_async_http()
            if (
                config.em6_bybit_use_nw_smoother()
                and config.em6_bybit_nb1_opposite_pretender_monitor_enabled()
            ):
                from signal_engine.live.em6_bybit.nb1_opposite_pretender import (
                    refresh_nb1_opposite_watch,
                )

                with self._universe_lock:
                    ot = dict(self.open_trades)
                refreshed = refresh_nb1_opposite_watch(
                    http, now_ms=now_ms, open_trades=ot
                )
                with self._universe_lock:
                    self._watch_opposite_nb1 = refreshed
                    self._last_opposite_watch_nb1 = dict(refreshed)
            watch = self._stoch_watch_for_entry_scan("nb1")  # type: ignore[arg-type]
            for scan_iv in arrow_intervals:
                scanned.append(scan_iv)
                entries, _entry_funnel = scan_stoch_entries_for_watch(
                    http,
                    now_ms=now_ms,
                    watch=watch,
                    arrow_interval=scan_iv,
                )
                for sig in entries:
                    with self._pending_entry_lock:
                        self._pending_entry_arrows.append(("nb1", sig, now_ms))
            self._run_nb1_m30_nw_line_exits(http, now_ms)
        except Exception:
            log.exception("em6 bybit entry scan (async)")
        finally:
            with self._universe_lock:
                self._entry_scan_running = False
                self._last_entry_done_ms = int(time.time() * 1000)
                if config.em6_bybit_use_nw_smoother():
                    for iv in scanned:
                        bo = entry_arrow_bar_open_ms(now_ms, iv)
                        if bo is not None:
                            self._last_entry_arrow_bar_ms[iv] = bo
                    if self._entry_scan_bar_ms >= 0:
                        self._last_entry_m5_bar_ms = self._entry_scan_bar_ms
                    self._entry_scan_bar_ms = -1

    def _schedule_watch_scan_if_slot(
        self, states: dict[str, SymbolState], now_ms: int
    ) -> None:
        if not config.em6_bybit_nb1_watch_scan_enabled():
            return
        if not self.broker.configured():
            return
        gap = config.em6_bybit_watch_scan_ms()
        due = self._last_universe_done_ms < 0 or (
            now_ms - self._last_universe_done_ms >= gap
        )
        if not due:
            return
        with self._universe_lock:
            if self._universe_scan_running:
                return
            self._universe_scan_running = True
        threading.Thread(
            target=self._watch_scan_worker,
            args=(states, now_ms),
            daemon=True,
            name="em6-watch-scan",
        ).start()

    def _schedule_entry_scan_if_slot(
        self, states: dict[str, SymbolState], now_ms: int
    ) -> None:
        if not self.broker.configured() or not config.em6_bybit_nb1_entry_allowed():
            return
        with self._universe_lock:
            if self._nb2_entry_scan_running:
                return
        entry_bar_ms = -1
        arrow_intervals: list[str] = []
        if config.em6_bybit_use_nw_smoother():
            due_list = smoother_entry_scans_due(now_ms, self._last_entry_arrow_bar_ms)
            if not due_list:
                return
            arrow_intervals = [iv for iv, _ in due_list]
            slot = "|".join(f"{iv}:{bo}" for iv, bo in due_list)
            entry_bar_ms = due_list[0][1]
        else:
            slot = entry_scan_slot_key(now_ms)
            if slot is None or slot == self._last_entry_slot:
                return
        with self._universe_lock:
            if self._entry_scan_running:
                return
            self._entry_scan_running = True
            self._last_entry_slot = slot
            if entry_bar_ms >= 0:
                self._entry_scan_bar_ms = entry_bar_ms
        ivs = arrow_intervals if config.em6_bybit_use_nw_smoother() else []
        threading.Thread(
            target=self._entry_scan_worker,
            args=(states, now_ms, ivs),
            daemon=True,
            name="em6-entry-scan",
        ).start()

    def _universe_scan_worker(
        self, states: dict[str, SymbolState], now_ms: int
    ) -> None:
        self._watch_scan_worker(states, now_ms)

    def _run_nb1_m30_nw_line_exits(self, http: Any, now_ms: int) -> None:
        if not config.em6_bybit_use_nw_smoother():
            return
        if not config.em6_bybit_nb1_m30_nw_line_exit_enabled():
            return
        from signal_engine.live.em6_bybit.nb1_m30_nw_line_exit import (
            scan_nb1_m30_nw_line_exits,
        )

        with self._universe_lock:
            open_copy = dict(self.open_trades)
            acted = dict(self._nw_m30_exit_acted_bar)
        try:
            exits = scan_nb1_m30_nw_line_exits(
                http,
                now_ms=now_ms,
                open_trades=open_copy,
                acted_bar_open_ms=acted,
            )
        except Exception:
            log.exception("em6 nb1 m30 NW line exit scan")
            return
        for sym, bar_open, _meta in exits:
            if sym not in self.open_trades:
                continue
            if self._close_live_market(sym, reason="nw_m30_close_against"):
                self._nw_m30_exit_acted_bar[sym] = int(bar_open)

    def _drain_pending_entry_arrows(
        self, states: dict[str, SymbolState], now_ms: int
    ) -> None:
        with self._pending_entry_lock:
            batch = self._pending_entry_arrows[:]
            self._pending_entry_arrows.clear()
        batch.sort(key=lambda it: 0 if it[0] == "nb2" else 1)
        handle_ms = int(now_ms)
        for item in batch:
            kind = item[0]
            if kind == "nb1":
                _, sig, _ts = item
                self._handle_closed_arrow(
                    states, sig, handle_ms, trade_line="nb1"
                )
            elif kind == "nb3":
                _, sig, _ts, w, qst = item
                if config.em6_nb3_trading_enabled():
                    self._handle_nb3_closed_arrow(
                        states, sig, handle_ms, watch=w, queue=qst
                    )
            elif kind == "nb2":
                _, sig, _ts, pret = item
                self._handle_nb2_closed_arrow(
                    states, sig, handle_ms, pretender=pret
                )

    def _schedule_universe_scan(
        self, states: dict[str, SymbolState], now_ms: int
    ) -> None:
        if not self.broker.configured():
            return
        with self._universe_lock:
            if self._universe_scan_running:
                return
            due = self._last_universe_done_ms < 0 or (
                now_ms - self._last_universe_done_ms
                >= config.EM6_BYBIT_UNIVERSE_SCAN_MS
            )
            if not due:
                return
            self._universe_scan_running = True
        threading.Thread(
            target=self._universe_scan_worker,
            args=(states, now_ms),
            daemon=True,
            name="em6-universe-scan",
        ).start()

    def _update_peaks(self, states: dict[str, SymbolState], now_ms: int) -> None:
        if config.em6_bybit_use_nw_entry():
            return
        for symbol, w in self._watch.items():
            if symbol in self.open_trades:
                continue
            state = states.get(symbol)
            if state is None or not state.last_price:
                continue
            row = self._stretch_row_live(w, state, now_ms)
            if row is None:
                continue
            _, _, stretch, ema = row
            price = float(state.last_price)
            w.update_peak(now_ms, stretch, price, ema)

    def _execute_open(
        self,
        symbol: str,
        state: SymbolState,
        side: str,
        now_ms: int,
        stretch: float,
        *,
        entry_json: dict[str, Any] | None = None,
        nw_arrow: bool = False,
        trade_line: str = "nb1",
        nb2_snapshot: dict[str, Any] | None = None,
    ) -> None:
        if not config.em6_bybit_trading_enabled():
            return
        price = float(state.last_price or 0)
        if price <= 0:
            return
        if self._hard_stop_reentry_blocked(symbol, now_ms):
            log.info(
                "em6 bybit skip open %s: hard-stop reentry cooldown",
                symbol,
            )
            return
        with self._open_exec_lock:
            if symbol in self.open_trades:
                return
        if self._open_count() >= config.em6_bybit_max_open_trades():
            return
        line_watch = (
            self._watch_nb3 if trade_line == "nb3" else self._watch
        )
        w = line_watch.get(symbol)
        if trade_line in ("nb1", "nb3") and config.em6_bybit_use_nw_smoother() and not nw_arrow:
            return
        if config.em6_bybit_use_nw_smoother() and nw_arrow:
            ej_chk = dict(entry_json or {})
            if int(ej_chk.get("signal_bar_ts") or 0) <= 0:
                log.warning("em6 bybit skip open %s: missing signal_bar_ts", symbol)
                return
            filt = ej_chk.get("nw_entry_filters") or {}
            ba = filt.get("entry_arrow_bars_ago")
            if ba is not None and int(ba) != 0:
                log.warning(
                    "em6 bybit skip open %s: entry_arrow_bars_ago=%s",
                    symbol,
                    ba,
                )
                return
        if config.em6_bybit_use_nw_entry():
            if nw_arrow:
                entry_json = dict(entry_json or {})
            else:
                if not isinstance(w, NwCandidateWatch):
                    return
                entry_json = dict(entry_json or w.to_view())
            entry_json["entry_mode"] = (
                "nw_smoother" if config.em6_bybit_use_nw_smoother() else "nw_envelope"
            )
            if isinstance(w, NwCandidateWatch):
                entry_json.setdefault("signal_bar_ts", w.signal_bar_ts)
                entry_json.setdefault("cross", w.cross)
        else:
            ema_pre = float(w.ema60 if w and hasattr(w, "ema60") and w.ema60 else 0)
            if ema_pre <= 0:
                row = self._stretch_row(symbol, state, now_ms)
                if row:
                    ema_pre = row[3]
            if ema_pre > 0 and not entry_price_ok(side, price, ema_pre):
                log.info(
                    "em6 bybit skip entry %s %s: price %.8g vs EMA60 %.8g (min stretch %.1f%%)",
                    side,
                    symbol,
                    price,
                    ema_pre,
                    config.em6_bybit_min_entry_stretch_pct(),
                )
                return
        if self._wallet_avail + 1e-9 < config.em6_bybit_margin_usd():
            return
        if self._symbol_open_on_exchange(symbol):
            log.warning(
                "em6 bybit skip open %s: position already on exchange (no resize)",
                symbol,
            )
            return
        lev = config.em6_bybit_leverage()
        ema = 0.0
        grid_levels: list[dict[str, float]] = []
        peak_st = 0.0
        if not config.em6_bybit_use_nw_entry():
            ema_pre = float(w.ema60 if w and hasattr(w, "ema60") and w.ema60 else 0)  # type: ignore[union-attr]
            if ema_pre <= 0:
                row = self._stretch_row(symbol, state, now_ms)
                if row:
                    ema_pre = row[3]
            ema = ema_pre if ema_pre > 0 else 0.0
            if ema <= 0:
                row = self._stretch_row(symbol, state, now_ms)
                if row:
                    ema = row[3]
            peak_st = float(w.peak_stretch if w and hasattr(w, "peak_stretch") else stretch)  # type: ignore[union-attr]
            grid_levels = build_grid_levels(ema, side, peak_st, stretch) if ema > 0 else []
        if trade_line == "nb2":
            oid_prefix = "e6b2"
        elif trade_line == "nb3":
            oid_prefix = ORDER_PREFIX["nb3"]
        else:
            oid_prefix = ORDER_PREFIX["nb1"]
        link = f"{oid_prefix}-{symbol}-{now_ms}"[:36]
        entry_json = dict(entry_json or {})
        if nw_arrow:
            entry_json.setdefault("entry_signal_seen_ms", int(now_ms))
            entry_json["entry_open_request_ms"] = int(now_ms)
        entry_json.setdefault("strategy_line", trade_line)
        if (
            trade_line == "nb1"
            and config.em6_bybit_use_nw_smoother()
            and nw_arrow
        ):
            from signal_engine.live.em6_bybit.entry_snapshot import flatten_entry_filters

            flat = flatten_entry_filters(entry_json)
            arrow_iv = config.em6_bybit_entry_arrow_interval()
            chosen = str(
                flat.get("entry_arrow_chosen") or flat.get("signal_tf") or arrow_iv
            ).strip()
            if chosen != arrow_iv:
                log.warning(
                    "em6 bybit skip open %s: NW arrow TF M%s required, signal M%s",
                    symbol,
                    arrow_iv,
                    chosen,
                )
                return
        if trade_line == "nb1" and config.em6_bybit_use_nw_smoother():
            from signal_engine.live.em6_bybit.m30_ema20_entry_veto import (
                verify_m30_ema20_veto_http,
            )

            veto_ok, veto_meta = verify_m30_ema20_veto_http(
                self._em6_async_http(),
                symbol,
                side,  # type: ignore[arg-type]
                now_ms,
            )
            entry_json.update(veto_meta)
            if not veto_ok:
                log.warning(
                    "em6 bybit skip open %s %s: m30_ema20_veto dist=%s",
                    side,
                    symbol,
                    veto_meta.get("m30_dist_ema20_pct"),
                )
                return
        watch_ef: dict[str, Any] | None = None
        if isinstance(entry_json.get("watch_entry_filters"), dict):
            watch_ef = dict(entry_json["watch_entry_filters"])
        elif isinstance(entry_json.get("nw_entry_filters"), dict):
            watch_ef = dict(entry_json["nw_entry_filters"])
        if trade_line == "nb1" and config.em6_bybit_use_nw_smoother():
            if int(entry_json.get("signal_bar_ts") or 0) <= 0:
                log.error(
                    "em6 bybit skip open %s: missing signal_bar_ts (no signal snapshot)",
                    symbol,
                )
                return
            from signal_engine.live.em6_bybit.entry_snapshot import (
                journal_has_required_nb1_snapshot,
            )
            from signal_engine.live.em6_bybit.nb1_entry_audit import (
                ensure_nb1_entry_snapshot_for_journal,
            )

            try:
                ensure_nb1_entry_snapshot_for_journal(
                    self._em6_async_http(),
                    entry_json,
                    symbol=symbol,
                    side=side,
                    now_ms=now_ms,
                    watch_entry_filters=watch_ef,
                )
            except RuntimeError:
                log.error(
                    "em6 bybit skip open %s: mandatory nb1 entry snapshot failed",
                    symbol,
                )
                return
            if not journal_has_required_nb1_snapshot(entry_json):
                log.error(
                    "em6 bybit skip open %s: entry_json without nb1_entry_audit",
                    symbol,
                )
                return
        try:
            resp, qty, margin, notional = self.broker.open_market_fixed_notional(
                symbol, side, price, link
            )
        except Exception:
            log.exception("em6 bybit market open %s", symbol)
            return
        if resp.get("retCode") not in (0, "0", None):
            log.warning("em6 bybit open %s: %s", symbol, resp)
            return

        ex_pos = self.broker.position_by_symbol(symbol)
        if ex_pos:
            qty, margin, lev, fill_entry = self._facts_from_exchange_pos(ex_pos)
            if fill_entry > 0:
                price = fill_entry
        else:
            lev = config.em6_bybit_leverage()

        fill_ms = self.broker.entry_fill_ms_for_link(symbol, link) or now_ms
        last_exchange_stop = 0.0
        open_rounds = config.em6_bybit_stop_set_open_max_rounds()
        init_trail_gap = em6_bybit_initial_trail_roe_pct()
        if config.em6_bybit_use_nw_smoother():
            stop = hard_stop_price(side, price, margin, qty, leverage=lev)
        else:
            stop = self._compute_stop_for(side, price, price, margin, qty)

        if trade_line == "nb1":
            entry_json["entry_rules_version"] = config.em6_bybit_entry_rules_version()
            entry_json["exit_rules_version"] = str(
                getattr(config, "EM6_BYBIT_EXIT_RULES_VERSION", "") or ""
            )
        self._attach_htf_stoch_cross_journal(entry_json, symbol, now_ms)
        if trade_line == "nb2":
            entry_json["entry_mode"] = (
                f"nb2_watch_m{config.em6_nb2_entry_arrow_interval()}"
            )
        elif trade_line == "nb3":
            entry_json["entry_mode"] = (
                f"nb3_m3m5_exit_m{config.em6_nb3_entry_arrow_interval()}"
            )
        else:
            entry_json.setdefault(
                "entry_mode",
                "nw_smoother" if config.em6_bybit_use_nw_smoother() else "nw_envelope",
            )
        from signal_engine.live.em6_bybit.trade_audit import build_entry_reason

        entry_json["entry_fill_ms"] = fill_ms
        entry_json["leg_entry_price"] = price
        entry_json["entry_order_id"] = link
        entry_json["entry_reason"] = build_entry_reason(
            entry_json=entry_json,
            entry_snapshot=nb2_snapshot if trade_line == "nb2" else None,
            strategy_line=trade_line,
            side=side,
            entry_order_id=link,
        )
        open_row = {
            "symbol": symbol,
            "side": side,
            "opened_at": fill_ms,
            "entry_price": price,
            "qty": qty,
            "margin": margin,
            "leverage": lev,
            "stop_price": stop,
            "best_price": price,
            "worst_price": price,
            "max_roe": 0.0,
            "min_roe": 0.0,
            "entry_order_id": link,
            "last_exchange_stop": last_exchange_stop,
            "entry_json": entry_json or {},
        }
        if trade_line == "nb2":
            open_row["entry_snapshot"] = dict(nb2_snapshot or {})
            tid = self.nb2_store.insert_open(self._conn, open_row)
        elif trade_line == "nb3":
            open_row["entry_snapshot"] = {}
            tid = self.nb3_store.insert_open(self._conn, open_row)
        else:
            tid = self.store.insert_open(self._conn, open_row)
        self._conn.commit()
        init_trail = 0.0 if config.em6_bybit_use_nw_smoother() else em6_bybit_initial_trail_roe_pct()
        live = LiveOpen(
            id=tid,
            symbol=symbol,
            side=side,
            entry_price=price,
            qty=qty,
            margin=margin,
            leverage=lev,
            stop_price=stop,
            best_price=price,
            worst_price=price,
            opened_at=fill_ms,
            last_exchange_stop=last_exchange_stop,
            last_trail_roe_pct=init_trail,
            locked_trail_gap_roe=init_trail,
            trail_ladder_step=0,
            ema60=ema,
            peak_stretch=max(peak_st, stretch),
            grid_levels=grid_levels,
            entry_order_id=link,
            entry_json=entry_json,
            trade_line=trade_line,
        )
        self.open_trades[symbol] = live
        if config.em6_bybit_use_nw_smoother():
            try:
                from signal_engine.live.em6_bybit.broker import stop_command_ok

                sl_px = stop
                sl_resp = self._stop_until_exchange_confirmed(
                    symbol,
                    "open hard SL",
                    lambda: self.broker.set_stop_loss(
                        symbol,
                        sl_px,
                        side=side,
                        ref_price=price,
                        entry_price=price,
                        max_rounds=open_rounds,
                    ),
                )
                if stop_command_ok(sl_resp):
                    live.stop_price = sl_px
                    live.last_exchange_stop = sl_px
                    self._update_open_journal(
                        live,
                        {
                            "stop_price": sl_px,
                            "last_exchange_stop": sl_px,
                            "locked_stop_roe": 0.0,
                            "trail_ladder_step": 0,
                            "entry_json": entry_json,
                        },
                    )
                else:
                    log.warning(
                        "em6 bybit open hard SL %s not confirmed — retry on tick",
                        symbol,
                    )
            except Exception:
                log.exception(
                    "em6 bybit open hard SL %s failed — journal open row saved, retry on tick",
                    symbol,
                )
        elif not config.em6_bybit_use_nw_smoother():
            try:
                self._stop_until_exchange_confirmed(
                    symbol,
                    "open trail",
                    lambda: self.broker.set_trailing_stop_roe(
                        symbol,
                        ref_price=price,
                        side=side,
                        trail_roe_pct=em6_bybit_active_trail_roe_pct(0.0),
                        max_rounds=open_rounds,
                    ),
                )
                live.last_exchange_stop = stop
                self._update_open_journal(
                    live, {"last_exchange_stop": stop}
                )
            except Exception:
                log.exception(
                    "em6 bybit open trail %s failed — journal open row saved",
                    symbol,
                )
        self._update_open_journal(
            live,
            {"locked_stop_roe": init_trail, "profit_lock_armed": 0},
        )
        if nw_arrow and entry_json.get("signal_bar_ts"):
            sb = int(entry_json["signal_bar_ts"])
            if trade_line == "nb2":
                self._acted_signal_bar_nb2[symbol] = sb
            elif trade_line == "nb3":
                self._acted_signal_bar_nb3[symbol] = sb
            else:
                self._acted_signal_bar[symbol] = sb
        elif config.em6_bybit_use_nw_entry() and isinstance(w, NwCandidateWatch):
            if trade_line == "nb3":
                self._acted_signal_bar_nb3[symbol] = w.signal_bar_ts
            else:
                self._acted_signal_bar[symbol] = w.signal_bar_ts
        if trade_line == "nb3":
            self._watch_nb3.pop(symbol, None)
            self._triple_stoch_watch_nb3.pop(symbol, None)
            self._quad_stoch_watch_nb3.pop(symbol, None)
        else:
            self._watch.pop(symbol, None)
            self._triple_stoch_watch.pop(symbol, None)
            self._quad_stoch_watch.pop(symbol, None)
        if trade_line == "nb1":
            self._schedule_entry_research_capture(
                tid,
                symbol=symbol,
                side=side,
                opened_at_ms=now_ms,
                entry_json=dict(entry_json or {}),
            )
        if config.em6_bybit_use_nw_entry():
            log.info(
                "em6 bybit OPEN %s %s NW·%s bar=%s notional=$%.2f trail−%.0f%% ROE",
                side,
                symbol,
                (w.cross if isinstance(w, NwCandidateWatch) else "?"),
                (w.signal_bar_ts if isinstance(w, NwCandidateWatch) else 0),
                notional,
                config.em6_bybit_trail_initial_roe(),
            )
        else:
            log.info(
                "em6 bybit OPEN %s %s notional=$%.2f margin=$%.2f stretch=%.2f trail−%.0f%% ROE",
                side,
                symbol,
                notional,
                margin,
                stretch,
                config.em6_bybit_trail_initial_roe(),
            )

    def _tick_candidates(
        self,
        states: dict[str, SymbolState],
        now_ms: int,
        on_exchange: set[str],
    ) -> None:
        if config.em6_bybit_use_nw_entry():
            self._tick_candidates_nw(states, now_ms, on_exchange)
            return
        for symbol, w in list(self._watch.items()):
            if symbol in self.open_trades or symbol in on_exchange:
                continue
            self._bootstrap_1m(states, symbol)
            state = states.setdefault(symbol, SymbolState(symbol))
            if not state.last_price and w.ema60 > 0:
                continue
            row = self._stretch_row_live(w, state, now_ms)
            if row is None:
                ema = float(w.ema60 or 0)
                price = float(state.last_price or 0)
                floor = config.EM6_BYBIT_STRETCH_FLOOR_PCT
                if ema > 0 and price > 0 and stretch_at_price(price, ema) + 1e-9 < floor:
                    self._watch.pop(symbol, None)
                continue
            _, side, stretch, ema = row
            w.ema60 = ema
            w.side = side
            price = float(state.last_price)
            closed_1m = self._last_closed_1m(state, now_ms)
            if w.tick(now_ms, stretch, price, ema, closed_1m):
                self._execute_open(symbol, state, side, now_ms, stretch)

    def _tick_candidates_nw(
        self,
        states: dict[str, SymbolState],
        now_ms: int,
        on_exchange: set[str],
    ) -> None:
        if config.em6_bybit_use_nw_smoother():
            return
        for symbol, w in list(self._watch.items()):
            if not isinstance(w, NwCandidateWatch):
                continue
            if symbol in self.open_trades or symbol in on_exchange:
                continue
            if now_ms < w.cooldown_until_ms:
                continue
            if self._acted_signal_bar.get(symbol) == w.signal_bar_ts:
                continue
            state = states.setdefault(symbol, SymbolState(symbol))
            if not state.last_price or state.last_price <= 0:
                state.last_price = w.close
            w.entry_attempts += 1
            self._execute_open(
                symbol,
                state,
                w.side,
                now_ms,
                0.0,
                entry_json={
                    "entry_mode": "nw_envelope",
                    "nw_tf": "60",
                    "signal_bar_ts": w.signal_bar_ts,
                    "cross": w.cross,
                    "close": w.close,
                    "nw_out": w.nw_out,
                    "nw_upper": w.nw_upper,
                    "nw_lower": w.nw_lower,
                    "nw_mae": w.nw_mae,
                    "bandwidth": w.bandwidth,
                    "mult": w.mult,
                },
            )

    def tick_open(self, states: dict[str, SymbolState], now_ms: int) -> None:
        """Открытые позиции: цена и trailing каждые EM6_BYBIT_OPEN_TICK_MS (1 с)."""
        if not self.broker.configured():
            return
        if self._conn is None:
            self.open()
        if self._last_open_ms >= 0 and now_ms - self._last_open_ms < config.EM6_BYBIT_OPEN_TICK_MS:
            return
        self._last_open_ms = now_ms
        self._drain_pending_entry_arrows(states, now_ms)
        try:
            pos_list = self.broker.linear_positions()
            by_sym = {p["symbol"]: p for p in pos_list}
        except Exception:
            log.exception("em6 bybit tick_open positions")
            by_sym = {}
            pos_list = []
        self._reconcile_exchange_positions(pos_list)
        self._sync_closures()
        if config.em6_bybit_use_nw_smoother() and self.open_trades:
            try:
                http = self._em6_async_http()
                self._run_nb1_m30_nw_line_exits(http, now_ms)
            except Exception:
                log.exception("em6 nb1 m30 NW line exit tick")
        for sym, live in list(self.open_trades.items()):
            st = states.get(sym)
            pos = by_sym.get(sym)
            self._update_live(live, st, exchange_pos=pos)

    def scan(self, states: dict[str, SymbolState], now_ms: int) -> dict[str, Any]:
        if not self.broker.configured():
            return {"type": BOARD_TYPE, "timestamp": now_ms, "data": self.view(now_ms)}
        if self._conn is None:
            self.open()
        self._drain_pending_entry_arrows(states, now_ms)
        try:
            wallet = self.broker.wallet_usdt()
            self._wallet_avail = float(wallet.get("available") or wallet.get("equity") or 0)
        except Exception:
            log.exception("em6 bybit wallet")

        try:
            on_exchange = {p["symbol"] for p in self.broker.linear_positions()}
        except Exception:
            log.exception("em6 bybit positions")
            on_exchange = set()

        if config.em6_bybit_use_nw_smoother():
            self._schedule_watch_scan_if_slot(states, now_ms)
            self._schedule_nb2_entry_scan_if_slot(states, now_ms)
            self._schedule_entry_scan_if_slot(states, now_ms)
            self._schedule_nb3_entry_scan_if_slot(states, now_ms)
        elif config.em6_bybit_use_nw_entry():
            self._schedule_universe_scan(states, now_ms)
        elif self._last_universe_ms < 0 or now_ms - self._last_universe_ms >= config.EM6_BYBIT_UNIVERSE_SCAN_MS:
            self._last_universe_ms = now_ms
            self._refresh_universe(states, now_ms)

        if self._last_peak_ms < 0 or now_ms - self._last_peak_ms >= config.EM6_BYBIT_PEAK_TICK_MS:
            self._last_peak_ms = now_ms
            self._update_peaks(states, now_ms)

        if self._last_candidate_ms < 0 or now_ms - self._last_candidate_ms >= config.EM6_BYBIT_CANDIDATE_TICK_MS:
            self._last_candidate_ms = now_ms
            self._tick_candidates(states, now_ms, on_exchange)

        sync_gap = (
            config.EM6_BYBIT_JOURNAL_SYNC_MS_PENDING
            if self._journal_has_pending_sync()
            else config.EM6_BYBIT_JOURNAL_SYNC_MS
        )
        if self._last_journal_sync_ms < 0 or now_ms - self._last_journal_sync_ms >= sync_gap:
            self._last_journal_sync_ms = now_ms
            self._sync_closed_journal_from_exchange()

        if now_ms - self._last_status_log_ms >= 120_000:
            self._last_status_log_ms = now_ms
            log.info(
                "NW Bybit: претендентов %s, открыто %s (max %s), avail $%.0f",
                len(self._watch),
                len(self.open_trades),
                config.em6_bybit_max_open_trades(),
                self._wallet_avail,
            )
        return {"type": BOARD_TYPE, "timestamp": now_ms, "data": self.view(now_ms)}

    def view(self, now_ms: int) -> dict[str, Any]:
        wallet = {"equity": 0.0, "available": 0.0}
        positions: list[dict[str, Any]] = []
        if self.broker.configured():
            try:
                wallet = self.broker.wallet_usdt()
            except Exception:
                pass
            try:
                from signal_engine.live.em6_bybit.board import _linear_positions_with_retry

                positions = _linear_positions_with_retry(self.broker)
            except Exception:
                log.exception("em6 bybit view positions")
                positions = []
        hints = list(self.open_trades.keys())
        closed = load_closed_for_dashboard(
            self.broker, symbol_hints=hints, limit=500
        )
        if config.em6_nb3_enabled():
            from signal_engine.live.em6_bybit.nb3_stats import nb3_closed_rows

            closed = list(closed) + nb3_closed_rows(limit=400)
        from signal_engine.live.em6_bybit import board as em6_board

        engine_open_meta: list[dict[str, Any]] = []
        for sym, live in self.open_trades.items():
            ej = live.entry_json if isinstance(live.entry_json, dict) else {}
            if isinstance(live.entry_json, str) and live.entry_json.strip():
                try:
                    ej = json.loads(live.entry_json)
                except json.JSONDecodeError:
                    ej = {}
            engine_open_meta.append(
                {
                    "symbol": sym,
                    "side": live.side,
                    "opened_at": live.opened_at,
                    "entry_order_id": live.entry_order_id,
                    "entry_price": live.entry_price,
                    "entry_json": ej,
                    "strategy_line": getattr(live, "trade_line", "nb1"),
                }
            )
        journal_opens = (
            em6_board._open_rows_from_journal_db()
            + em6_board._open_rows_from_nb2_journal_db()
        )
        merged_meta = em6_board._combine_engine_and_journal_opens(
            engine_open_meta, journal_opens
        )
        ex_open = (
            em6_board._open_rows_from_positions(positions) if positions else []
        )
        open_rows: list[dict[str, Any]] = em6_board._merge_open_with_engine(
            ex_open, merged_meta
        )
        journal_by_sym = {
            str(r.get("symbol") or ""): r for r in journal_opens if r.get("symbol")
        }
        for row in open_rows:
            sym = str(row.get("symbol") or "")
            j_ent = float((journal_by_sym.get(sym) or {}).get("entry_price") or 0)
            ex_ent = float(row.get("entry_price") or 0)
            if not em6_board._open_entry_prices_aligned(ex_ent, j_ent):
                em6_board._recompute_open_excursion_from_exchange_row(row)
        if not open_rows and self.open_trades:
            for live in self.open_trades.values():
                open_rows.append(
                    {
                        "id": live.id,
                        "symbol": live.symbol,
                        "side": live.side,
                        "variant": "em6_bybit",
                        "entry_price": live.entry_price,
                        "margin": live.margin,
                        "leverage": live.leverage,
                        "qty": live.qty,
                        "stop_price": live.stop_price,
                        "best_price": live.best_price,
                        "worst_price": live.worst_price,
                        "max_roe": self._max_roe(live),
                        "min_roe": self._min_roe(live),
                        "opened_at": live.opened_at,
                        "exchange_stop": live.last_exchange_stop,
                        "ema60": live.ema60,
                        "grid_levels": live.grid_levels,
                        "trail_roe_pct": live.last_trail_roe_pct
                        or em6_bybit_active_trail_roe_pct(
                            self._current_roe(live, None)
                        ),
                        "notional_usd": round(live.qty * live.entry_price, 2),
                        "source": "local",
                    }
                )
        unrealized_total = sum(float(r.get("unrealised_pnl") or 0) for r in open_rows)

        from signal_engine.live.em6_bybit.board import (
            row_is_nb2_trade,
            row_is_nb3_trade,
        )

        nb1_open_rows = [
            r for r in open_rows if not row_is_nb2_trade(r) and not row_is_nb3_trade(r)
        ]
        nb2_open_rows = [r for r in open_rows if row_is_nb2_trade(r)]
        nb3_open_rows = (
            [r for r in open_rows if row_is_nb3_trade(r)]
            if config.em6_nb3_enabled()
            else []
        )
        unreal_nb1 = sum(float(r.get("unrealised_pnl") or 0) for r in nb1_open_rows)
        unreal_nb2 = sum(float(r.get("unrealised_pnl") or 0) for r in nb2_open_rows)
        unreal_nb3 = sum(float(r.get("unrealised_pnl") or 0) for r in nb3_open_rows)

        closed_nb1 = [
            r for r in closed if not row_is_nb2_trade(r) and not row_is_nb3_trade(r)
        ]
        closed_nb1_stats = filter_nb1_closed_for_stats(closed_nb1)
        closed_nb2_raw = (
            [r for r in closed if row_is_nb2_trade(r)]
            if config.em6_nb2_enabled()
            else []
        )
        closed_nb2 = filter_nb2_closed_for_stats(closed_nb2_raw)
        closed_nb3_raw = (
            [r for r in closed if row_is_nb3_trade(r)]
            if config.em6_nb3_enabled()
            else []
        )
        from signal_engine.live.em6_bybit.nb3_stats import (
            filter_nb3_closed_for_stats,
            nb3_summary_stats,
            resolve_nb3_stats_since_ms,
        )

        closed_nb3 = filter_nb3_closed_for_stats(closed_nb3_raw)
        closed_stats = summary_from_closed(closed_nb1_stats)
        nb1_closed_brk = closed_rows_breakdown(closed_nb1_stats)
        nb2_closed_brk = closed_rows_breakdown(closed_nb2) if config.em6_nb2_enabled() else {}
        nb2_stats = nb2_summary_stats(closed_nb2) if config.em6_nb2_enabled() else {}
        nb3_stats = nb3_summary_stats(closed_nb3) if config.em6_nb3_enabled() else {}
        wallet_bal = round(float(wallet.get("wallet_balance_usdt") or 0), 2)
        equity = wallet_bal + unrealized_total
        nb2_on = config.em6_nb2_enabled()
        nb3_on = config.em6_nb3_enabled()
        closed_all_lines = closed_nb1 + (closed_nb2 if nb2_on else [])
        if nb3_on:
            closed_all_lines = closed_all_lines + closed_nb3
        unreal_for_global = unrealized_total if nb2_on else unreal_nb1
        closed_from_exchange = any(
            str(r.get("source") or "") == "bybit" for r in closed_all_lines
        )
        period_u0 = ensure_period_unreal_snapshots(unreal_for_global, now_ms=now_ms)
        snap_period_unreal_open = period_u0
        perf = performance_periods(
            closed_all_lines,
            wallet_usdt=wallet_bal,
            unrealized=unreal_for_global,
            now_ms=now_ms,
            stats_epoch_ms=resolve_stats_since_ms(),
            wallet_baseline_usd=resolve_wallet_baseline_usd(),
            wallet_equity_usd=equity,
            period_unreal_open=period_u0,
        )
        period_u0_nb1 = ensure_period_unreal_snapshots(
            unreal_nb1, now_ms=now_ms, scope="nb1"
        )
        perf_nb1 = performance_periods(
            closed_nb1_stats,
            wallet_usdt=wallet_bal,
            unrealized=unreal_nb1,
            now_ms=now_ms,
            stats_epoch_ms=resolve_stats_since_ms(),
            wallet_equity_usd=equity,
            period_unreal_open=period_u0_nb1,
        )
        perf_nb2 = {}
        if config.em6_nb2_enabled():
            period_u0_nb2 = ensure_period_unreal_snapshots(
                unreal_nb2, now_ms=now_ms, scope="nb2"
            )
            perf_nb2 = performance_periods(
                closed_nb2,
                wallet_usdt=wallet_bal,
                unrealized=unreal_nb2,
                now_ms=now_ms,
                stats_epoch_ms=resolve_nb2_stats_since_ms(),
                wallet_equity_usd=equity,
                period_unreal_open=period_u0_nb2,
            )
        perf_nb3 = {}
        if nb3_on:
            period_u0_nb3 = ensure_period_unreal_snapshots(
                unreal_nb3, now_ms=now_ms, scope="nb3"
            )
            perf_nb3 = performance_periods(
                closed_nb3,
                wallet_usdt=wallet_bal,
                unrealized=unreal_nb3,
                now_ms=now_ms,
                stats_epoch_ms=resolve_nb3_stats_since_ms(),
                wallet_equity_usd=equity,
                period_unreal_open=period_u0_nb3,
            )
        n_closed = int(closed_stats["closed_trades"]) + (
            int(nb2_stats.get("closed_trades") or 0) if nb2_on else 0
        ) + (int(nb3_stats.get("closed_trades") or 0) if nb3_on else 0)
        total_pnl_closed = round(
            float(closed_stats.get("total_pnl_closed") or 0)
            + (float(nb2_stats.get("total_pnl_closed") or 0) if nb2_on else 0)
            + (float(nb3_stats.get("total_pnl_closed") or 0) if nb3_on else 0),
            2,
        )
        baseline_usd = resolve_wallet_baseline_usd()
        session_pnl = (
            round(equity - float(baseline_usd), 2)
            if baseline_usd is not None and baseline_usd > 0
            else None
        )
        cand_rows = []
        by_column: dict[str, list[dict]] = {}
        with self._universe_lock:
            scan_in_progress = (
                self._universe_scan_running
                or self._entry_scan_running
                or self._nb2_entry_scan_running
            )
            watch_scan = self._universe_scan_running
            last_watch = list(self._last_universe_watch.values())
            nb1_phases = self._nb1_watch_phases("nb1")
            live_stoch = [
                w
                for w in self._watch.values()
                if w.symbol not in self.open_trades
                and isinstance(w, NwCandidateWatch)
                and w.phase in nb1_phases
            ]
            if live_stoch:
                watch_snapshot = list(live_stoch)
            elif scan_in_progress and last_watch:
                watch_snapshot = last_watch
            elif last_watch:
                watch_snapshot = last_watch
            else:
                watch_snapshot = []
            live_watch = live_stoch
            watch_found = self._watch_scan_found
            watch_universe = self._watch_scan_universe
        watch_stale = (
            scan_in_progress
            and not watch_scan
            and not live_watch
            and bool(watch_snapshot)
        )
        if config.em6_bybit_use_nw_entry() or config.em6_bybit_use_nw_smoother():
            from signal_engine.live.em6_bybit.nw_entry_filters import sort_candidates_by_stoch

            for w in watch_snapshot:
                if hasattr(w, "to_view"):
                    v = w.to_view()
                    if self._skip_stale_candidate_view(v):
                        continue
                    col = v.get("stretch_column") or "NW"
                    cand_rows.append(v)
                    by_column.setdefault(col, []).append(v)
            cand_rows = sort_candidates_by_stoch(cand_rows)
            for col in list(by_column.keys()):
                by_column[col] = sort_candidates_by_stoch(by_column[col])
        else:
            for w in sorted(watch_snapshot, key=lambda x: x.last_stretch, reverse=True):  # type: ignore[union-attr]
                v = w.to_view()
                col = stretch_column_label(w.last_stretch)  # type: ignore[union-attr]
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
            for label in sorted(
                by_column.keys(),
                key=_stretch_col_sort_key,
                reverse=True,
            )
        ]
        opposite_rows: list[dict[str, Any]] = []
        opposite_columns: list[dict[str, Any]] = []
        volume_stair_rows: list[dict[str, Any]] = []
        volume_stair_columns: list[dict[str, Any]] = []
        h1_reclaim_long_rows: list[dict[str, Any]] = []
        h1_reclaim_long_columns: list[dict[str, Any]] = []
        h1_reclaim_short_rows: list[dict[str, Any]] = []
        h1_reclaim_short_columns: list[dict[str, Any]] = []
        amplitude_expand_rows: list[dict[str, Any]] = []
        amplitude_expand_columns: list[dict[str, Any]] = []
        amplitude_contract_rows: list[dict[str, Any]] = []
        amplitude_contract_columns: list[dict[str, Any]] = []
        m30_pri_short_rows: list[dict[str, Any]] = []
        m30_pri_short_columns: list[dict[str, Any]] = []
        m30_pri_long_rows: list[dict[str, Any]] = []
        m30_pri_long_columns: list[dict[str, Any]] = []
        if (
            config.em6_bybit_use_nw_smoother()
            and config.em6_bybit_nb1_opposite_pretender_monitor_enabled()
        ):
            from signal_engine.live.em6_bybit.nw_entry_filters import (
                sort_candidates_by_stoch,
            )

            with self._universe_lock:
                opp_watch = (
                    list(self._watch_opposite_nb1.values())
                    if self._watch_opposite_nb1
                    else list(self._last_opposite_watch_nb1.values())
                )
            for w in opp_watch:
                if not hasattr(w, "to_view"):
                    continue
                v = w.to_view()
                if self._skip_stale_candidate_view(v):
                    continue
                v["strategy_line"] = "nb1"
                v["opposite_pretender"] = True
                opposite_rows.append(v)
            opposite_rows = sort_candidates_by_stoch(opposite_rows)
            long_pos = [
                r
                for r in opposite_rows
                if str((r.get("entry_json") or {}).get("open_position_side") or "")
                == "long"
            ]
            short_pos = [
                r
                for r in opposite_rows
                if str((r.get("entry_json") or {}).get("open_position_side") or "")
                == "short"
            ]
            opposite_columns = [
                {
                    "label": "поз. LONG · претенд. SHORT",
                    "candidates": sort_candidates_by_stoch(long_pos),
                },
                {
                    "label": "поз. SHORT · претенд. LONG",
                    "candidates": sort_candidates_by_stoch(short_pos),
                },
            ]
        if config.em6_bybit_m30_ema200_priority_enabled():
            from signal_engine.live.em6_bybit.m30_ema200_priority_watch import (
                filter_h1_ema200_panel_rows,
            )

            with self._universe_lock:
                ps = filter_h1_ema200_panel_rows(
                    list(self._m30_ema200_priority_short)
                )
                pl = filter_h1_ema200_panel_rows(
                    list(self._m30_ema200_priority_long)
                )
            for v in ps:
                if self._skip_stale_candidate_view(v):
                    continue
                if v.get("symbol") in self.open_trades:
                    continue
                m30_pri_short_rows.append(v)
            for v in pl:
                if self._skip_stale_candidate_view(v):
                    continue
                if v.get("symbol") in self.open_trades:
                    continue
                m30_pri_long_rows.append(v)
            m30_pri_short_columns = [
                {
                    "label": "EMA200 4h ↓ · шорт-зона",
                    "candidates": m30_pri_short_rows,
                }
            ]
            m30_pri_long_columns = [
                {
                    "label": "EMA200 4h ↑ · лонг-зона",
                    "candidates": m30_pri_long_rows,
                }
            ]
            ema_panel_symbols = {
                str(r.get("symbol") or "")
                for r in m30_pri_short_rows + m30_pri_long_rows
                if r.get("symbol")
            }
            if ema_panel_symbols:
                from signal_engine.live.em6_bybit.nw_entry_filters import (
                    sort_candidates_by_stoch,
                )

                cand_rows = [
                    r
                    for r in cand_rows
                    if str(r.get("symbol") or "") not in ema_panel_symbols
                ]
                for col_label in list(by_column.keys()):
                    by_column[col_label] = [
                        r
                        for r in by_column[col_label]
                        if str(r.get("symbol") or "") not in ema_panel_symbols
                    ]
                cand_rows = sort_candidates_by_stoch(cand_rows)
                for col_label in list(by_column.keys()):
                    by_column[col_label] = sort_candidates_by_stoch(
                        by_column[col_label]
                    )
                columns = [
                    {"label": label, "candidates": by_column[label]}
                    for label in sorted(
                        by_column.keys(),
                        key=_stretch_col_sort_key,
                        reverse=True,
                    )
                ]
        if config.em6_bybit_m15_volume_stair_enabled():
            with self._universe_lock:
                vol_snap = list(self._volume_stair_candidates)
            for v in vol_snap:
                if self._skip_stale_candidate_view(v):
                    continue
                if v.get("symbol") in self.open_trades:
                    continue
                volume_stair_rows.append(v)
            long_vol = [r for r in volume_stair_rows if r.get("side") == "long"]
            short_vol = [r for r in volume_stair_rows if r.get("side") == "short"]

            def _vol_rank(r: dict[str, Any]) -> float:
                ej = r.get("entry_json") or {}
                return float(ej.get("vol_stair_bars") or 0)

            long_vol.sort(key=_vol_rank, reverse=True)
            short_vol.sort(key=_vol_rank, reverse=True)
            volume_stair_columns = [
                {"label": "VOL ▲ long", "candidates": long_vol},
                {"label": "VOL ▼ short", "candidates": short_vol},
            ]
        if config.em6_bybit_h1_ema200_reclaim_monitor_enabled():
            with self._universe_lock:
                rl_snap = list(self._h1_ema200_reclaim_long)
                rs_snap = list(self._h1_ema200_reclaim_short)

            def _reclaim_row(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
                out: list[dict[str, Any]] = []
                for v in raw:
                    if self._skip_stale_candidate_view(v):
                        continue
                    out.append(v)
                return out

            h1_reclaim_long_rows = _reclaim_row(rl_snap)
            h1_reclaim_short_rows = _reclaim_row(rs_snap)

            def _reclaim_sort(r: dict[str, Any]) -> int:
                return int((r.get("entry_json") or {}).get("h1_reclaim_ms_since_cross") or 10**9)

            h1_reclaim_long_rows.sort(key=_reclaim_sort)
            h1_reclaim_short_rows.sort(key=_reclaim_sort)
            h1_reclaim_long_columns = [
                {"label": "EMA200 H1 ↑ · только LONG", "candidates": h1_reclaim_long_rows}
            ]
            h1_reclaim_short_columns = [
                {"label": "EMA200 H1 ↓ · только SHORT", "candidates": h1_reclaim_short_rows}
            ]
        if config.em6_bybit_m15_amplitude_monitor_enabled():
            with self._universe_lock:
                amp_exp_snap = list(self._amplitude_expand_candidates)
                amp_con_snap = list(self._amplitude_contract_candidates)

            def _amp_rows(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
                out: list[dict[str, Any]] = []
                for v in raw:
                    if self._skip_stale_candidate_view(v):
                        continue
                    out.append(v)
                return out

            amplitude_expand_rows = _amp_rows(amp_exp_snap)
            amplitude_contract_rows = _amp_rows(amp_con_snap)

            def _amp_ratio(r: dict[str, Any]) -> float:
                return float((r.get("entry_json") or {}).get("amp_ratio") or 0)

            long_exp = [
                r for r in amplitude_expand_rows if r.get("side") == "long"
            ]
            short_exp = [
                r for r in amplitude_expand_rows if r.get("side") == "short"
            ]
            long_con = [
                r for r in amplitude_contract_rows if r.get("side") == "long"
            ]
            short_con = [
                r for r in amplitude_contract_rows if r.get("side") == "short"
            ]
            long_exp.sort(key=_amp_ratio, reverse=True)
            short_exp.sort(key=_amp_ratio, reverse=True)
            long_con.sort(key=_amp_ratio)
            short_con.sort(key=_amp_ratio)
            amplitude_expand_columns = [
                {"label": "BODY+VOL ↑ · ▲ long", "candidates": long_exp},
                {"label": "BODY+VOL ↑ · ▼ short", "candidates": short_exp},
            ]
            amplitude_contract_columns = [
                {"label": "BODY+VOL ↓ · ▲ long", "candidates": long_con},
                {"label": "BODY+VOL ↓ · ▼ short", "candidates": short_con},
            ]
        triple_stoch_rows: list[dict[str, Any]] = []
        triple_stoch_columns: list[dict[str, Any]] = []
        if config.em6_bybit_use_nw_smoother():
            with self._universe_lock:
                triple_live = [
                    w
                    for w in self._triple_stoch_watch.values()
                    if w.symbol not in self.open_trades
                ]
                triple_snap = (
                    list(triple_live)
                    if triple_live
                    else list(self._last_triple_stoch_watch.values())
                )
            for w in triple_snap:
                if hasattr(w, "to_view"):
                    v = w.to_view()
                    if self._skip_stale_candidate_view(v):
                        continue
                    triple_stoch_rows.append(v)
            if config.em6_bybit_use_nw_smoother():
                from signal_engine.live.em6_bybit.nw_entry_filters import (
                    sort_candidates_by_stoch,
                )

                triple_stoch_rows = sort_candidates_by_stoch(triple_stoch_rows)
                long3 = [r for r in triple_stoch_rows if r.get("side") == "long"]
                short3 = [r for r in triple_stoch_rows if r.get("side") == "short"]
                triple_stoch_columns = [
                    {"label": "3TF ▲ long", "candidates": long3},
                    {"label": "3TF ▼ short", "candidates": short3},
                ]
        quad_stoch_rows: list[dict[str, Any]] = []
        quad_stoch_columns: list[dict[str, Any]] = []
        if config.em6_bybit_use_nw_smoother():
            with self._universe_lock:
                quad_live = [
                    w
                    for w in self._quad_stoch_watch.values()
                    if w.symbol not in self.open_trades
                ]
                quad_snap = (
                    list(quad_live)
                    if quad_live
                    else list(self._last_quad_stoch_watch.values())
                )
            for w in quad_snap:
                if hasattr(w, "to_view"):
                    v = w.to_view()
                    if self._skip_stale_candidate_view(v):
                        continue
                    quad_stoch_rows.append(v)
            if config.em6_bybit_use_nw_smoother():
                from signal_engine.live.em6_bybit.nw_entry_filters import (
                    sort_candidates_by_stoch,
                )

                quad_stoch_rows = sort_candidates_by_stoch(quad_stoch_rows)
                long4 = [r for r in quad_stoch_rows if r.get("side") == "long"]
                short4 = [r for r in quad_stoch_rows if r.get("side") == "short"]
                quad_stoch_columns = [
                    {"label": "4TF ▲ long", "candidates": long4},
                    {"label": "4TF ▼ short", "candidates": short4},
                ]
        nb2_cand_rows: list[dict[str, Any]] = []
        nb2_columns: list[dict[str, Any]] = []
        nb2_queue_syms: set[str] = set()
        if config.em6_nb2_enabled():
            open_syms = set(self.open_trades.keys())
            for row in m30_pri_short_rows + m30_pri_long_rows:
                sym = row.get("symbol")
                if sym and sym not in open_syms:
                    nb2_queue_syms.add(str(sym))
        if config.em6_bybit_use_nw_smoother():
            arrow_try = config.em6_bybit_entry_arrow_try_intervals()
            arrow_lbl = "→".join(
                f"{iv}m" if iv.isdigit() else iv for iv in arrow_try
            )
            flat_cap = config.em6_bybit_flat_max_range_pct()
            move_h = config.em6_bybit_nb1_price_move_lookback_hours()
            move_sl = config.em6_bybit_nb1_price_move_min_pct()
            entry_note = (
                "вход выкл"
                if not config.em6_bybit_nb1_entry_allowed()
                else f"вход {arrow_lbl}"
            )
            label = (
                f"NB1 цена Δ≥{move_sl:g}%/{move_h:g}h · Bybit Demo · флэт M15≤{flat_cap:g}% · {entry_note}"
            )
        elif config.em6_bybit_use_nw_entry():
            label = "NW Envelope · Bybit Demo · 1h"
        else:
            label = "EMA6 Bybit Demo"
        snap_summary = {
                "label": label,
                "entry_mode": config.EM6_BYBIT_ENTRY_MODE,
                "wallet_usdt": wallet_bal,
                "wallet_equity": round(
                    float(wallet.get("equity_usdt") or wallet.get("equity") or 0)
                    or (wallet_bal + unrealized_total),
                    2,
                ),
                "wallet_available": round(wallet.get("available", 0), 2),
                "performance": perf,
                "period_unreal_open": snap_period_unreal_open,
                "margin_usd": config.em6_bybit_margin_usd(),
                "leverage": config.em6_bybit_leverage(),
                "notional_usd": round(
                    config.em6_bybit_margin_usd() * config.em6_bybit_leverage(), 2
                ),
                "open_trades": len(nb1_open_rows) + len(nb2_open_rows),
                "exchange_open_positions": len(positions) if positions else 0,
                "closed_trades": n_closed,
                "win_rate": closed_stats["win_rate"],
                "total_pnl_closed": total_pnl_closed,
                "session_pnl_usd": session_pnl,
                "wallet_baseline_usdt": baseline_usd,
                "total_unrealised_pnl": round(unrealized_total, 2),
                "nb1_pnl_closed": closed_stats.get("total_pnl_closed"),
                "nb2_pnl_closed": nb2_stats.get("total_pnl_closed"),
                "nb1_open_trades": len(nb1_open_rows),
                "nb2_open_trades": len(nb2_open_rows),
                "nb1_closed_trades": closed_stats.get("closed_trades"),
                "nb1_closed_trades_pending": nb1_closed_brk.get(
                    "closed_trades_pending", 0
                ),
                "nb2_closed_trades": nb2_stats.get("closed_trades"),
                "nb2_closed_trades_pending": nb2_closed_brk.get(
                    "closed_trades_pending", 0
                ),
                "closed_trades_pending": nb1_closed_brk.get(
                    "closed_trades_pending", 0
                ),
                "nb1_unrealised_pnl": round(unreal_nb1, 2),
                "nb2_unrealised_pnl": round(unreal_nb2, 2),
                "nb1_performance": perf_nb1,
                "nb1_period_unreal_open": period_u0_nb1,
                "nb2_performance": perf_nb2,
                "nb2_period_unreal_open": period_u0_nb2
                if config.em6_nb2_enabled()
                else None,
                "nb2_enabled": config.em6_nb2_enabled(),
                "nb3_enabled": config.em6_nb3_enabled(),
                "nb3_trading_enabled": config.em6_nb3_trading_enabled(),
                "bybit_trading_enabled": config.em6_bybit_trading_enabled(),
                "nb1_entry_scan_enabled": config.em6_bybit_nb1_entry_scan_enabled(),
                "nb1_watch_scan_enabled": config.em6_bybit_nb1_watch_scan_enabled(),
                "nb1_entry_allowed": config.em6_bybit_nb1_entry_allowed(),
                "nb2_entry_arrow_interval": config.em6_nb2_entry_arrow_interval()
                if config.em6_nb2_enabled()
                else None,
                "nb3_pnl_closed": nb3_stats.get("total_pnl_closed"),
                "nb3_open_trades": len(nb3_open_rows) if nb3_on else 0,
                "nb3_closed_trades": nb3_stats.get("closed_trades"),
                "nb3_unrealised_pnl": round(unreal_nb3, 2) if nb3_on else 0,
                "nb3_performance": perf_nb3,
                "nb3_period_unreal_open": period_u0_nb3 if nb3_on else None,
                "nb2_queue_count": len(nb2_queue_syms),
                "watch_count": len(cand_rows),
                "m30_ema200_priority_short_count": len(m30_pri_short_rows),
                "m30_ema200_priority_long_count": len(m30_pri_long_rows),
                "volume_stair_count": len(volume_stair_rows),
                "h1_ema200_reclaim_long_count": len(h1_reclaim_long_rows),
                "h1_ema200_reclaim_short_count": len(h1_reclaim_short_rows),
                "amplitude_expand_count": len(amplitude_expand_rows),
                "amplitude_contract_count": len(amplitude_contract_rows),
                "triple_stoch_count": len(triple_stoch_rows),
                "quad_stoch_count": len(quad_stoch_rows),
                "universe_scan_in_progress": self._universe_scan_running,
                "scan_busy": scan_in_progress,
                "watch_scan_in_progress": self._universe_scan_running,
                "entry_scan_in_progress": self._entry_scan_running,
                "nb2_entry_scan_in_progress": self._nb2_entry_scan_running,
                "nb3_watch_scan_in_progress": False,
                "nb3_entry_scan_in_progress": self._nb3_entry_scan_running,
                "watch_list_stale": watch_stale,
                "watch_scan_progress": {
                    "found": watch_found,
                    "universe": watch_universe,
                    "batch_from": self._watch_batch_from,
                    "batch_to": self._watch_batch_to,
                }
                if watch_scan and watch_universe > 0
                else None,
                "last_universe_scan_ms": self._last_universe_done_ms
                if self._last_universe_done_ms >= 0
                else None,
                "last_entry_scan_ms": self._last_entry_done_ms
                if self._last_entry_done_ms >= 0
                else None,
                "max_open_trades": config.em6_bybit_max_open_trades(),
                "nw_universe_top": config.em6_bybit_nw_universe_top()
                if (
                    config.em6_bybit_use_nw_entry()
                    or config.em6_bybit_use_nw_smoother()
                )
                else None,
                "nw_bandwidth": config.em6_bybit_nw_bandwidth()
                if (
                    config.em6_bybit_use_nw_entry()
                    or config.em6_bybit_use_nw_smoother()
                )
                else None,
                "entry_arrow_interval": config.em6_bybit_entry_arrow_interval(),
                "entry_arrow_fallback_interval": config.em6_bybit_entry_arrow_fallback_interval(),
                "entry_arrow_try_intervals": list(
                    config.em6_bybit_entry_arrow_try_intervals()
                ),
                "stretch_floor_pct": config.EM6_BYBIT_STRETCH_FLOOR_PCT,
                "data_source": "bybit"
                if self.broker.configured() and closed_from_exchange
                else ("bybit_wallet" if self.broker.configured() else "local"),
                "closed_stats_source": closed_stats_source_from_rows(closed),
        }
        try:
            attach_wallet_equity_day_baseline(
                snap_summary, float(snap_summary["wallet_equity"]), now_ms=now_ms
            )
        except Exception:
            log.exception("em6 bybit: equity day baseline")
        nb3_panel: dict[str, Any] = {}
        if nb3_on:
            b3 = nb1_line_bundle(self, "nb3")
            nb3_panel = build_nb1_like_candidate_panels(
                watch_map=b3.watch,
                triple_map=b3.triple,
                quad_map=b3.quad,
                last_universe=b3.last_universe,
                last_triple=b3.last_triple,
                last_quad=b3.last_quad,
                open_symbols=set(self.open_trades.keys()),
                skip_stale=self._skip_stale_candidate_view,
                strategy_line="nb3",
            )
        return {
            "summary": snap_summary,
            "candidates": cand_rows,
            "candidate_columns": columns,
            "opposite_candidates": opposite_rows,
            "opposite_candidate_columns": opposite_columns,
            "m30_ema200_priority_short_candidates": m30_pri_short_rows,
            "m30_ema200_priority_short_candidate_columns": m30_pri_short_columns,
            "m30_ema200_priority_long_candidates": m30_pri_long_rows,
            "m30_ema200_priority_long_candidate_columns": m30_pri_long_columns,
            "h1_ema200_reclaim_long_candidates": h1_reclaim_long_rows,
            "h1_ema200_reclaim_long_candidate_columns": h1_reclaim_long_columns,
            "h1_ema200_reclaim_short_candidates": h1_reclaim_short_rows,
            "h1_ema200_reclaim_short_candidate_columns": h1_reclaim_short_columns,
            "volume_stair_candidates": volume_stair_rows,
            "volume_stair_candidate_columns": volume_stair_columns,
            "amplitude_expand_candidates": amplitude_expand_rows,
            "amplitude_expand_candidate_columns": amplitude_expand_columns,
            "amplitude_contract_candidates": amplitude_contract_rows,
            "amplitude_contract_candidate_columns": amplitude_contract_columns,
            "triple_stoch_candidates": triple_stoch_rows,
            "triple_stoch_columns": triple_stoch_columns,
            "quad_stoch_candidates": quad_stoch_rows,
            "quad_stoch_columns": quad_stoch_columns,
            "open_trades": nb1_open_rows,
            "closed_trades": closed_nb1_stats[:200],
            "nb2_candidates": nb2_cand_rows,
            "nb2_columns": nb2_columns,
            "nb2_open_trades": nb2_open_rows,
            "nb2_closed_trades": closed_nb2,
            "nb3_candidates": nb3_panel.get("candidates", []) if nb3_on else [],
            "nb3_candidate_columns": nb3_panel.get("candidate_columns", [])
            if nb3_on
            else [],
            "nb3_triple_stoch_candidates": nb3_panel.get("triple_stoch_candidates", [])
            if nb3_on
            else [],
            "nb3_triple_stoch_columns": nb3_panel.get("triple_stoch_columns", [])
            if nb3_on
            else [],
            "nb3_quad_stoch_candidates": nb3_panel.get("quad_stoch_candidates", [])
            if nb3_on
            else [],
            "nb3_quad_stoch_columns": nb3_panel.get("quad_stoch_columns", [])
            if nb3_on
            else [],
            "nb3_open_trades": nb3_open_rows if nb3_on else [],
            "nb3_closed_trades": closed_nb3[:200] if nb3_on else [],
        }
