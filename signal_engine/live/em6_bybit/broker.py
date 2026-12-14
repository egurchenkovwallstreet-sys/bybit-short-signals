"""Bybit Demo API: кошелёк, позиции, ордера, trading-stop."""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from typing import Any

import config
from signal_engine.live.em6_bybit.stops import trailing_stop_distance_price

log = logging.getLogger(__name__)

_STOP_CONFIRM_ATTEMPTS = 3
_STOP_CONFIRM_SLEEP_S = 0.15


def api_response_ok(resp: Any) -> bool:
    if not isinstance(resp, dict):
        return False
    rc = resp.get("retCode")
    if rc is None:
        return True
    try:
        return int(rc) == 0
    except (TypeError, ValueError):
        return rc in (0, "0")


def stop_command_ok(resp: dict[str, Any]) -> bool:
    """API retCode=0 и стоп/трейл реально видны в get_positions."""
    return api_response_ok(resp) and bool(resp.get("exchange_confirmed"))


def trail_command_ok(resp: dict[str, Any]) -> bool:
    """Трейлинг реально на бирже (не только фикс. SL — set_stop_loss сбрасывает trailing)."""
    if not stop_command_ok(resp):
        return False
    snap = resp.get("position_confirm") or {}
    return float(snap.get("trailing_stop") or 0) > 0


