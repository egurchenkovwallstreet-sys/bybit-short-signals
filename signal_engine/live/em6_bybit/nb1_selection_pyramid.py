"""Пирамида отбора NB1: счётчики watch/entry и списки символов для UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MAX_SYMBOLS_PER_STAGE = 14
MAX_DROP_REASONS = 6

WATCH_STEPS: list[tuple[str, str]] = [
    ("universe", "Вселенная (топ turnover)"),
    ("pass_flat", "Не флэт M15"),
    ("pass_m30_zone", "Зона %D M30 (20/80)"),
    ("pass_m30_ema", "EMA M30 (стек)"),
    ("pretender", "Претендент watch"),
]

ENTRY_STEPS: list[tuple[str, str]] = [
    ("entry_scanned", "Entry scan (watch)"),
    ("entry_pret_ok", "Претендент на входе"),
    ("entry_m5_signal", "NW M5 + ≤5 мин"),
    ("entry_open_signal", "Сигнал к открытию"),
]

CHART_STAGES = ("pass_flat", "pass_m30_zone", "pass_m30_ema")

REASON_LABELS: dict[str, str] = {
    "no_klines_m15": "Нет свечей M15",
    "warmup_m15": "Прогрев M15",
    "flat_m15": "Флэт M15",
    "no_klines_m30": "Нет свечей M30",
    "warmup_m30": "Прогрев M30",
    "m30_stoch_mid": "%D M30 вне 20/80",
    "m30_long_ema_stack": "EMA long M30",
    "m30_short_ema_stack": "EMA short M30",
    "m30_warmup": "EMA прогрев M30",
    "ema_warmup": "EMA прогрев",
    "m30_stoch_zone": "Зона M30",
    "m30_stoch_kd": "K vs D M30",
    "no_klines_entry": "Нет свечей (entry)",
    "no_m5_arrow": "Нет NW M5",
    "signal_too_old": "Сигнал >5 мин",
    "entry_pret_fail": "Претендент fail",
}


def _sym_row(
    symbol: str,
    *,
    side: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {"symbol": symbol}
    if side:
        row["side"] = side
    if extra:
        row.update(extra)
    return row


@dataclass
class Nb1PyramidBatch:
    counts: dict[str, int] = field(default_factory=dict)
    dropouts: dict[str, int] = field(default_factory=dict)
    symbols: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def bump(self, step: str, n: int = 1) -> None:
        self.counts[step] = int(self.counts.get(step, 0)) + n

    def drop(self, reason: str, n: int = 1) -> None:
        self.dropouts[reason] = int(self.dropouts.get(reason, 0)) + n

    def add_symbol(self, stage: str, row: dict[str, Any]) -> None:
        if stage not in CHART_STAGES:
            return
        lst = self.symbols.setdefault(stage, [])
        sym = str(row.get("symbol") or "")
        if not sym or any(x.get("symbol") == sym for x in lst):
            return
        if len(lst) >= MAX_SYMBOLS_PER_STAGE:
            return
        lst.append(row)


@dataclass
class Nb1PyramidState:
    watch_started_ms: int = 0
    watch_completed_ms: int = 0
    entry_updated_ms: int = 0
    watch_counts: dict[str, int] = field(default_factory=dict)
    watch_dropouts: dict[str, int] = field(default_factory=dict)
    watch_symbols: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    entry_counts: dict[str, int] = field(default_factory=dict)
    entry_dropouts: dict[str, int] = field(default_factory=dict)
    last_entry_bar_ms: int | None = None

    def begin_watch_cycle(self, now_ms: int) -> None:
        self.watch_started_ms = now_ms
        self.watch_completed_ms = 0
        self.watch_counts = {}
        self.watch_dropouts = {}
        self.watch_symbols = {s: [] for s in CHART_STAGES}

    def merge_watch_batch(self, batch: Nb1PyramidBatch) -> None:
        for k, v in batch.counts.items():
            self.watch_counts[k] = int(self.watch_counts.get(k, 0)) + int(v)
        for k, v in batch.dropouts.items():
            self.watch_dropouts[k] = int(self.watch_dropouts.get(k, 0)) + int(v)
        for stage, rows in batch.symbols.items():
            dst = self.watch_symbols.setdefault(stage, [])
            seen = {x.get("symbol") for x in dst}
            for row in rows:
                sym = row.get("symbol")
                if sym in seen or len(dst) >= MAX_SYMBOLS_PER_STAGE:
                    continue
                dst.append(row)
                seen.add(sym)

    def finish_watch_cycle(self, now_ms: int) -> None:
        self.watch_completed_ms = now_ms

    def apply_entry_stats(self, stats: dict[str, Any], now_ms: int) -> None:
        self.entry_updated_ms = now_ms
        self.last_entry_bar_ms = stats.get("bar_open_ms")
        self.entry_counts = dict(stats.get("counts") or {})
        self.entry_dropouts = dict(stats.get("dropouts") or {})

    def to_snapshot(self) -> dict[str, Any]:
        def _top_drop(d: dict[str, int]) -> list[dict[str, Any]]:
            items = sorted(d.items(), key=lambda x: (-x[1], x[0]))[:MAX_DROP_REASONS]
            return [
                {
                    "reason": k,
                    "label": REASON_LABELS.get(k, k),
                    "count": v,
                }
                for k, v in items
                if v > 0
            ]

        watch_steps = []
        prev = 0
        for step_id, label in WATCH_STEPS:
            n = int(self.watch_counts.get(step_id, 0))
            dropped = max(0, prev - n) if step_id != "universe" else 0
            watch_steps.append(
                {
                    "id": step_id,
                    "label": label,
                    "count": n,
                    "dropped_from_prev": dropped,
                }
            )
            if step_id != "universe":
                prev = n
            else:
                prev = n

        entry_steps = []
        prev_e = 0
        for step_id, label in ENTRY_STEPS:
            n = int(self.entry_counts.get(step_id, 0))
            dropped = max(0, prev_e - n) if step_id != "entry_scanned" else 0
            entry_steps.append(
                {
                    "id": step_id,
                    "label": label,
                    "count": n,
                    "dropped_from_prev": dropped,
                }
            )
            prev_e = n

        chart_panels = []
        for stage in CHART_STAGES:
            title = next(l for sid, l in WATCH_STEPS if sid == stage)
            chart_panels.append(
                {
                    "stage": stage,
                    "title": title,
                    "count": int(self.watch_counts.get(stage, 0)),
                    "symbols": list(self.watch_symbols.get(stage) or []),
                }
            )

        return {
            "watch_started_ms": self.watch_started_ms or None,
            "watch_completed_ms": self.watch_completed_ms or None,
            "entry_updated_ms": self.entry_updated_ms or None,
            "last_entry_bar_ms": self.last_entry_bar_ms,
            "watch_steps": watch_steps,
            "watch_dropouts": _top_drop(self.watch_dropouts),
            "entry_steps": entry_steps,
            "entry_dropouts": _top_drop(self.entry_dropouts),
            "chart_panels": chart_panels,
        }