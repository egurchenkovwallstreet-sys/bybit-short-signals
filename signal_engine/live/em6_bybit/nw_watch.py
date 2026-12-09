"""Претендент / сигнал NW Smoothers или Envelope на 1h."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import config
from signal_engine.live.em6_bybit.nadaraya_watson import NwArrowSignal, NwSignal


@dataclass
class NwCandidateWatch:
    symbol: str
    side: str
    since_ms: int
    signal_bar_ts: int
    cross: str
    close: float = 0.0
    nw_out: float = 0.0
    nw_upper: float = 0.0
    nw_lower: float = 0.0
    nw_mae: float = 0.0
    bandwidth: float = 8.0
    mult: float = 3.0
    cooldown_until_ms: int = 0
    entry_attempts: int = 0
    phase: str = "nw_armed"
    pending: bool = False
    entry_filters: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_signal(cls, sig: NwSignal, now_ms: int) -> NwCandidateWatch:
        return cls(
            symbol=sig.symbol,
            side=sig.side,
            since_ms=now_ms,
            signal_bar_ts=sig.bar_ts,
            cross=sig.kind,
            close=sig.close,
            nw_out=sig.out,
            nw_upper=sig.upper,
            nw_lower=sig.lower,
            nw_mae=sig.mae,
            bandwidth=sig.bandwidth,
            mult=sig.mult,
            phase="nw_armed",
            pending=False,
        )

    @classmethod
    def from_stoch(
        cls,
        cand: Any,
        now_ms: int,
        *,
        since_ms: int | None = None,
        phase: str = "stoch_watch",
    ) -> NwCandidateWatch:
        side = cand.side
        ef = dict(cand.entry_filters or {})
        arrow = "up" if side == "long" else "down"
        return cls(
            symbol=cand.symbol,
            side=side,
            since_ms=since_ms if since_ms is not None else now_ms,
            signal_bar_ts=0,
            cross=arrow,
            close=float(cand.close),
            nw_out=float(ef.get("nw_out") or 0),
            bandwidth=float(config.em6_bybit_nw_bandwidth()),
            phase=phase,
            pending=False,
            entry_filters=ef,
        )

    @classmethod
    def from_arrow(cls, sig: NwArrowSignal, now_ms: int) -> NwCandidateWatch:
        return cls(
            symbol=sig.symbol,
            side=sig.side,
            since_ms=now_ms,
            signal_bar_ts=sig.bar_ts,
            cross=sig.arrow,
            close=sig.close,
            nw_out=sig.nw_out,
            bandwidth=sig.bandwidth,
            phase="nw_pending" if sig.pending else "nw_armed",
            pending=sig.pending,
            entry_filters=dict(sig.entry_filters or {}),
        )

    def start_cooldown(self, now_ms: int, ms: int) -> None:
        self.cooldown_until_ms = now_ms + ms

    def to_view(self) -> dict[str, Any]:
        arrow_label = "▲" if self.cross in ("up", "lower", "long") else "▼"
        if self.side == "long":
            arrow_label = "▲"
        elif self.side == "short":
            arrow_label = "▼"
        if self.phase == "quad_stoch_watch":
            col = f"4TF·{arrow_label}"
        elif self.phase == "triple_stoch_watch":
            col = f"3TF·{arrow_label}"
        elif self.phase == "nb1_m15_pretender":
            col = f"M15·{arrow_label}"
        elif self.phase == "nb1_m30_pretender":
            col = f"M30·{arrow_label}"
        elif self.phase == "nb1_price_move_pretender":
            col = f"M30·{arrow_label}"
        elif self.phase == "nb1_opposite_pretender":
            open_side = str((self.entry_filters or {}).get("open_position_side") or "?")
            col = f"OPEN·{open_side}·M30·{arrow_label}"
        elif self.phase in (
            "nb1_h1_ema200_pretender",
            "nb1_m30_ema200_pretender",
        ):
            col = f"M15·{arrow_label}"
        elif self.phase in ("stoch_watch", "nb3_stoch_watch"):
            col = f"STOCH·{arrow_label}"
        else:
            col = f"NW·{arrow_label}"
        if self.pending:
            col += "·форм."
        return {
            "symbol": self.symbol,
            "side": self.side,
            "phase": self.phase,
            "signal_bar_ts": self.signal_bar_ts,
            "cross": self.cross,
            "close": round(self.close, 8),
            "nw_out": round(self.nw_out, 8),
            "nw_upper": round(self.nw_upper, 8),
            "nw_lower": round(self.nw_lower, 8),
            "nw_mae": round(self.nw_mae, 8),
            "bandwidth": self.bandwidth,
            "mult": self.mult,
            "since_ms": self.since_ms,
            "stretch_pct": 0.0,
            "stretch_column": col,
            "pending": self.pending,
            "entry_json": dict(self.entry_filters),
            "htf_ok": bool(
                self.entry_filters.get("htf_ok") or self.entry_filters.get("htf_would_ok")
            ),
            "stoch_ok": self.entry_filters.get("stoch_ok"),
            "stoch_k": self.entry_filters.get("stoch_k"),
            "stoch_d": self.entry_filters.get("stoch_d"),
            "stoch_d_m3": self.entry_filters.get("stoch_d_m3"),
            "stoch_d_m5": self.entry_filters.get("stoch_d_m5"),
            "stoch_d_m15": self.entry_filters.get("stoch_d_m15"),
            "stoch_d_m30": self.entry_filters.get("stoch_d_m30"),
            "stoch_d_60": self.entry_filters.get("stoch_d_60"),
            "stoch_d_240": self.entry_filters.get("stoch_d_240"),
        }