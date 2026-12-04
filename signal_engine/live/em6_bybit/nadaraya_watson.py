"""Nadaraya–Watson: Envelope (endpoint) и Smoothers (стрелки, endpoint на закрытом баре)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

Side = Literal["long", "short"]
CrossKind = Literal["upper", "lower"]
ArrowKind = Literal["up", "down"]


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


@dataclass(frozen=True)
class NwArrowSignal:
    """Сигнал NW Smoothers: смена наклона оценщика (как стрелка Vela)."""

    symbol: str
    side: Side
    arrow: ArrowKind
    bar_ts: int
    close: float
    nw_out: float
    bandwidth: float
    pending: bool
    entry_filters: dict[str, Any] = field(default_factory=dict)

    def to_entry_json(self) -> dict:
        tf = str((self.entry_filters or {}).get("signal_tf") or "60")
        out = {
            "entry_mode": "nw_smoother",
            "nw_tf": tf,
            "signal_tf": tf,
            "signal_bar_ts": self.bar_ts,
            "arrow": self.arrow,
            "close": self.close,
            "nw_out": self.nw_out,
            "bandwidth": self.bandwidth,
            "pending": self.pending,
        }
        if self.entry_filters:
            out["nw_entry_filters"] = dict(self.entry_filters)
        return out


def _gauss_weights(h: float, window: int) -> np.ndarray:
    i = np.arange(window, dtype=float)
    return np.exp(-(i**2) / (h * h * 2.0))


def nw_repaint_series(
    closes: np.ndarray,
    *,
    h: float = 8.0,
    span: int = 500,
) -> np.ndarray:
    """Repainting NW (LuxAlgo / Vela): симметричное ядро, бары с обеих сторон."""
    n = len(closes)
    out = np.full(n, np.nan)
    if n < 3:
        return out
    span = max(50, int(span))
    denom = h * h * 2.0
    for t in range(n):
        j0 = max(0, t - span + 1)
        j1 = min(n, t + span)
        idx = np.arange(j0, j1, dtype=float)
        d = t - idx
        w = np.exp(-(d * d) / denom)
        seg = closes[j0:j1]
        if not np.all(np.isfinite(seg)) or w.sum() <= 0:
            continue
        out[t] = float(np.dot(seg, w) / w.sum())
    return out


def nw_smoother_line(
    closes: np.ndarray,
    *,
    h: float,
    window: int,
    repaint: bool,
) -> np.ndarray:
    if repaint:
        return nw_repaint_series(closes, h=h, span=window)
    return nw_smoother_endpoint_series(closes, h=h, window=window)


def last_historical_arrow(
    closes: list[float],
    timestamps: list[int],
    *,
    h: float,
    window: int,
    repaint: bool,
) -> dict | None:
    """Самая свежая стрелка NW в истории (не обязательно на последнем баре)."""
    if len(closes) < 3:
        return None
    import numpy as np

    out = nw_smoother_line(
        np.asarray(closes, dtype=float), h=h, window=window, repaint=repaint
    )
    arrows = arrows_in_series(out, timestamps)
    return arrows[-1] if arrows else None


def arrows_in_series(
    out: np.ndarray,
    timestamps: list[int],
    *,
    min_warm: int = 2,
) -> list[dict]:
    marks: list[dict] = []
    for i in range(min_warm, len(out)):
        side, arrow = arrow_at_index(out, i)
        if side is None or arrow is None:
            continue
        marks.append(
            {
                "bar_ts": int(timestamps[i]),
                "side": side,
                "arrow": arrow,
                "out": float(out[i]),
            }
        )
    return marks


def nw_smoother_endpoint_series(
    closes: np.ndarray,
    *,
    h: float = 8.0,
    window: int = 500,
) -> np.ndarray:
    """Endpoint NW (как Vela при выключенном repaint) — для закрытых баров."""
    n = len(closes)
    out = np.full(n, np.nan)
    if n < window:
        return out
    w = _gauss_weights(h, window)
    den = w.sum()
    for t in range(window - 1, n):
        segment = closes[t - window + 1 : t + 1][::-1]
        out[t] = float(np.dot(segment, w) / den)
    return out


def _slope_turn_side(d0: float, d1: float) -> Side | None:
    if d0 <= 0 and d1 > 0:
        return "long"
    if d0 >= 0 and d1 < 0:
        return "short"
    return None


def arrow_at_index(
    out: np.ndarray,
    i: int,
) -> tuple[Side | None, ArrowKind | None]:
    if i < 2:
        return None, None
    if any(np.isnan(x) for x in (out[i], out[i - 1], out[i - 2])):
        return None, None
    d1 = float(out[i] - out[i - 1])
    d0 = float(out[i - 1] - out[i - 2])
    side = _slope_turn_side(d0, d1)
    if side is None:
        return None, None
    return side, "up" if side == "long" else "down"


def arrow_on_bar(
    closes: list[float],
    timestamps: list[int],
    bar_index: int,
    *,
    h: float,
    window: int,
    repaint: bool = False,
) -> tuple[float | None, Side | None, ArrowKind | None, int | None]:
    arr = np.asarray(closes, dtype=float)
    out = nw_smoother_line(arr, h=h, window=window, repaint=repaint)
    side, arrow = arrow_at_index(out, bar_index)
    if side is None:
        return float(out[bar_index]) if not np.isnan(out[bar_index]) else None, None, None, None
    return float(out[bar_index]), side, arrow, int(timestamps[bar_index])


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