"""Кэш рыночных данных для карточки. Браузер получает уже собранный снимок.

Стакан: снимок заменяет книгу, дельта с размером 0 снимает уровень.
Стены: крупный уровень, который держится — Holding, который вырос — Building,
который исчез сразу после появления — Spoof.
"""

from __future__ import annotations

import time
from typing import Any

import config
from signal_engine.outcomes import short_pnl_pct

_KLINE_INTERVAL_MS: dict[str, int] = {
    "1": 60_000,
    "3": 180_000,
    "5": 300_000,
    "15": 900_000,
    "30": 1_800_000,
    "60": 3_600_000,
    "240": 14_400_000,
    "D": 86_400_000,
}


def _ts_ms(raw: Any) -> int | None:
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    return n if n > 1_000_000_000_000 else n * 1000


def _trim_time_window(rows: list[dict[str, Any]], time_key: str = "timestamp") -> list[dict[str, Any]]:
    if not rows:
        return []
    window_ms = config.DETAIL_CHART_WINDOW_HOURS * 3600 * 1000
    cutoff = int(time.time() * 1000) - window_ms
    out: list[dict[str, Any]] = []
    for row in rows:
        ts = _ts_ms(row.get(time_key) if time_key in row else row.get("time"))
        if ts is not None and ts >= cutoff:
            out.append(row)
    if out:
        return out
    tail = rows[-min(len(rows), 120) :]
    return list(tail)


def _patch_signal_oi_from_cache(signal: dict[str, Any] | None, oi_rows: list[dict[str, Any]] | None) -> None:
    if not signal or not oi_rows:
        return
    from signal_engine.flow import oi_changes_1h_4h

    points: list[tuple[int, float]] = []
    for row in oi_rows:
        ts = _ts_ms(row.get("timestamp"))
        val = _num(row.get("open_interest"))
        if ts is not None and val is not None:
            points.append((ts, val))
    if len(points) < 2:
        return
    h1, h4 = oi_changes_1h_4h(points)
    if signal.get("oi_change_1h_pct") is None and h1 is not None:
        signal["oi_change_1h_pct"] = round(h1, 2)
    if signal.get("oi_change_4h_pct") is None and h4 is not None:
        signal["oi_change_4h_pct"] = round(h4, 2)


