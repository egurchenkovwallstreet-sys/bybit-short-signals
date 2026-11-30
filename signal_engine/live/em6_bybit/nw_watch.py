"""Претендент EMA6 Bybit: сигнал Nadaraya–Watson на закрытии 1h."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from signal_engine.live.em6_bybit.nadaraya_watson import NwSignal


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
        )

    def start_cooldown(self, now_ms: int, ms: int) -> None:
        self.cooldown_until_ms = now_ms + ms

    def to_view(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "side": self.side,
            "phase": "nw_armed",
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
            "stretch_column": f"NW·{self.cross}",
        }