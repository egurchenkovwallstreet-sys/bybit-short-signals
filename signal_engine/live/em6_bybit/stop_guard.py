"""Проверка и ожидания биржевого SL/трейла для NW smoother (NB1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import config
from signal_engine.live.em6_bybit.stops import (
    em6_bybit_be_plus_stop_price,
    em6_bybit_stop_with_be_plus_floor,
    hard_stop_price,
)

StopMode = Literal["hard_sl", "be_plus_sl", "trail"]


@dataclass(frozen=True)
class StopGuardExpectation:
    mode: StopMode
    hard_cap_price: float
    fixed_sl_price: float
    be_plus_floor: float
    allow_trailing: bool


def _price_tol(entry: float) -> float:
    return max(abs(entry) * 0.0002, 1e-8)


def _hard_cap_price(
    side: str,
    entry: float,
    margin: float,
    qty: float,
    leverage: int,
) -> float:
    return hard_stop_price(
        side,
        entry,
        margin,
        qty,
        stop_roe=config.em6_bybit_hard_stop_roe(),
        leverage=leverage,
    )


def nw_stop_guard_expectation(
    *,
    side: str,
    entry: float,
    margin: float,
    qty: float,
    leverage: int,
    max_roe: float,
    be_plus_armed: bool,
    be_plus_stop_price: float,
    entry_fee: float = 0.0,
) -> StopGuardExpectation:
    hard = _hard_cap_price(side, entry, margin, qty, leverage)
    floor = 0.0
    if be_plus_armed and be_plus_stop_price > 0:
        floor = float(be_plus_stop_price)
    elif be_plus_armed:
        floor = em6_bybit_be_plus_stop_price(
            side, entry, margin, qty=qty, leverage=leverage, entry_fee=entry_fee
        )

    trail_arm = config.em6_bybit_smoother_trail_arm_roe()
    be_arm = config.em6_bybit_be_plus_arm_roe()

    if max_roe + 1e-6 >= trail_arm:
        fixed = em6_bybit_stop_with_be_plus_floor(side, hard, floor) if floor > 0 else hard
        return StopGuardExpectation(
            mode="trail",
            hard_cap_price=hard,
            fixed_sl_price=fixed,
            be_plus_floor=floor,
            allow_trailing=True,
        )

    if be_plus_armed and floor > 0 and max_roe + 1e-6 >= be_arm:
        # Short: profit-lock — take profit на floor; loss SL остаётся hard cap.
        fixed = hard if side == "short" else em6_bybit_stop_with_be_plus_floor(side, floor, floor)
        return StopGuardExpectation(
            mode="be_plus_sl",
            hard_cap_price=hard,
            fixed_sl_price=fixed,
            be_plus_floor=floor,
            allow_trailing=False,
        )

    return StopGuardExpectation(
        mode="hard_sl",
        hard_cap_price=hard,
        fixed_sl_price=hard,
        be_plus_floor=floor,
        allow_trailing=False,
    )


def fixed_sl_weaker_than_cap(
    side: str,
    ex_sl: float,
    cap_price: float,
    *,
    entry: float,
) -> bool:
    """True если SL пропускает больший убыток, чем cap (hard −ROE)."""
    if ex_sl <= 0 or cap_price <= 0:
        return True
    tol = _price_tol(entry)
    if side == "long":
        return ex_sl < cap_price - tol
    return ex_sl > cap_price + tol


def fixed_sl_weaker_than_be_plus_floor(
    side: str,
    ex_sl: float,
    floor: float,
    *,
    entry: float,
) -> bool:
    """True если SL хуже, чем пол BE+ (меньше защиты прибыли)."""
    if floor <= 0 or ex_sl <= 0:
        return True
    tol = _price_tol(entry)
    if side == "long":
        return ex_sl < floor - tol
    return ex_sl > floor + tol


def exchange_stop_missing_or_invalid(
    exchange_pos: dict[str, Any] | None,
    *,
    allow_trailing: bool,
) -> bool:
    pos = exchange_pos or {}
    ex_sl = float(pos.get("stop_loss") or 0)
    ex_tr = float(pos.get("trailing_stop") or 0)
    if allow_trailing and ex_tr > 0:
        return False
    return ex_sl <= 0


def exchange_stop_guard_violation(
    *,
    side: str,
    entry: float,
    margin: float,
    qty: float,
    leverage: int,
    max_roe: float,
    be_plus_armed: bool,
    be_plus_stop_price: float,
    exchange_pos: dict[str, Any] | None,
    entry_fee: float = 0.0,
) -> tuple[bool, str]:
    """(ok, reason) — стоп на бирже соответствует правилам."""
    if not config.em6_bybit_use_nw_smoother():
        return True, "legacy"
    exp = nw_stop_guard_expectation(
        side=side,
        entry=entry,
        margin=margin,
        qty=qty,
        leverage=leverage,
        max_roe=max_roe,
        be_plus_armed=be_plus_armed,
        be_plus_stop_price=be_plus_stop_price,
        entry_fee=entry_fee,
    )
    pos = exchange_pos or {}
    ex_sl = float(pos.get("stop_loss") or 0)
    ex_tr = float(pos.get("trailing_stop") or 0)

    if not exp.allow_trailing and ex_tr > 0:
        return False, "trail_forbidden_in_phase"

    if exchange_stop_missing_or_invalid(pos, allow_trailing=exp.allow_trailing):
        return False, "no_exchange_stop"

    if fixed_sl_weaker_than_cap(side, ex_sl, exp.hard_cap_price, entry=entry):
        return False, "sl_weaker_than_hard_cap"

    if exp.mode == "be_plus_sl" and exp.be_plus_floor > 0:
        if side == "short":
            ex_tp = float(pos.get("take_profit") or 0)
            tol = _price_tol(entry)
            if ex_tp <= 0:
                return False, "be_plus_tp_missing"
            if ex_tp > exp.be_plus_floor + tol:
                return False, "be_plus_tp_weaker"
        elif fixed_sl_weaker_than_be_plus_floor(
            side, ex_sl, exp.be_plus_floor, entry=entry
        ):
            return False, "sl_weaker_than_be_plus"

    if exp.mode == "hard_sl":
        tol = _price_tol(entry)
        if side == "long":
            if ex_sl < exp.fixed_sl_price - tol:
                return False, "sl_below_hard"
        elif ex_sl > exp.fixed_sl_price + tol:
            return False, "sl_above_hard"

    return True, "ok"


def repair_target_stop_price(exp: StopGuardExpectation, side: str) -> float:
    """Цена фикс. SL для выставления при починке."""
    return exp.fixed_sl_price if exp.fixed_sl_price > 0 else exp.hard_cap_price