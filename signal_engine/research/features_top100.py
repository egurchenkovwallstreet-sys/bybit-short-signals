"""Compute indicators-top100-v1 on bar index i (see research/INDICATORS_TOP100.md)."""
from __future__ import annotations

import math

import numpy as np

from signal_engine.indicators import ema, obv_change, rsi, sma
from signal_engine.live.em6_bybit.nadaraya_watson import arrow_on_bar, nw_smoother_line
from signal_engine.live.em6_bybit.nw_entry_filters import stochastic_d_smoothed
from signal_engine.research.nv_config import NW_BANDWIDTH, NW_WINDOW


def _dist_pct(c: float, line: float | None) -> float | None:
    if line is None or c <= 0:
        return None
    return (c - line) / c * 100.0


def _slope_pct(curr: float | None, prev: float | None) -> float | None:
    if curr is None or prev is None or prev == 0:
        return None
    return (curr - prev) / prev * 100.0


def compute_series_features(
    o: list[float],
    h: list[float],
    l: list[float],
    c: list[float],
    v: list[float],
    ts: list[int],
) -> list[dict[str, float | int | None]]:
    n = len(c)
    if n == 0:
        return []

    ema_periods = [9, 20, 50, 100, 200]
    ema_vals = {p: ema(c, p) for p in [3, 5, 8, 10, 13, 20, 21, 34, 50, 55, 89, 100, 144, 200]}
    sma_vals = {p: [] for p in [20, 50, 100, 200]}
    for i in range(n):
        for p in [20, 50, 100, 200]:
            sma_vals[p].append(sma(c[: i + 1], p))

    ca = np.asarray(c, dtype=float)
    nw_line = nw_smoother_line(
        ca, h=NW_BANDWIDTH, window=min(NW_WINDOW, n), repaint=False
    )

    out: list[dict[str, float | int | None]] = []
    for i in range(n):
        f: dict[str, float | int | None] = {}
        ci = c[i]

        for p in [20, 50, 100, 200]:
            f[f"SMA_{p}"] = sma_vals[p][i]
        for p in [3, 5, 8, 10, 13, 20, 21, 34, 50, 55, 89, 100, 144, 200]:
            key = f"EMA_{p}"
            f[key] = ema_vals[p][i]
            f[f"dist_{key}_pct"] = _dist_pct(ci, ema_vals[p][i])

        f["dist_EMA50_pct"] = _dist_pct(ci, ema_vals[50][i])
        f["dist_EMA200_pct"] = _dist_pct(ci, ema_vals[200][i])
        f["dist_SMA200_pct"] = _dist_pct(ci, sma_vals[200][i])

        for p in (20, 50, 200):
            f[f"EMA{p}_slope_pct"] = _slope_pct(
                ema_vals[p][i], ema_vals[p][i - 1] if i > 0 else None
            )

        e20, e50, e200 = ema_vals[20][i], ema_vals[50][i], ema_vals[200][i]
        f["EMA20_gt_EMA50"] = int(e20 is not None and e50 is not None and e20 > e50)
        f["EMA50_gt_EMA200"] = int(e50 is not None and e200 is not None and e50 > e200)
        f["EMA20_gt_EMA200"] = int(e20 is not None and e200 is not None and e20 > e200)
        f["price_gt_EMA20"] = int(e20 is not None and ci > e20)
        f["price_gt_EMA200"] = int(e200 is not None and ci > e200)

        if i > 0:
            e20p, e20c, e50p, e50c = (
                ema_vals[20][i - 1],
                ema_vals[20][i],
                ema_vals[50][i - 1],
                ema_vals[50][i],
            )
            if None not in (e20p, e20c, e50p, e50c):
                f["golden_cross_20_50"] = int(e20p <= e50p and e20c > e50c)
                f["death_cross_20_50"] = int(e20p >= e50p and e20c < e50c)

        for rp in (7, 14, 21):
            f[f"RSI_{rp}"] = rsi(c[: i + 1], rp)

        sd = stochastic_d_smoothed(h[: i + 1], l[: i + 1], c[: i + 1], i)
        f["Stoch_D_14"] = sd
        f["Stoch_K_14"] = sd

        for rp in (10, 20):
            if i >= rp and c[i - rp] > 0:
                f[f"ROC_{rp}"] = (ci - c[i - rp]) / c[i - rp] * 100.0

        trs = []
        if i > 0:
            tr = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
            trs.append(tr)
        atr14 = None
        if i >= 14:
            atrs = []
            for j in range(i - 13, i + 1):
                tj = max(
                    h[j] - l[j],
                    abs(h[j] - c[j - 1]) if j > 0 else h[j] - l[j],
                    abs(l[j] - c[j - 1]) if j > 0 else h[j] - l[j],
                )
                atrs.append(tj)
            atr14 = sum(atrs) / 14
            f["ATR_14"] = atr14
            f["ATR_14_pct"] = atr14 / ci * 100.0 if ci > 0 else None

        if i >= 19:
            window = c[i - 19 : i + 1]
            m = sum(window) / 20
            sd_b = (sum((x - m) ** 2 for x in window) / 20) ** 0.5
            upper = m + 2 * sd_b
            lower = m - 2 * sd_b
            f["BB_width_20_pct"] = (upper - lower) / ci * 100.0 if ci > 0 else None
            f["BB_pos_20"] = (ci - lower) / (upper - lower) if upper > lower else None

        if i >= 23:
            hi = max(h[i - 23 : i + 1])
            lo = min(l[i - 23 : i + 1])
            f["dist_Donchian_high_pct"] = (ci - hi) / ci * 100.0
            f["dist_Donchian_low_pct"] = (ci - lo) / ci * 100.0

        sv20 = sma(v[: i + 1], 20)
        f["vol_ratio_20"] = v[i] / sv20 if sv20 and sv20 > 0 else None
        f["obv_chg_5"] = obv_change(c[: i + 1], v[: i + 1], 5)

        f["body_pct"] = abs(ci - o[i]) / ci * 100.0 if ci > 0 else None
        f["range_pct"] = (h[i] - l[i]) / ci * 100.0 if ci > 0 else None

        if nw_line[i]:
            f["dist_NW_pct"] = _dist_pct(ci, float(nw_line[i]))
        _, side, arrow, _ = arrow_on_bar(
            c, ts, i, h=NW_BANDWIDTH, window=min(NW_WINDOW, n), repaint=False
        )
        f["nw_arrow_up"] = int(bool(arrow and side == "long"))
        f["nw_arrow_dn"] = int(bool(arrow and side == "short"))

        if i >= 20:
            sl = c[i - 19 : i + 1]
            mean = sum(sl) / 20
            std = (sum((x - mean) ** 2 for x in sl) / 20) ** 0.5
            f["zscore_20"] = (ci - mean) / std if std > 1e-12 else 0.0

        for lb in (24, 48):
            if i >= lb:
                rng = max(h[i - lb + 1 : i + 1]) - min(l[i - lb + 1 : i + 1])
                f[f"range_{lb}_pct"] = rng / ci * 100.0 if ci > 0 else None

        f["_bar_open_ms"] = ts[i]
        out.append(f)
    return out