def merge_kline_candles(existing: list[dict[str, Any]] | None, incoming: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Хвост свечей поверх уже лежащего ряда. Полные 14–30 дней заново не качаем."""
    merged: dict[int, dict[str, Any]] = {}
    for row in existing or []:
        ts = row.get("timestamp")
        if ts is not None:
            merged[int(ts)] = row
    for row in incoming or []:
        ts = row.get("timestamp")
        if ts is not None:
            merged[int(ts)] = row
    return [merged[key] for key in sorted(merged)]


class MarketCache:
    def __init__(self) -> None:
        self.columns: list[dict[str, Any]] = []
        self.signals: dict[str, dict[str, Any]] = {}
        self.klines: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self.books: dict[str, dict[str, Any]] = {}
        self._book_age: dict[str, dict[float, int]] = {}
        self.liquidations: dict[str, list[dict[str, Any]]] = {}
        self.cvd: dict[str, list[dict[str, float]]] = {}
        self._cvd_value: dict[str, float] = {}
        self.oi: dict[str, list[dict[str, Any]]] = {}
        self.oi_interval: dict[str, str] = {}
        self.funding: dict[str, float] = {}
        self.mark_price: dict[str, float] = {}
        self.taker_buy: dict[str, float] = {}
        self.taker_sell: dict[str, float] = {}
        self.mini: dict[str, list[float]] = {}
        self.turnover_24h: dict[str, float] = {}
        self.price_24h_pct: dict[str, float] = {}
        self.pump_scan_columns: list[dict[str, Any]] = []
        self.pump_scan_signals: dict[str, dict[str, Any]] = {}
        self.pump_signals_columns: list[dict[str, Any]] = []
        self.pump_signals_by_symbol: dict[str, dict[str, Any]] = {}
        self.x2_retrace_columns: list[dict[str, Any]] = []
        self.x2_retrace_signals: dict[str, dict[str, Any]] = {}
        self.pump_strategy_signals: list[dict[str, Any]] = []
        self.pump_strategy_by_symbol: dict[str, dict[str, Any]] = {}
        self.vacuum_lh_intervals: dict[str, list[dict[str, Any]]] = {}
        self.vacuum_lh_default_interval = config.VACUUM_LH_DEFAULT_INTERVAL
        self.vacuum_lh_updated_at: int = 0
        self.vacuum_lh_by_symbol: dict[str, dict[str, Any]] = {}
        self.vacuum_lh_chart_pivots: dict[str, dict[str, Any]] = {}
        self.pump_lab_board: dict[str, Any] = {}

    def apply(self, message: dict[str, Any]) -> str | None:
        kind = message.get("type")
        if kind == "board":
            self.columns = list((message.get("data") or {}).get("columns") or [])
            self._reindex()
            return "board"
        if kind == "pump_scan_board":
            self.pump_scan_columns = list((message.get("data") or {}).get("columns") or [])
            self._reindex_pump_scan()
            return "pump_scan"
        if kind == "pump_signals_board":
            self.pump_signals_columns = list((message.get("data") or {}).get("columns") or [])
            self._reindex_pump_signals()
            return "pump_signals"
        if kind == "x2_retrace_board":
            self.x2_retrace_columns = list((message.get("data") or {}).get("columns") or [])
            self._reindex_x2_retrace()
            return "x2_retrace"
        if kind == "pump_strategy_board":
            self.pump_strategy_signals = list((message.get("data") or {}).get("signals") or [])
            self._reindex_pump_strategy()
            return "pump_strategy"
        if kind == "vacuum_lh_board":
            data = message.get("data") or {}
            if isinstance(data.get("intervals"), dict):
                self.vacuum_lh_intervals = {
                    str(k): list(v or []) for k, v in data["intervals"].items()
                }
                self.vacuum_lh_default_interval = str(
                    data.get("default_interval") or config.VACUUM_LH_DEFAULT_INTERVAL
                )
            else:
                iv = str(data.get("interval") or config.VACUUM_LH_DEFAULT_INTERVAL)
                self.vacuum_lh_intervals = {iv: list(data.get("signals") or [])}
            pivots = data.get("chart_pivots")
            if isinstance(pivots, dict):
                self.vacuum_lh_chart_pivots = {str(k): dict(v or {}) for k, v in pivots.items()}
            self.vacuum_lh_updated_at = int(message.get("timestamp") or 0)
            self._reindex_vacuum_lh(self.vacuum_lh_default_interval)
            return "vacuum_lh"
        if kind == "pump_lab_board":
            self.pump_lab_board = dict(message.get("data") or {})
            return "pump_lab"
        if kind == "signal":
            self._upsert_signal(message.get("data") or {})
            return "board"
        if kind in {"trade", "kline", "orderbook", "liquidation", "ticker", "open_interest"}:
            self._market(message)
            return "market"
        return None

    def view_pump_lab_board(self) -> dict[str, Any]:
        return self.pump_lab_board or {"sections": {"fast": [], "medium": [], "long": []}}

    def view_pump_scan_board(self) -> list[dict[str, Any]]:
        view = []
        for column in self.pump_scan_columns:
            signals = []
            for signal in column.get("signals") or []:
                symbol = signal.get("symbol") or ""
                if not self._signal_turnover_ok(symbol):
                    continue
                item = self._enrich_signal(symbol, dict(signal))
                item["mini"] = self.mini_closes(symbol)
                signals.append(item)
            view.append({**column, "signals": signals})
        return view

    def pump_strategy_detail(self, symbol: str, interval: str = "15") -> dict[str, Any] | None:
        signal = self.pump_strategy_by_symbol.get(symbol)
        if not signal:
            return None
        buy = self.taker_buy.get(symbol, 0.0)
        sell = self.taker_sell.get(symbol, 0.0)
        ratio = None
        if buy or sell:
            ratio = float("inf") if sell == 0 else buy / sell
            if ratio == float("inf"):
                ratio = None
        candles = self.klines.get((symbol, interval), [])
        sig = self._enrich_signal(symbol, dict(signal))
        return {
            "signal": sig,
            "interval": interval,
            "candles": candles,
            "book": self.book_view(symbol),
            "funding_rate": self.funding.get(symbol) or sig.get("funding_rate"),
            "taker_ratio": ratio,
        }

    def view_pump_strategy_board(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for signal in self.pump_strategy_signals:
            symbol = signal.get("symbol") or ""
            if not self._pump_strategy_turnover_ok(symbol, signal):
                continue
            item = self._enrich_signal(symbol, dict(signal))
            item["mini"] = self.mini_closes(symbol)
            out.append(item)
        return out

    def view_vacuum_lh_board(self, lh_interval: str | None = None) -> dict[str, Any]:
        iv = lh_interval or self.vacuum_lh_default_interval
        signals = list(self.vacuum_lh_intervals.get(iv) or [])
        out: list[dict[str, Any]] = []
        for signal in signals:
            symbol = str(signal.get("symbol") or "")
            if not symbol:
                continue
            turnover = signal.get("turnover_24h_usdt")
            if turnover is not None and float(turnover) < config.VACUUM_LH_MIN_TURNOVER_24H_USDT:
                continue
            hour_pct = signal.get("hour_range_pct")
            if hour_pct is not None and float(hour_pct) < config.VACUUM_LH_HOUR_RANGE_PCT:
                continue
            item = dict(signal)
            live = self.mark_price.get(symbol)
            if live is not None:
                item["last_price"] = float(live)
            out.append(item)
        return {
            "interval": iv,
            "intervals": list(self.vacuum_lh_intervals.keys()),
            "updated_at": self.vacuum_lh_updated_at,
            "signals": out,
            "chart_pivots": self.vacuum_lh_chart_pivots,
        }

    def _vacuum_klines_bundle(self, symbol: str, chart_interval: str) -> dict[str, list]:
        from signal_engine.vacuum_lh import senior_intervals_for_chart

        bundle: dict[str, list] = {
            str(chart_interval): list(self.klines.get((symbol, chart_interval), []) or [])
        }
        for iv in senior_intervals_for_chart(chart_interval):
            bundle[str(iv)] = list(self.klines.get((symbol, iv), []) or [])
        return bundle

    def vacuum_lh_detail(self, symbol: str, chart_interval: str = "60") -> dict[str, Any] | None:
        from signal_engine.vacuum_lh import (
            chart_pivots_from_candles,
            enrich_pivots_senior_mtf,
            union_pivot_points,
        )

        candles = list(self.klines.get((symbol, chart_interval), []) or [])
        signal = self.vacuum_lh_by_symbol.get(symbol)
        scanned = (self.vacuum_lh_chart_pivots.get(str(chart_interval)) or {}).get(symbol)
        if not signal and not scanned and not candles:
            return None
        if not signal:
            signal = {"symbol": symbol, "lh_interval": chart_interval}
        sig = dict(signal)
        live = self.mark_price.get(symbol)
        if live is not None:
            sig["last_price"] = float(live)
        now_ms = int(self.vacuum_lh_updated_at or 0) or int(time.time() * 1000)
        packed = chart_pivots_from_candles(candles, chart_interval, now_ms) if candles else {}
        anchor_peaks = list(packed.get("anchor_peaks") or [])
        anchor_troughs = list(packed.get("anchor_troughs") or [])
        if str(sig.get("lh_interval")) == str(chart_interval):
            anchor_peaks = union_pivot_points(anchor_peaks, sig.get("all_peaks"))
            anchor_troughs = union_pivot_points(anchor_troughs, sig.get("all_troughs"))
        scanned = (self.vacuum_lh_chart_pivots.get(str(chart_interval)) or {}).get(symbol) or {}
        anchor_peaks = union_pivot_points(anchor_peaks, scanned.get("all_peaks"))
        anchor_troughs = union_pivot_points(anchor_troughs, scanned.get("all_troughs"))
        peaks = list(packed.get("peaks") or scanned.get("peaks") or [])
        troughs = list(packed.get("troughs") or scanned.get("troughs") or [])
        klines_bundle = self._vacuum_klines_bundle(symbol, chart_interval)
        anchor_peaks, anchor_troughs = enrich_pivots_senior_mtf(
            anchor_peaks, anchor_troughs, chart_interval, klines_bundle, now_ms
        )
        peaks, troughs = enrich_pivots_senior_mtf(peaks, troughs, chart_interval, klines_bundle, now_ms)
        return {
            "signal": sig,
            "interval": chart_interval,
            "candles": candles,
            "anchor_peaks": anchor_peaks,
            "anchor_troughs": anchor_troughs,
            "ghost_peaks": list(packed.get("ghost_peaks") or scanned.get("ghost_peaks") or []),
            "ghost_troughs": list(packed.get("ghost_troughs") or scanned.get("ghost_troughs") or []),
            "peaks": peaks,
            "troughs": troughs,
            "anchor_days": config.VACUUM_LH_LOOKBACK_DAYS,
            "book": self.book_view(symbol),
            "funding_rate": self.funding.get(symbol),
        }

    def view_x2_retrace_board(self) -> list[dict[str, Any]]:
        view = []
        for column in self.x2_retrace_columns:
            signals = []
            for signal in column.get("signals") or []:
                symbol = signal.get("symbol") or ""
                if not self._x2_turnover_ok(symbol, signal):
                    continue
                item = self._enrich_signal(symbol, dict(signal))
                item["mini"] = self.mini_closes(symbol)
                signals.append(item)
            view.append({**column, "signals": signals})
        return view

    def x2_retrace_detail(self, symbol: str, interval: str = "60") -> dict[str, Any] | None:
        signal = self.x2_retrace_signals.get(symbol)
        if not signal:
            return None
        candles = self.klines.get((symbol, interval), [])
        sig = self._enrich_signal(symbol, dict(signal))
        return {
            "signal": sig,
            "interval": interval,
            "candles": candles,
            "book": self.book_view(symbol),
            "oi": _trim_time_window(self.oi.get(symbol, []), "timestamp"),
            "funding_rate": self.funding.get(symbol) or sig.get("funding_rate"),
            "mini": self.mini_closes(symbol),
        }

    def pump_scan_detail(self, symbol: str, interval: str = "15") -> dict[str, Any] | None:
        signal = self.pump_scan_signals.get(symbol)
        if not signal:
            return None
        buy = self.taker_buy.get(symbol, 0.0)
        sell = self.taker_sell.get(symbol, 0.0)
        ratio = None
        if buy or sell:
            ratio = float("inf") if sell == 0 else buy / sell
            if ratio == float("inf"):
                ratio = None
        candles = self.klines.get((symbol, interval), [])
        sig = self._enrich_signal(symbol, dict(signal))
        oi_rows = self.oi.get(symbol, [])
        return {
            "signal": sig,
            "interval": interval,
            "candles": candles,
            "book": self.book_view(symbol),
            "liquidations": self.liquidations_for_chart(symbol),
            "oi": _trim_time_window(oi_rows, "timestamp"),
            "cvd": _trim_time_window(self.cvd.get(symbol, []), "time"),
            "obv": _trim_time_window(self._obv(symbol), "time"),
            "funding_rate": self.funding.get(symbol) or sig.get("funding_rate"),
            "taker_ratio": ratio,
            "mini": self.mini_closes(symbol),
        }

    def liquidations_for_chart(self, symbol: str) -> list[dict[str, Any]]:
        """Все ликвидации символа в окне DETAIL_CHART_WINDOW (без урезания до последних N событий)."""
        return _trim_time_window(self.liquidations.get(symbol, []), "time")

    def liquidations_by_bar(self, symbol: str, interval: str = "60", bar_count: int = 10) -> dict[str, Any]:
        """Суммы long/short ликвидаций по последним N свечам выбранного интервала."""
        bar_count = max(1, min(int(bar_count or 10), 120))
        candles = self.klines.get((symbol, interval), [])
        if not candles:
            for fallback in (interval, "15", "60", "240"):
                candles = self.klines.get((symbol, fallback), [])
                if candles:
                    break
        step_ms = _KLINE_INTERVAL_MS.get(interval, 3_600_000)
        events = self.liquidations_for_chart(symbol)
        tail = candles[-bar_count:] if candles else []
        bars_out: list[dict[str, Any]] = []
        for idx, candle in enumerate(tail):
            start_ms = _ts_ms(candle.get("timestamp"))
            if start_ms is None:
                continue
            end_ms = start_ms + step_ms
            if idx + 1 < len(tail):
                nxt = _ts_ms(tail[idx + 1].get("timestamp"))
                if nxt is not None:
                    end_ms = nxt
            long_usd = 0.0
            short_usd = 0.0
            for ev in events:
                ts = _ts_ms(ev.get("time"))
                if ts is None or ts < start_ms or ts >= end_ms:
                    continue
                price = float(ev.get("price") or 0)
                size = float(ev.get("size") or 0)
                if price <= 0 or size <= 0:
                    continue
                usd = price * size
                side = str(ev.get("side") or "")
                if side == "Buy":
                    long_usd += usd
                elif side == "Sell":
                    short_usd += usd
            bar_time: int | dict[str, int]
            sec = start_ms // 1000
            if interval == "D":
                from datetime import datetime, timezone

                d = datetime.fromtimestamp(sec, tz=timezone.utc)
                bar_time = {"year": d.year, "month": d.month, "day": d.day}
            else:
                bar_time = sec
            bars_out.append(
                {
                    "time": bar_time,
                    "long_usd": round(long_usd, 2),
                    "short_usd": round(short_usd, 2),
                }
            )
        return {"symbol": symbol, "interval": interval, "bars": bars_out}

    def view_board(self) -> list[dict[str, Any]]:
        """Колонки для браузера: мини-график и живой P&L шорта."""
        view = []
        for column in self.columns:
            signals = []
            for signal in column.get("signals") or []:
                symbol = signal.get("symbol") or ""
                item = self._enrich_signal(symbol, dict(signal))
                item["mini"] = self.mini_closes(symbol)
                entry = item.get("entry_price")
                price = item.get("last_price")
                if item.get("strength") == 5 and entry and price:
                    item["pnl_pct"] = short_pnl_pct(float(entry), float(price))
                signals.append(item)
            view.append({**column, "signals": signals})
        return view

    def pnl_items(self) -> list[dict[str, Any]]:
        items = []
        for symbol, signal in self.signals.items():
            if signal.get("strength") != 5:
                continue
            entry = signal.get("entry_price")
            price = signal.get("last_price")
            if not entry or not price:
                continue
            items.append(
                {
                    "symbol": symbol,
                    "last_price": price,
                    "pnl_pct": short_pnl_pct(float(entry), float(price)),
                }
            )
        return items

    def detail(self, symbol: str, interval: str) -> dict[str, Any]:
        signal = self.signals.get(symbol)
        buy = self.taker_buy.get(symbol, 0.0)
        sell = self.taker_sell.get(symbol, 0.0)
        ratio = None
        if buy or sell:
            ratio = float("inf") if sell == 0 else buy / sell
            if ratio == float("inf"):
                ratio = None
        elif signal and signal.get("taker_ratio") is not None:
            ratio = signal.get("taker_ratio")
        sig = self._enrich_signal(symbol, dict(signal)) if signal else None
        oi_rows = self.oi.get(symbol, [])
        return {
            "signal": sig,
            "interval": interval,
            "candles": self.klines.get((symbol, interval), []),
            "book": self.book_view(symbol),
            "liquidations": self.liquidations_for_chart(symbol),
            "oi": _trim_time_window(oi_rows, "timestamp"),
            "cvd": _trim_time_window(self.cvd.get(symbol, []), "time"),
            "obv": _trim_time_window(self._obv(symbol), "time"),
            "funding_rate": self.funding.get(symbol) or (sig.get("funding_rate") if sig else None),
            "taker_ratio": ratio,
            "mini": self.mini_closes(symbol),
        }

    def _enrich_signal(self, symbol: str, item: dict[str, Any]) -> dict[str, Any]:
        _patch_signal_oi_from_cache(item, self.oi.get(symbol))
        if item.get("funding_rate") is None:
            fr = self.funding.get(symbol)
            if fr is not None:
                item["funding_rate"] = fr
        return item

    def liquidation_zones(self, symbol: str, interval: str = "60") -> dict[str, Any]:
        from signal_engine.liq_zones import estimate_liquidation_zones

        mark = self.mark_price.get(symbol)
        if not mark:
            sig = self.signals.get(symbol) or self.pump_scan_signals.get(symbol) or self.x2_retrace_signals.get(symbol)
            mark = _num(sig.get("last_price")) if sig else None
        if not mark:
            mini = self.mini.get(symbol) or []
            if mini:
                mark = float(mini[-1])
        if not mark:
            return estimate_liquidation_zones(mark=0.0)
        candles = self.klines.get((symbol, interval), [])
        if not candles:
            for fallback in ("15", "60", "240"):
                candles = self.klines.get((symbol, fallback), [])
                if candles:
                    break
        return estimate_liquidation_zones(
            mark=float(mark),
            oi_rows=self.oi.get(symbol, []),
            candles=candles,
            liquidations=self.liquidations.get(symbol, []),
            taker_buy=self.taker_buy.get(symbol, 0.0),
            taker_sell=self.taker_sell.get(symbol, 0.0),
        )

    def book_view(self, symbol: str) -> dict[str, Any]:
        book = self.books.get(symbol) or {"bids": [], "asks": [], "walls": []}
        bids = book.get("bids") or []
        asks = book.get("asks") or []
        if isinstance(bids, dict):
            bids = sorted(bids.items(), reverse=True)
        if isinstance(asks, dict):
            asks = sorted(asks.items())
        return {"bids": bids, "asks": asks, "walls": book.get("walls") or []}

    def _signal_turnover_ok(self, symbol: str) -> bool:
        if not symbol:
            return False
        turnover = self.turnover_24h.get(symbol)
        if turnover is None:
            return False
        return turnover >= config.UNIVERSE_MIN_TURNOVER_24H_USDT

    def _pump_strategy_turnover_ok(self, symbol: str, signal: dict[str, Any]) -> bool:
        if not symbol:
            return False
        floor = config.PUMP_STRATEGY_MIN_TURNOVER_24H_USDT
        from_cache = self.turnover_24h.get(symbol)
        from_signal = _num(signal.get("turnover_24h_usdt"))
        values = [v for v in (from_cache, from_signal) if v is not None and v > 0]
        if not values:
            return False
        return min(values) >= floor

    def _x2_turnover_ok(self, symbol: str, signal: dict[str, Any]) -> bool:
        """Доска 2×: свой порог 300k; не показываем без turnover или ниже минимума."""
        if not symbol:
            return False
        floor = config.X2_RETRACE_MIN_TURNOVER_24H_USDT
        from_cache = self.turnover_24h.get(symbol)
        from_signal = _num(signal.get("turnover_24h_usdt"))
        values = [v for v in (from_cache, from_signal) if v is not None and v > 0]
        if not values:
            return False
        return min(values) >= floor

    def mini_closes(self, symbol: str) -> list[float]:
        if self.mini.get(symbol):
            return self.mini[symbol][-30:]
        candles = self.klines.get((symbol, "1"), [])
        return [float(item["close"]) for item in candles[-30:]]

    def _reindex(self) -> None:
        self.signals = {}
        for column in self.columns:
            for signal in column.get("signals") or []:
                symbol = signal.get("symbol")
                if symbol:
                    self.signals[symbol] = signal

    def _reindex_pump_strategy(self) -> None:
        self.pump_strategy_by_symbol = {}
        for signal in self.pump_strategy_signals:
            symbol = signal.get("symbol")
            if symbol:
                self.pump_strategy_by_symbol[str(symbol)] = signal

    def _reindex_vacuum_lh(self, lh_interval: str) -> None:
        self.vacuum_lh_by_symbol = {}
        for signal in self.vacuum_lh_intervals.get(lh_interval) or []:
            symbol = signal.get("symbol")
            if symbol:
                self.vacuum_lh_by_symbol[str(symbol)] = signal

    def _reindex_pump_scan(self) -> None:
        self.pump_scan_signals = {}
        for column in self.pump_scan_columns:
            for signal in column.get("signals") or []:
                symbol = signal.get("symbol")
                if symbol:
                    self.pump_scan_signals[symbol] = signal

    def _reindex_pump_signals(self) -> None:
        self.pump_signals_by_symbol = {}
        for column in self.pump_signals_columns:
            for signal in column.get("signals") or []:
                symbol = signal.get("symbol")
                if symbol:
                    self.pump_signals_by_symbol[str(symbol)] = signal

    def view_pump_signals_board(self) -> list[dict[str, Any]]:
        view = []
        for column in self.pump_signals_columns:
            signals = []
            for signal in column.get("signals") or []:
                symbol = str(signal.get("symbol") or "")
                if not self._pump_strategy_turnover_ok(symbol, signal):
                    continue
                signals.append(dict(signal))
            view.append({**column, "signals": signals})
        return view

    def _reindex_x2_retrace(self) -> None:
        self.x2_retrace_signals = {}
        for column in self.x2_retrace_columns:
            for signal in column.get("signals") or []:
                symbol = signal.get("symbol")
                if symbol:
                    self.x2_retrace_signals[symbol] = signal

    def _upsert_signal(self, data: dict[str, Any]) -> None:
        symbol = data.get("symbol")
        if not symbol or data.get("outcome"):
            if symbol:
                self.signals.pop(symbol, None)
                for column in self.columns:
                    column["signals"] = [
                        item for item in column.get("signals") or [] if item.get("symbol") != symbol
                    ]
            return
        current = self.signals.get(symbol)
        if current is not None:
            current.update(data)
            return
        self.signals[symbol] = data
        for column in self.columns:
            if column.get("strength") == data.get("strength"):
                column.setdefault("signals", []).append(data)
                return
        # Колонки ещё не приходили доской — карточка появится со следующим board.

    def _market(self, message: dict[str, Any]) -> None:
        symbol = str(message.get("symbol") or "")
        if not symbol:
            return
        kind = message.get("type")
        data = message.get("data") or {}
        timestamp = _ts_ms(message.get("timestamp")) or 0
        if kind == "trade":
            self._trade(symbol, timestamp, data)
        elif kind == "kline":
            interval = str(data.get("interval") or "")
            candles = data.get("candles") or []
            if interval and candles:
                key = (symbol, interval)
                prev = self.klines.get(key) or []
                if len(candles) >= len(prev):
                    self.klines[key] = list(candles)
                elif len(prev) >= 100 and len(candles) <= 3:
                    merged = {int(c["timestamp"]): c for c in prev if c.get("timestamp")}
                    for c in candles:
                        ts = c.get("timestamp")
                        if ts is not None:
                            merged[int(ts)] = c
                    self.klines[key] = sorted(merged.values(), key=lambda item: item["timestamp"])
        elif kind == "orderbook":
            self._book(symbol, data)
        elif kind == "liquidation":
            side = str(data.get("side") or "")
            if side not in {"Buy", "Sell"}:
                return
            price = _num(data.get("price"))
            size = _num(data.get("size"))
            if price and size:
                bucket = self.liquidations.setdefault(symbol, [])
                bucket.append(
                    {
                        "time": timestamp,
                        "price": price,
                        "size": size,
                        "side": side,
                        "position": "long" if side == "Buy" else "short",
                    }
                )
                del bucket[:-8000]
        elif kind == "ticker":
            mark = _num(data.get("mark_price"))
            if mark:
                self.mark_price[symbol] = mark
            rate = _num(data.get("funding_rate"))
            if rate is not None:
                self.funding[symbol] = rate
            turnover = _num(data.get("turnover_24h"))
            if turnover is not None:
                self.turnover_24h[symbol] = turnover
            change = _num(data.get("price_24h_change"))
            if change is not None:
                pct = change * 100.0 if abs(change) <= 2.0 else change
                self.price_24h_pct[symbol] = pct
            price = _num(data.get("last_price"))
            if price:
                self._touch_price(symbol, price)
        elif kind == "open_interest":
            points = data.get("points") or []
            if not points:
                return
            interval = str(data.get("interval") or "5min").lower()
            rank = {"5min": 0, "15min": 1, "30min": 2, "1h": 3, "4h": 4, "1d": 5}
            prev = self.oi_interval.get(symbol)
            if prev is None or rank.get(interval, 9) <= rank.get(prev, 9):
                self.oi[symbol] = list(points)
                self.oi_interval[symbol] = interval

    def _trade(self, symbol: str, timestamp: int, data: dict[str, Any]) -> None:
        price = _num(data.get("price"))
        size = _num(data.get("size")) or 0.0
        if not price:
            return
        self._touch_price(symbol, price)
        side = data.get("side")
        delta = size if side == "Buy" else -size
        self._cvd_value[symbol] = self._cvd_value.get(symbol, 0.0) + delta
        series = self.cvd.setdefault(symbol, [])
        series.append({"time": timestamp, "value": self._cvd_value[symbol]})
        del series[:-180]
        if side == "Buy":
            self.taker_buy[symbol] = self.taker_buy.get(symbol, 0.0) + size
        elif side == "Sell":
            self.taker_sell[symbol] = self.taker_sell.get(symbol, 0.0) + size
        closes = self.mini.setdefault(symbol, [])
        closes.append(price)
        del closes[:-30]

    def _touch_price(self, symbol: str, price: float) -> None:
        signal = self.signals.get(symbol)
        if signal is None:
            return
        signal["last_price"] = price
        entry = signal.get("entry_price")
        if entry:
            signal["pnl_pct"] = short_pnl_pct(float(entry), price)

    def _book(self, symbol: str, data: dict[str, Any]) -> None:
        book = self.books.setdefault(symbol, {"bids": {}, "asks": {}, "walls": []})
        _ensure_book_side_maps(book)
        if data.get("reset") or data.get("kind") == "snapshot":
            book["bids"] = {}
            book["asks"] = {}
        previous = {**book["bids"], **book["asks"]}
        for side_key, store_key in (("bids", "bids"), ("asks", "asks")):
            for row in data.get(side_key) or []:
                if not isinstance(row, (list, tuple)) or len(row) < 2:
                    continue
                price = _num(row[0])
                size = _num(row[1])
                if price is None or size is None:
                    continue
                if size == 0:
                    book[store_key].pop(price, None)
                else:
                    book[store_key][price] = size
        book["walls"] = _walls(book["bids"], book["asks"], previous)
        ages = self._book_age.setdefault(symbol, {})
        for price in list(book["bids"]) + list(book["asks"]):
            ages[price] = ages.get(price, 0) + 1
        for price in list(ages):
            if price not in book["bids"] and price not in book["asks"]:
                ages.pop(price, None)

    def _obv(self, symbol: str) -> list[dict[str, float]]:
        candles = self.klines.get((symbol, "1"), [])
        if len(candles) < 2:
            return []
        value = 0.0
        series = []
        previous = float(candles[0]["close"])
        for candle in candles[1:]:
            close = float(candle["close"])
            volume = float(candle.get("volume") or 0)
            if close > previous:
                value += volume
            elif close < previous:
                value -= volume
            series.append({"time": candle["timestamp"], "value": value})
            previous = close
        return _trim_time_window(series, "time")


def _walls(
    bids: dict[float, float],
    asks: dict[float, float],
    previous: dict[float, float],
) -> list[dict[str, Any]]:
    sizes = list(bids.values()) + list(asks.values())
    if not sizes:
        return []
    sizes_sorted = sorted(sizes)
    median = sizes_sorted[len(sizes_sorted) // 2]
    large = max(median * 3, 0.0001)
    walls = []
    current = {**bids, **asks}
    for price, size in list(bids.items()) + list(asks.items()):
        old = previous.get(price, 0.0)
        side = "bid" if price in bids else "ask"
        if old >= large and size == 0:
            continue
        if size >= large and old == 0:
            kind = "building"
        elif old > 0 and size >= old * 1.3 and size >= large * 0.5:
            kind = "building"
        elif size >= large:
            kind = "holding"
        else:
            continue
        walls.append({"price": price, "side": side, "kind": kind, "size": size})
    for price, old in previous.items():
        if old >= large and price not in current:
            side = "bid" if price in previous and price not in asks else "ask"
            # Сторона исчезнувшего уровня неизвестна точно: рисуем как Spoof.
            walls.append({"price": price, "side": side, "kind": "spoof", "size": old})
    return walls[:12]


def _ensure_book_side_maps(book: dict[str, Any]) -> None:
    """Внутренний кэш стакана — dict price→size; demo/API отдают списки [[p,s], …]."""
    for key in ("bids", "asks"):
        side = book.get(key)
        if isinstance(side, dict):
            continue
        converted: dict[float, float] = {}
        if isinstance(side, list):
            for row in side:
                if not isinstance(row, (list, tuple)) or len(row) < 2:
                    continue
                price = _num(row[0])
                size = _num(row[1])
                if price is not None and size is not None and size > 0:
                    converted[price] = size
        book[key] = converted


def _num(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
