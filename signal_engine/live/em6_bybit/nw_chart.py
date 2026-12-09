"""Пакет линии NW Smoothers + стрелки для UI (сравнение с Vela)."""

from __future__ import annotations

from typing import Any

import config
from signal_engine.live.em6_bybit.nadaraya_watson import (
    arrows_in_series,
    nw_smoother_line,
)


def build_nw_chart(
    closes: list[float],
    timestamps: list[int],
) -> dict[str, Any]:
    h = config.em6_bybit_nw_bandwidth()
    window = config.em6_bybit_nw_window()
    # Как вход NB1: endpoint на закрытых барах (не repaint).
    repaint = config.em6_bybit_nw_entry_repaint()
    import numpy as np

    arr = np.asarray(closes, dtype=float)
    out = nw_smoother_line(arr, h=h, window=window, repaint=repaint)
    smoother: list[dict[str, Any]] = []
    for i in range(len(closes)):
        if not np.isfinite(out[i]):
            continue
        smoother.append({"t": int(timestamps[i]), "v": float(out[i])})
    arrows = arrows_in_series(out, timestamps)
    return {
        "bandwidth": h,
        "window": window,
        "repaint": repaint,
        "smoother": smoother,
        "arrows": arrows,
        "interval": None,
    }