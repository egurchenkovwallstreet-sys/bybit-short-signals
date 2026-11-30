"""Nadaraya–Watson Envelope (LuxAlgo endpoint / non-repainting)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

Side = Literal["long", "short"]
CrossKind = Literal["upper", "lower"]


@dataclass(frozen=True)
class NwBarSnapshot:
    bar_ts: int
    close: float
    out: float
    upper: float
    lower: float
    mae: float


@dataclass(frozen=True)
class NwSignal:
    symbol: str
    side: Side
    kind: CrossKind
    bar_ts: int
    close: float
    out: float
    upper: float
    lower: float
    mae: float
    bandwidth: float
    mult: float

    def to_entry_json(self) -> dict:
        return {
            "entry_mode": "nw_envelope",
            "nw_tf": "60",
            "signal_bar_ts": self.bar_ts,
            "cross": self.kind,
            "close": self.close,
            "nw_out": self.out,
            "nw_upper": self.upper,
            "nw_lower": self.lower,
            "nw_mae": self.mae,
            "bandwidth": self.bandwidth,
            "mult": self.mult,
        }


def _gauss_weights(h: float, window: int) -> np.ndarray:
    i = np.arange(window, dtype=float)
    return np.exp(-(i**2) / (h * h * 2.0))


def nw_envelope_series(
    closes: np.ndarray,
    *,
    h: float = 8.0,
    mult: float = 3.0,
    window: int = 500,
    mae_len: int = 499,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Endpoint NW: out, mae (unscaled), upper, lower aligned to closes."""
    n = len(closes)
    out = np.full(n, np.nan)
    upper = np.full(n, np.nan)
    lower = np.full(n, np.nan)
    if n < window:
        return out, upper, lower, np.full(n, np.nan)
    w = _gauss_weights(h, window)
    den = w.sum()
    for t in range(window - 1, n):
        segment = closes[t - window + 1 : t + 1][::-1]
        out[t] = float(np.dot(segment, w) / den)
    mae = np.full(n, np.nan)
    abs_dev = np.abs(closes - out)
    mae_start = window - 1 + mae_len - 1
    for t in range(mae_start, n):
        chunk = abs_dev[t - mae_len + 1 : t + 1]
        if np.any(np.isnan(chunk)):
            continue
        mae[t] = float(np.mean(chunk))
    band = mae * mult
    upper = out + band
    lower = out - band
    return out, upper, lower, mae


def cross_on_last_closed_bar(
    closes: list[float],
    timestamps: list[int],
    *,
    h: float,
    mult: float,
    window: int,
) -> tuple[NwBarSnapshot | None, Side | None, CrossKind | None]:
    """Cross between last two *closed* bars (caller passes closed bars only)."""
    if len(closes) < window + 499 + 2:
        return None, None, None
    arr = np.asarray(closes, dtype=float)
    out, upper, lower, mae = nw_envelope_series(arr, h=h, mult=mult, window=window)
    i = len(arr) - 1
    j = i - 1
    if any(np.isnan(x) for x in (out[i], out[j], upper[i], upper[j], lower[i], lower[j])):
        return None, None, None
    c_i, c_j = arr[i], arr[j]
    snap = NwBarSnapshot(
        bar_ts=int(timestamps[i]),
        close=float(c_i),
        out=float(out[i]),
        upper=float(upper[i]),
        lower=float(lower[i]),
        mae=float(mae[i]),
    )
    if c_i > upper[i] and c_j <= upper[j]:
        return snap, "short", "upper"
    if c_i < lower[i] and c_j >= lower[j]:
        return snap, "long", "lower"
    return snap, None, None