class Em6BybitBroker:
    def __init__(self) -> None:
        self._http: Any = None
        self._qty_step: dict[str, float] = {}
        self._tick_size: dict[str, float] = {}
        self._max_mkt_qty: dict[str, float] = {}
        self._open_entry_fill_cache: dict[str, tuple[int, float]] = {}

    def api_available(self) -> bool:
        """Demo API ключи есть (чтение кошелька, closed PnL, позиции)."""
        return bool(config.BYBIT_DEMO_API_KEY and config.BYBIT_DEMO_API_SECRET)

    def configured(self) -> bool:
        return bool(config.em6_bybit_enabled() and self.api_available())

    def _client(self) -> Any:
        if self._http is not None:
            return self._http
        from pybit.unified_trading import HTTP

        self._http = HTTP(
            testnet=False,
            demo=True,
            api_key=config.BYBIT_DEMO_API_KEY,
            api_secret=config.BYBIT_DEMO_API_SECRET,
        )
        return self._http

    def _instrument(self, symbol: str) -> tuple[float, float]:
        if symbol in self._qty_step and symbol in self._tick_size:
            return self._qty_step[symbol], self._tick_size[symbol]
        step, tick = 0.001, 0.0001
        max_mkt = 0.0
        try:
            resp = self._client().get_instruments_info(category="linear", symbol=symbol)
            row = (resp.get("result") or {}).get("list") or []
            if row:
                lot = row[0].get("lotSizeFilter") or {}
                price = row[0].get("priceFilter") or {}
                step = float(lot.get("qtyStep") or lot.get("minOrderQty") or step)
                tick = float(price.get("tickSize") or tick)
                max_mkt = float(
                    lot.get("maxMktOrderQty") or lot.get("maxOrderQty") or 0
                )
        except Exception:
            log.exception("instrument %s", symbol)
        self._qty_step[symbol] = max(step, 1e-8)
        self._tick_size[symbol] = max(tick, 1e-8)
        if max_mkt > 0:
            self._max_mkt_qty[symbol] = max_mkt
        return self._qty_step[symbol], self._tick_size[symbol]

    def cap_order_qty(self, symbol: str, qty: float) -> float:
        if qty <= 0:
            return qty
        self._instrument(symbol)
        cap = self._max_mkt_qty.get(symbol) or 0.0
        if cap > 0 and qty > cap:
            log.warning(
                "em6 bybit %s: qty %.4f > maxMktOrderQty %.4f, cap",
                symbol,
                qty,
                cap,
            )
            return cap
        return qty

    def _qty_string_on_step(self, symbol: str, qty: float) -> str | None:
        step, _ = self._instrument(symbol)
        steps = int(math.floor(qty / step + 1e-12))
        if steps <= 0:
            return None
        value = steps * step
        decimals = max(0, min(8, int(round(-math.log10(step))) if step < 1 else 0))
        return f"{value:.{decimals}f}".rstrip("0").rstrip(".") or str(value)

    def prepare_fixed_notional_order(
        self, symbol: str, price: float
    ) -> tuple[str, float, float, float] | None:
        """qty для market: номинал ≥ $500 (ceil по шагу). (qty_s, qty, margin, notional)."""
        if price <= 0:
            return None
        target = config.em6_bybit_notional_usd()
        lev = config.em6_bybit_leverage()
        step, _ = self._instrument(symbol)
        raw_qty = target / price
        steps = max(1, int(math.ceil(raw_qty / step - 1e-12)))
        cap = self._max_mkt_qty.get(symbol) or 0.0
        steps_max = steps + 10_000
        if cap > 0:
            steps_max = max(1, int(math.floor(cap / step + 1e-12)))
        # Шаг лота + формат qty: notional ≥ target (IRYS qtyStep=10 → ~499.99$ без +1 step).
        while steps <= steps_max:
            qty = steps * step
            qty_s = self._qty_string_on_step(symbol, qty)
            if not qty_s:
                steps += 1
                continue
            qty_f = float(qty_s)
            notional = qty_f * price
            if notional + 1e-6 >= target:
                margin = notional / lev
                return qty_s, qty_f, margin, notional
            steps += 1
        log.warning(
            "em6 bybit %s: notional < $%.0f (price=%.6f steps=%s cap=%.4f)",
            symbol,
            target,
            price,
            steps_max,
            cap,
        )
        return None

    def qty_for_margin(
        self,
        symbol: str,
        price: float,
        margin_usd: float,
        leverage: int,
    ) -> tuple[float, float] | None:
        """Совместимость: жёстко $500 notional, margin из факта."""
        prep = self.prepare_fixed_notional_order(symbol, price)
        if prep is None:
            return None
        _, qty_f, margin, _ = prep
        return qty_f, margin

    def format_qty(self, symbol: str, qty: float) -> str | None:
        if qty <= 0:
            return None
        qty = self.cap_order_qty(symbol, qty)
        step, _ = self._instrument(symbol)
        n = math.floor(qty / step + 1e-12)
        if n <= 0:
            return None
        value = n * step
        decimals = max(0, min(8, int(round(-math.log10(step))) if step < 1 else 0))
        s = f"{value:.{decimals}f}"
        if decimals > 0:
            s = s.rstrip("0").rstrip(".")
        return s or str(value)

    def format_price(self, symbol: str, price: float) -> str:
        _, tick = self._instrument(symbol)
        n = round(price / tick)
        value = n * tick
        decimals = max(0, min(8, int(round(-math.log10(tick))) if tick < 1 else 0))
        return f"{value:.{decimals}f}".rstrip("0").rstrip(".") or str(value)

    def wallet_usdt(self) -> dict[str, float]:
        """Доступная маржа USDT (кошелёк USDT − IM), не totalEquity unified."""
        resp = self._client().get_wallet_balance(accountType="UNIFIED")
        avail = 0.0
        wallet_usdt = 0.0
        unreal = 0.0
        eq = 0.0
        for acct in (resp.get("result") or {}).get("list") or []:
            for coin in acct.get("coin") or []:
                if str(coin.get("coin")) != "USDT":
                    continue
                wb = coin.get("walletBalance")
                wallet_usdt = float(wb if wb not in (None, "") else 0)
                unreal = float(coin.get("unrealisedPnl") or 0)
                eq_coin = float(coin.get("equity") or 0)
                if eq_coin <= 0 and wallet_usdt > 0:
                    eq_coin = wallet_usdt + unreal
                eq = eq_coin
                im = float(coin.get("totalPositionIM") or 0)
                oim = float(coin.get("totalOrderIM") or 0)
                avail = max(0.0, eq - im - oim)
                if avail <= 0 and wallet_usdt > 0:
                    avail = max(0.0, wallet_usdt - im - oim)
            if avail <= 0:
                tav = acct.get("totalAvailableBalance")
                if tav not in (None, ""):
                    avail = float(tav or 0)
        equity_usdt = eq if eq > 0 else wallet_usdt + unreal
        return {
            "available": avail,
            "wallet_balance_usdt": wallet_usdt,
            "equity_usdt": equity_usdt,
            "unrealised_usdt": unreal,
            "equity": equity_usdt,
        }

    def linear_positions(self) -> list[dict[str, Any]]:
        """Все открытые linear USDT; Bybit default limit=20 — обязательна пагинация."""
        out: list[dict[str, Any]] = []
        cursor = ""
        while True:
            kwargs: dict[str, Any] = {
                "category": "linear",
                "settleCoin": "USDT",
                "limit": 200,
            }
            if cursor:
                kwargs["cursor"] = cursor
            resp = self._client().get_positions(**kwargs)
            if not api_response_ok(resp):
                log.warning(
                    "get_positions: %s %s",
                    resp.get("retCode"),
                    resp.get("retMsg"),
                )
                if out:
                    break
                return []
            for p in (resp.get("result") or {}).get("list") or []:
                size = float(p.get("size") or 0)
                if size <= 0:
                    continue
                side_raw = str(p.get("side") or "")
                trail_raw = p.get("trailingStop") or "0"
                trail = float(trail_raw) if trail_raw not in ("", "0") else 0.0
                sl_raw = p.get("stopLoss") or "0"
                sl = float(sl_raw) if sl_raw not in ("", "0") else 0.0
                im_raw = p.get("positionIM") or p.get("positionIMByMp") or "0"
                position_im = float(im_raw) if im_raw not in ("", "0") else 0.0
                pv = float(p.get("positionValue") or 0)
                out.append(
                    {
                        "symbol": str(p.get("symbol")),
                        "side": "long" if side_raw == "Buy" else "short",
                        "size": size,
                        "avg_price": float(p.get("avgPrice") or 0),
                        "mark_price": float(p.get("markPrice") or 0),
                        "stop_loss": sl,
                        "trailing_stop": trail,
                        "take_profit": float(p.get("takeProfit") or 0),
                        "liq_price": float(p.get("liqPrice") or 0),
                        "unrealised_pnl": float(p.get("unrealisedPnl") or 0),
                        "cur_realised_pnl": float(p.get("curRealisedPnl") or 0),
                        "position_value": pv,
                        "position_im": position_im,
                        "leverage": float(
                            p.get("leverage") or config.em6_bybit_leverage()
                        ),
                        "open_time_ms": int(
                            p.get("createdTime") or p.get("updatedTime") or 0
                        ),
                        "position_updated_ms": int(p.get("updatedTime") or 0),
                    }
                )
            result = resp.get("result") or {}
            cursor = str(result.get("nextPageCursor") or "")
            if not cursor:
                break
        return out

    def position_by_symbol(self, symbol: str) -> dict[str, Any] | None:
        for p in self.linear_positions():
            if p.get("symbol") == symbol:
                return p
        return None

    @staticmethod
    def _price_on_tick(a: float, b: float, tick: float) -> bool:
        tol = max(tick, 1e-12) * 1.5
        return abs(a - b) <= tol

    def _poll_position(
        self, symbol: str, predicate: Any
    ) -> tuple[bool, dict[str, Any] | None]:
        last: dict[str, Any] | None = None
        for attempt in range(_STOP_CONFIRM_ATTEMPTS):
            if attempt:
                time.sleep(_STOP_CONFIRM_SLEEP_S)
            last = self.position_by_symbol(symbol)
            if last and predicate(last):
                return True, last
        return False, last

    def _enrich_stop_response(
        self,
        resp: Any,
        *,
        confirmed: bool,
        pos: dict[str, Any] | None,
        symbol: str,
        kind: str,
        log_if_unconfirmed: bool = True,
    ) -> dict[str, Any]:
        out: dict[str, Any] = (
            dict(resp) if isinstance(resp, dict) else {"retCode": -1, "raw": resp}
        )
        out["exchange_confirmed"] = confirmed
        if pos is not None:
            out["position_confirm"] = {
                "stop_loss": pos.get("stop_loss"),
                "trailing_stop": pos.get("trailing_stop"),
            }
        if log_if_unconfirmed and api_response_ok(out) and not confirmed:
            log.warning(
                "em6 bybit %s stop not confirmed on exchange (%s): %s snap=%s",
                symbol,
                kind,
                out.get("retMsg") or out.get("retCode"),
                out.get("position_confirm"),
            )
        return out

    def _stop_set_until_confirmed(
        self,
        symbol: str,
        kind: str,
        predicate: Callable[[dict[str, Any]], bool],
        send: Callable[[], dict[str, Any]],
        *,
        max_rounds: int,
    ) -> dict[str, Any]:
        """Повторяем set_trading_stop, пока позиция на бирже не совпадёт с целевым стопом."""
        last_out: dict[str, Any] = {"retCode": -1, "retMsg": "no attempt", "exchange_confirmed": False}
        sleep_s = config.em6_bybit_stop_set_round_sleep_s()
        for round_i in range(1, max_rounds + 1):
            pos = self.position_by_symbol(symbol)
            if pos and predicate(pos):
                if round_i > 1:
                    log.info(
                        "em6 bybit %s %s confirmed on exchange (round %s)",
                        symbol,
                        kind,
                        round_i,
                    )
                return self._enrich_stop_response(
                    {"retCode": 0, "retMsg": "already_on_exchange"},
                    confirmed=True,
                    pos=pos,
                    symbol=symbol,
                    kind=kind,
                    log_if_unconfirmed=False,
                )
            raw = send()
            confirmed = False
            pos_snap: dict[str, Any] | None = None
            if api_response_ok(raw):
                confirmed, pos_snap = self._poll_position(symbol, predicate)
            quiet = round_i < max_rounds
            last_out = self._enrich_stop_response(
                raw,
                confirmed=confirmed,
                pos=pos_snap,
                symbol=symbol,
                kind=kind,
                log_if_unconfirmed=not quiet,
            )
            if confirmed:
                if round_i > 1:
                    log.info(
                        "em6 bybit %s %s confirmed after %s rounds",
                        symbol,
                        kind,
                        round_i,
                    )
                return last_out
            if round_i < max_rounds:
                log.warning(
                    "em6 bybit %s %s round %s/%s — retry until exchange confirms",
                    symbol,
                    kind,
                    round_i,
                    max_rounds,
                )
                time.sleep(sleep_s)
        log.error(
            "em6 bybit %s %s still not confirmed after %s rounds (will retry next tick)",
            symbol,
            kind,
            max_rounds,
        )
        return last_out

    def _parse_closed_pnl_row(self, row: dict[str, Any]) -> dict[str, Any]:
        side = self._closed_pnl_exit_side(row)
        if not side:
            side_raw = str(row.get("side") or "")
            side = "long" if side_raw == "Buy" else "short"
        ct = self._closed_pnl_event_ms(row)
        pnl = float(row.get("closedPnl") or 0)
        qty = float(row.get("qty") or row.get("closedSize") or 0)
        entry = float(row.get("avgEntryPrice") or 0)
        exit_p = float(row.get("avgExitPrice") or 0)
        lev = float(row.get("leverage") or config.em6_bybit_leverage())
        margin = (qty * entry / lev) if lev and entry and qty else 0.0
        roe = (pnl / margin * 100.0) if margin > 0 else 0.0
        return {
            "symbol": str(row.get("symbol") or ""),
            "side": side,
            "entry_price": entry,
            "exit_price": exit_p,
            "qty": qty,
            "pnl_usd": pnl,
            "roe_pct": round(roe, 2),
            "closed_at": ct,
            "exit_reason": "exchange",
            "leverage": lev,
            "margin": round(margin, 4) if margin > 0 else None,
            "source": "bybit",
        }

    def _fetch_closed_pnl_pages(
        self,
        *,
        start_ms: int | None,
        max_rows: int,
        symbol: str | None = None,
    ) -> list[dict[str, Any]]:
        """Несколько страниц get_closed_pnl (Bybit cursor), до max_rows записей."""
        want = min(max(1, max_rows), 500)
        collected: list[dict[str, Any]] = []
        cursor = ""
        end_time = int(time.time() * 1000)
        while len(collected) < want:
            kwargs: dict[str, Any] = {
                "category": "linear",
                "limit": min(100, want - len(collected)),
                "endTime": end_time,
                "settleCoin": "USDT",
            }
            if start_ms is not None:
                kwargs["startTime"] = max(0, start_ms)
            if symbol:
                kwargs["symbol"] = symbol
            if cursor:
                kwargs["cursor"] = cursor
            resp = self._client().get_closed_pnl(**kwargs)
            code = resp.get("retCode") if isinstance(resp, dict) else None
            if code not in (0, "0", None):
                log.warning("get_closed_pnl %s: %s", symbol or "all", resp)
                break
            result = resp.get("result") or {}
            page = result.get("list") or []
            if not page:
                break
            collected.extend(page)
            cursor = str(result.get("nextPageCursor") or "")
            if not cursor:
                break
        return collected

    def list_recent_closed_pnl(
        self,
        *,
        start_ms: int,
        limit: int = 100,
        symbols: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Закрытые позиции / PnL с биржи (linear)."""
        lim = min(max(1, limit), 500)
        rows: list[dict[str, Any]] = []
        if symbols:
            merged: list[dict[str, Any]] = []
            for sym in symbols[:40]:
                try:
                    merged.extend(
                        self._fetch_closed_pnl_pages(
                            start_ms=start_ms, max_rows=50, symbol=sym
                        )
                    )
                except Exception:
                    continue
            rows = merged
        else:
            try:
                rows = self._fetch_closed_pnl_pages(start_ms=start_ms, max_rows=lim)
            except Exception:
                log.exception("get_closed_pnl all")
                rows = []
            if not rows and start_ms is not None:
                try:
                    rows = self._fetch_closed_pnl_pages(start_ms=None, max_rows=lim)
                except Exception:
                    log.exception("get_closed_pnl all (no start)")
                    rows = []
        out = [self._parse_closed_pnl_row(dict(r)) for r in rows]
        out.sort(key=lambda r: r.get("closed_at") or 0, reverse=True)
        seen: set[str] = set()
        deduped: list[dict[str, Any]] = []
        for r in out:
            key = f"{r['symbol']}|{r['closed_at']}|{r['pnl_usd']}"
            if key in seen:
                continue
            seen.add(key)
            deduped.append(r)
        return deduped[:limit]

    def fetch_kline_envelope(
        self, symbol: str, interval: str, *, limit: int = 200
    ) -> dict[str, Any] | None:
        try:
            from collector.normalize import kline_message

            resp = self._client().get_kline(
                category="linear",
                symbol=symbol,
                interval=interval,
                limit=min(limit, 1000),
            )
            rows = (resp.get("result") or {}).get("list") or []
            return kline_message(symbol, interval, rows)
        except Exception:
            log.exception("fetch_kline_envelope %s", symbol)
            return None

    def set_leverage(self, symbol: str) -> None:
        lev = str(config.em6_bybit_leverage())
        try:
            self._client().set_leverage(
                category="linear",
                symbol=symbol,
                buyLeverage=lev,
                sellLeverage=lev,
            )
        except Exception as exc:
            if "110043" not in str(exc):
                log.warning("set_leverage %s: %s", symbol, exc)

    def clamp_take_profit_for_exchange(
        self,
        symbol: str,
        side: str,
        take_profit: float,
        ref_price: float,
    ) -> float:
        """Bybit: long TP выше mark; short TP ниже mark."""
        if ref_price <= 0 or take_profit <= 0:
            return take_profit
        _, tick = self._instrument(symbol)
        buffer = tick * 2
        if side == "long":
            return max(take_profit, ref_price + buffer)
        return min(take_profit, ref_price - buffer)

    def clamp_stop_for_exchange(
        self,
        symbol: str,
        side: str,
        stop_price: float,
        ref_price: float,
        *,
        entry_price: float = 0.0,
    ) -> float:
        """Bybit: SL относительно mark; пол BE+ (profit-lock) не ослаблять при откате."""
        if ref_price <= 0:
            return stop_price
        _, tick = self._instrument(symbol)
        buffer = tick * 2
        entry = float(entry_price or 0)
        if side == "long":
            if entry > 0 and stop_price > entry:
                return stop_price
            return min(stop_price, ref_price - buffer)
        if entry > 0 and 0 < stop_price < entry:
            return stop_price
        return max(stop_price, ref_price + buffer)

    def open_market_fixed_notional(
        self,
        symbol: str,
        side: str,
        price: float,
        link: str,
    ) -> tuple[dict[str, Any], float, float, float]:
        """Market на ≥ $500 notional. Возвращает (resp, qty, margin, notional)."""
        prep = self.prepare_fixed_notional_order(symbol, price)
        if prep is None:
            raise ValueError(f"cannot size {symbol} for ${config.em6_bybit_notional_usd():.0f} notional")
        qty_s, qty_f, margin, notional = prep
        order_side = "Buy" if side == "long" else "Sell"
        self.set_leverage(symbol)
        resp = self._client().place_order(
            category="linear",
            symbol=symbol,
            side=order_side,
            orderType="Market",
            qty=qty_s,
            orderLinkId=link[:36],
        )
        return resp, qty_f, margin, notional

    def entry_fill_ms_for_open_position(
        self,
        symbol: str,
        side: str,
        avg_price: float,
        size: float,
        *,
        lookback_ms: int = 6 * 86_400_000 + 12 * 3_600_000,
    ) -> int:
        """Последнее исполнение, открывшее текущую позицию (не createdTime)."""
        sym = str(symbol or "")
        if not sym or avg_price <= 0 or size <= 0:
            return 0
        cache_key = f"{sym}:{side}:{avg_price:.8f}:{size:.4f}"
        now = time.time()
        cached = self._open_entry_fill_cache.get(cache_key)
        if cached and now - cached[1] < 45.0:
            return cached[0]
        want_side = "Buy" if str(side).lower() == "long" else "Sell"
        end = int(time.time() * 1000)
        window = min(int(lookback_ms), 6 * 86_400_000 + 12 * 3_600_000)
        start = max(0, end - max(3_600_000, window))
        try:
            resp = self._client().get_executions(
                category="linear",
                symbol=sym,
                startTime=start,
                endTime=end,
                limit=100,
            )
        except Exception:
            log.exception("em6 entry fill scan %s", sym)
            return 0
        rows = list((resp.get("result") or {}).get("list") or [])
        rows.sort(key=lambda r: int(r.get("execTime") or 0), reverse=True)
        tick = self._tick_size.get(sym)
        if not tick or tick <= 0:
            tick = max(avg_price * 1e-6, 1e-8)
        for row in rows:
            if str(row.get("execType") or "") != "Trade":
                continue
            if str(row.get("side") or "") != want_side:
                continue
            try:
                px = float(row.get("execPrice") or 0)
                qty = float(row.get("execQty") or 0)
            except (TypeError, ValueError):
                continue
            if px <= 0 or qty <= 0:
                continue
            if not self._price_on_tick(px, avg_price, tick):
                rel = abs(px - avg_price) / avg_price
                if rel > 0.0005:
                    continue
            if abs(qty - size) / max(size, 1e-9) > 0.02:
                continue
            t = int(row.get("execTime") or 0)
            if t > 0:
                self._open_entry_fill_cache[cache_key] = (t, now)
                return t
        for row in rows:
            if str(row.get("execType") or "") != "Trade":
                continue
            if str(row.get("side") or "") != want_side:
                continue
            try:
                px = float(row.get("execPrice") or 0)
            except (TypeError, ValueError):
                continue
            if px <= 0:
                continue
            if not self._price_on_tick(px, avg_price, tick):
                rel = abs(px - avg_price) / avg_price
                if rel > 0.002:
                    continue
            t = int(row.get("execTime") or 0)
            if t > 0:
                self._open_entry_fill_cache[cache_key] = (t, now)
                return t
        self._open_entry_fill_cache[cache_key] = (0, now)
        return 0

    def latest_side_entry_fill_ms(
        self,
        symbol: str,
        side: str,
        *,
        lookback_ms: int = 5 * 86_400_000,
    ) -> int:
        """Последняя сделка в сторону открытой позиции (вход / долив)."""
        sym = str(symbol or "")
        if not sym:
            return 0
        want_side = "Buy" if str(side).lower() == "long" else "Sell"
        end = int(time.time() * 1000)
        start = max(0, end - max(3_600_000, int(lookback_ms)))
        try:
            resp = self._client().get_executions(
                category="linear",
                symbol=sym,
                startTime=start,
                endTime=end,
                limit=100,
            )
        except Exception:
            return 0
        rows = list((resp.get("result") or {}).get("list") or [])
        rows.sort(key=lambda r: int(r.get("execTime") or 0), reverse=True)
        for row in rows:
            if str(row.get("execType") or "") != "Trade":
                continue
            if str(row.get("side") or "") != want_side:
                continue
            t = int(row.get("execTime") or 0)
            if t > 0:
                return t
        return 0

    def latest_bot_entry_fill_ms(
        self,
        symbol: str,
        side: str,
        *,
        lookback_ms: int = 5 * 86_400_000,
    ) -> int:
        """Последнее исполнение e6b-/e6b2- в сторону позиции."""
        sym = str(symbol or "")
        if not sym:
            return 0
        want_side = "Buy" if str(side).lower() == "long" else "Sell"
        prefixes = (f"e6b-{sym}-", f"e6b2-{sym}-")
        end = int(time.time() * 1000)
        start = max(0, end - max(3_600_000, int(lookback_ms)))
        try:
            resp = self._client().get_executions(
                category="linear",
                symbol=sym,
                startTime=start,
                endTime=end,
                limit=100,
            )
        except Exception:
            return 0
        rows = list((resp.get("result") or {}).get("list") or [])
        rows.sort(key=lambda r: int(r.get("execTime") or 0), reverse=True)
        for row in rows:
            if str(row.get("execType") or "") != "Trade":
                continue
            if str(row.get("side") or "") != want_side:
                continue
            lid = str(row.get("orderLinkId") or "")
            if not any(lid.startswith(p) for p in prefixes):
                continue
            t = int(row.get("execTime") or 0)
            if t > 0:
                return t
        return 0

    def entry_fill_ms_for_link(
        self, symbol: str, link: str, *, lookback_ms: int = 300_000
    ) -> int:
        """Время исполнения рыночного входа по orderLinkId (e6b-…)."""
        import time

        end = int(time.time() * 1000)
        start = max(0, end - max(60_000, int(lookback_ms)))
        lid = str(link or "")[:36]
        if not lid:
            return 0
        try:
            resp = self._client().get_executions(
                category="linear",
                symbol=symbol,
                startTime=start,
                endTime=end,
                limit=50,
            )
        except Exception:
            return 0
        best = 0
        for row in (resp.get("result") or {}).get("list") or []:
            if str(row.get("orderLinkId") or "") != lid:
                continue
            t = int(row.get("execTime") or 0)
            if t > best:
                best = t
        return best

    def find_latest_e6b_entry_link(
        self, symbol: str, *, center_ms: int, window_ms: int = 5 * 86_400_000
    ) -> str:
        """Последний e6b-/e6b2-{symbol}-* в исполнениях (окно до center_ms)."""
        prefixes = (f"e6b-{symbol}-", f"e6b2-{symbol}-")
        cen = int(center_ms or 0)
        if cen <= 0:
            cen = int(time.time() * 1000)
        win = max(3_600_000, int(window_ms))
        start = max(0, cen - win)
        end = cen
        best_link = ""
        best_t = 0
        try:
            resp = self._client().get_executions(
                category="linear",
                symbol=symbol,
                startTime=start,
                endTime=end,
                limit=100,
            )
        except Exception:
            return ""
        for row in (resp.get("result") or {}).get("list") or []:
            lid = str(row.get("orderLinkId") or "")
            if not any(lid.startswith(p) for p in prefixes):
                continue
            t = int(row.get("execTime") or 0)
            if t > best_t:
                best_t = t
                best_link = lid[:36]
        return best_link

    def open_market(
        self,
        symbol: str,
        side: str,
        qty: float,
        link: str,
    ) -> dict[str, Any]:
        qty_s = self.format_qty(symbol, qty)
        if not qty_s:
            raise ValueError("qty too small")
        order_side = "Buy" if side == "long" else "Sell"
        self.set_leverage(symbol)
        return self._client().place_order(
            category="linear",
            symbol=symbol,
            side=order_side,
            orderType="Market",
            qty=qty_s,
            orderLinkId=link[:36],
        )

    def set_trailing_stop_roe(
        self,
        symbol: str,
        *,
        ref_price: float,
        side: str,
        trail_roe_pct: float | None = None,
        floor_stop_price: float | None = None,
        floor_entry_price: float | None = None,
        max_rounds: int | None = None,
    ) -> dict[str, Any]:
        dist = trailing_stop_distance_price(ref_price, trail_roe_pct)
        _, tick = self._instrument(symbol)
        dist = max(dist, tick * 2)
        dist_s = self.format_price(symbol, dist)
        sl = "0"
        expected_floor: float | None = None
        if floor_stop_price is not None and floor_stop_price > 0:
            floor = self.clamp_stop_for_exchange(
                symbol,
                side,
                floor_stop_price,
                ref_price,
                entry_price=float(floor_entry_price or 0),
            )
            sl = self.format_price(symbol, floor)
            expected_floor = float(sl)
        expected_dist = float(dist_s)
        sl_send = sl
        rounds = (
            max_rounds
            if max_rounds is not None
            else config.em6_bybit_stop_set_max_rounds()
        )

        def _trail_ok(p: dict[str, Any]) -> bool:
            trail = float(p.get("trailing_stop") or 0)
            if trail <= 0:
                return False
            if not self._price_on_tick(trail, expected_dist, tick):
                return False
            if expected_floor is not None:
                ex_sl = float(p.get("stop_loss") or 0)
                if ex_sl <= 0:
                    return False
                if not self._price_on_tick(ex_sl, expected_floor, tick):
                    return False
            return True

        def send() -> dict[str, Any]:
            return self._client().set_trading_stop(
                category="linear",
                symbol=symbol,
                stopLoss=sl_send,
                trailingStop=dist_s,
                slTriggerBy="LastPrice",
                positionIdx=0,
            )

        return self._stop_set_until_confirmed(
            symbol, "trailing", _trail_ok, send, max_rounds=rounds
        )

    def open_market_with_stop(
        self,
        symbol: str,
        side: str,
        qty: float,
        stop_price: float,
        link: str,
        *,
        ref_price: float,
    ) -> dict[str, Any]:
        """Legacy: market + fixed SL (не используется EMA6 Bybit)."""
        qty_s = self.format_qty(symbol, qty)
        if not qty_s:
            raise ValueError("qty too small")
        stop_price = self.clamp_stop_for_exchange(
            symbol, side, stop_price, ref_price, entry_price=ref_price
        )
        stop_s = self.format_price(symbol, stop_price)
        order_side = "Buy" if side == "long" else "Sell"
        self.set_leverage(symbol)
        resp = self._client().place_order(
            category="linear",
            symbol=symbol,
            side=order_side,
            orderType="Market",
            qty=qty_s,
            stopLoss=stop_s,
            slTriggerBy="LastPrice",
            orderLinkId=link[:36],
        )
        return resp

    def set_stop_loss(
        self,
        symbol: str,
        stop_price: float,
        *,
        side: str,
        ref_price: float,
        entry_price: float = 0.0,
        max_rounds: int | None = None,
        clear_take_profit: bool = False,
    ) -> dict[str, Any]:
        stop_price = self.clamp_stop_for_exchange(
            symbol, side, stop_price, ref_price, entry_price=entry_price
        )
        stop_s = self.format_price(symbol, stop_price)
        expected = float(stop_s)
        _, tick = self._instrument(symbol)
        rounds = (
            max_rounds
            if max_rounds is not None
            else config.em6_bybit_stop_set_max_rounds()
        )

        def _sl_ok(p: dict[str, Any]) -> bool:
            ex_sl = float(p.get("stop_loss") or 0)
            if ex_sl <= 0:
                return False
            if float(p.get("trailing_stop") or 0) > 0:
                return False
            return self._price_on_tick(ex_sl, expected, tick)

        def send() -> dict[str, Any]:
            params: dict[str, Any] = {
                "category": "linear",
                "symbol": symbol,
                "stopLoss": stop_s,
                "trailingStop": "0",
                "slTriggerBy": "LastPrice",
                "positionIdx": 0,
            }
            if clear_take_profit:
                params["takeProfit"] = "0"
                params["tpTriggerBy"] = "LastPrice"
            return self._client().set_trading_stop(**params)

        return self._stop_set_until_confirmed(
            symbol, "stop_loss", _sl_ok, send, max_rounds=rounds
        )

    def set_stop_loss_with_take_profit(
        self,
        symbol: str,
        *,
        stop_loss: float,
        take_profit: float,
        side: str,
        ref_price: float,
        entry_price: float = 0.0,
        max_rounds: int | None = None,
    ) -> dict[str, Any]:
        """Legacy: SL+TP одним запросом (NW smoother BE+ — только set_stop_loss)."""
        sl_px = self.clamp_stop_for_exchange(
            symbol, side, stop_loss, ref_price, entry_price=entry_price
        )
        tp_px = self.clamp_take_profit_for_exchange(
            symbol, side, take_profit, ref_price
        )
        sl_s = self.format_price(symbol, sl_px)
        tp_s = self.format_price(symbol, tp_px)
        expected_sl = float(sl_s)
        expected_tp = float(tp_s)
        _, tick = self._instrument(symbol)
        rounds = (
            max_rounds
            if max_rounds is not None
            else config.em6_bybit_stop_set_max_rounds()
        )

        def _ok(p: dict[str, Any]) -> bool:
            ex_sl = float(p.get("stop_loss") or 0)
            ex_tp = float(p.get("take_profit") or 0)
            if ex_sl <= 0 or ex_tp <= 0:
                return False
            if float(p.get("trailing_stop") or 0) > 0:
                return False
            return self._price_on_tick(ex_sl, expected_sl, tick) and self._price_on_tick(
                ex_tp, expected_tp, tick
            )

        def send() -> dict[str, Any]:
            return self._client().set_trading_stop(
                category="linear",
                symbol=symbol,
                stopLoss=sl_s,
                takeProfit=tp_s,
                trailingStop="0",
                slTriggerBy="LastPrice",
                tpTriggerBy="LastPrice",
                positionIdx=0,
            )

        return self._stop_set_until_confirmed(
            symbol, "stop_loss_tp", _ok, send, max_rounds=rounds
        )

    def fetch_closed_pnl(self, symbol: str, start_ms: int, *, limit: int = 100) -> list[dict[str, Any]]:
        lim = min(limit, 500)
        try:
            rows = self._fetch_closed_pnl_pages(
                start_ms=max(0, start_ms) if start_ms else None,
                max_rows=lim,
                symbol=symbol,
            )
            if not rows and start_ms:
                rows = self._fetch_closed_pnl_pages(
                    start_ms=None, max_rows=lim, symbol=symbol
                )
        except Exception:
            log.exception("get_closed_pnl %s", symbol)
            return []
        return [dict(r) for r in rows]

    @staticmethod
    def _closed_pnl_key(row: dict[str, Any]) -> str:
        if row.get("createdTime") is not None or row.get("orderId") is not None:
            return (
                f"{row.get('createdTime')}|{row.get('orderId')}|{row.get('closedPnl')}"
            )
        return f"{row.get('symbol')}|{row.get('closed_at')}|{row.get('pnl_usd')}"

    @staticmethod
    def _closed_pnl_event_ms(row: dict[str, Any]) -> int:
        """Время закрытия позиции (updatedTime), не открытия записи (createdTime)."""
        return int(row.get("updatedTime") or row.get("createdTime") or 0)

    @staticmethod
    def _closed_pnl_exit_side(row: dict[str, Any]) -> str:
        """Сторона сделки в журнале: у Bybit side — ордер закрытия (Buy = short)."""
        side_raw = str(row.get("side") or "")
        if side_raw == "Buy":
            return "short"
        if side_raw == "Sell":
            return "long"
        return ""

    def match_closed_pnl(
        self,
        symbol: str,
        opened_at_ms: int,
        entry_price: float,
        *,
        closed_at_ms: int | None = None,
        used_keys: set[str] | None = None,
    ) -> dict[str, float] | None:
        """Сопоставить сделку с записью closed PnL (не «последнюю по символу»)."""
        start = max(0, opened_at_ms - 300_000)
        rows = self.fetch_closed_pnl(symbol, start, limit=100)
        if not rows:
            rows = self.fetch_closed_pnl(symbol, 0, limit=100)
            rows = [
                r
                for r in rows
                if self._closed_pnl_event_ms(r) >= opened_at_ms - 180_000
            ]
        if not rows:
            return None
        used = used_keys or set()
        best: tuple[float, dict[str, Any]] | None = None
        for row in rows:
            key = self._closed_pnl_key(row)
            if key in used:
                continue
            evt = self._closed_pnl_event_ms(row)
            if evt < opened_at_ms - 180_000:
                continue
            avg_ent = float(row.get("avgEntryPrice") or 0)
            if avg_ent <= 0:
                continue
            if abs(avg_ent - entry_price) / avg_ent > 0.08:
                continue
            target = closed_at_ms if closed_at_ms is not None else opened_at_ms
            dist = abs(evt - target)
            if best is None or dist < best[0]:
                best = (dist, row)
        if best is None:
            return None
        row = best[1]
        used.add(self._closed_pnl_key(row))
        evt = self._closed_pnl_event_ms(row)
        return {
            "exit_price": float(row.get("avgExitPrice") or 0),
            "pnl_usd": float(row.get("closedPnl") or 0),
            "closed_at_ms": evt,
        }

    def close_pnl_from_executions(
        self,
        symbol: str,
        side: str,
        *,
        entry_price: float,
        qty: float,
        margin: float,
        opened_ms: int,
        closed_ms: int,
    ) -> dict[str, float] | None:
        """Если get_closed_pnl пустой — оценка по исполнениям закрытия (Demo)."""
        sym = str(symbol or "")
        if not sym or entry_price <= 0 or qty <= 0 or closed_ms <= 0:
            return None
        close_side = "Sell" if str(side).lower() == "long" else "Buy"
        start = max(0, min(opened_ms, closed_ms) - 120_000)
        end = closed_ms + 180_000
        try:
            resp = self._client().get_executions(
                category="linear",
                symbol=sym,
                startTime=start,
                endTime=end,
                limit=100,
            )
        except Exception:
            log.exception("em6 close exec scan %s", sym)
            return None
        rows = list((resp.get("result") or {}).get("list") or [])
        fills: list[tuple[float, float, int]] = []
        for row in rows:
            if str(row.get("execType") or "") != "Trade":
                continue
            if str(row.get("side") or "") != close_side:
                continue
            try:
                px = float(row.get("execPrice") or 0)
                q = float(row.get("execQty") or 0)
                t = int(row.get("execTime") or 0)
            except (TypeError, ValueError):
                continue
            if px <= 0 or q <= 0 or t <= 0:
                continue
            if t < opened_ms - 60_000:
                continue
            fills.append((px, q, t))
        if not fills:
            return None
        fee_sum = 0.0
        for row in rows:
            if str(row.get("execType") or "") != "Trade":
                continue
            if str(row.get("side") or "") != close_side:
                continue
            t = int(row.get("execTime") or 0)
            if t < opened_ms - 60_000 or t > end:
                continue
            try:
                fee_sum += float(row.get("execFee") or 0)
            except (TypeError, ValueError):
                pass
        qty_sum = sum(q for _, q, _ in fills)
        if qty_sum <= 0:
            return None
        exit_avg = sum(px * q for px, q, _ in fills) / qty_sum
        closed_at = max(t for _, _, t in fills)
        ep = float(entry_price)
        q_use = min(float(qty), qty_sum)
        if str(side).lower() == "long":
            pnl = (exit_avg - ep) * q_use
        else:
            pnl = (ep - exit_avg) * q_use
        # Bybit execFee signed: costs reduce PnL
        pnl -= fee_sum
        roe = (pnl / margin * 100.0) if margin > 0 else 0.0
        return {
            "exit_price": exit_avg,
            "pnl_usd": round(pnl, 4),
            "closed_at_ms": closed_at,
            "roe_pct": round(roe, 2),
        }

    def close_market(self, symbol: str, side: str, qty: float, link: str) -> dict[str, Any]:
        qty_s = self.format_qty(symbol, qty)
        if not qty_s:
            raise ValueError("qty too small")
        order_side = "Sell" if side == "long" else "Buy"
        return self._client().place_order(
            category="linear",
            symbol=symbol,
            side=order_side,
            orderType="Market",
            qty=qty_s,
            reduceOnly=True,
            orderLinkId=link[:36],
        )
