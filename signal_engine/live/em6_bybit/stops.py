"""EMA6 Bybit: NW smoother — трейл 50% от пика на входе, лестница BE/30/50/70%; stoch trail."""

from __future__ import annotations

import config
from signal_engine.paper.position import (
    long_roe_pct,
    net_roe_stop_price,
    net_roe_stop_price_long,
    price_for_long_roe,
    price_for_roe,
    roe_pct,
)


def em6_bybit_initial_trail_roe_pct() -> float:
    if config.em6_bybit_use_nw_smoother():
        return config.em6_bybit_smoother_trail_initial_roe()
    return config.em6_bybit_trail_initial_roe()


def em6_bybit_smoother_trail_gap_for_max_roe(max_roe: float) -> float:
    gap = config.em6_bybit_smoother_trail_initial_roe()
    for _step, arm, dist in config.em6_bybit_smoother_trail_milestones():
        if max_roe + 1e-6 >= arm:
            gap = dist
    return gap


def em6_bybit_trail_ladder_milestones() -> list[tuple[int, float, float]]:
    """(step_index, arm_roe, trail_gap_roe) по возрастанию порога."""
    return [
        (1, config.em6_bybit_trail_be_arm_roe(), config.em6_bybit_trail_be_dist_roe()),
        (2, config.em6_bybit_trail_profit_arm_roe(), config.em6_bybit_trail_mid_dist_roe()),
        (3, config.em6_bybit_trail_tight_arm_roe(), config.em6_bybit_trail_tight_dist_roe()),
    ]


def em6_bybit_next_trail_milestone(
    max_roe: float, applied_step: int
) -> tuple[int, float] | None:
    """Следующая ступень, которую ещё не выставляли (max_roe — пик по сделке)."""
    if config.em6_bybit_use_nw_smoother():
        for step, arm, gap in config.em6_bybit_smoother_trail_milestones():
            if applied_step >= step:
                continue
            if max_roe + 1e-6 >= arm:
                return step, gap
        return None
    for step, arm, gap in em6_bybit_trail_ladder_milestones():
        if applied_step >= step:
            continue
        if max_roe + 1e-6 >= arm:
            return step, gap
    return None


def effective_leverage_for_stop(
    margin: float,
    qty: float,
    entry: float,
    leverage: int | None = None,
) -> int:
    """Плечо для ROE/SL: факт qty×entry/маржа (биржа), не только конфиг."""
    if leverage is not None and int(leverage) > 0:
        return int(leverage)
    if margin > 0 and qty > 0 and entry > 0:
        return max(1, int(round(qty * entry / margin)))
    return int(config.em6_bybit_leverage())


def hard_stop_price(
    side: str,
    entry: float,
    margin: float,
    qty: float,
    *,
    stop_roe: float | None = None,
    leverage: int | None = None,
) -> float:
    """Фиксированный SL по net ROE % от фактической маржи (напр. −30%)."""
    roe = -(abs(stop_roe if stop_roe is not None else config.em6_bybit_hard_stop_roe()))
    fee = qty * entry * config.PAPER_FEE_RATE_TAKER
    lev = effective_leverage_for_stop(margin, qty, entry, leverage)
    if side == "long":
        if margin > 0:
            return net_roe_stop_price_long(entry, margin, roe, lev, fee, 0.0)
        return price_for_long_roe(entry, roe, lev)
    if margin > 0:
        return net_roe_stop_price(entry, margin, roe, lev, fee, 0.0)
    return price_for_roe(entry, roe, lev)


def em6_bybit_ladder_trail_gap_candidate(current_roe: float) -> float:
    """Ориентир зазора для UI по текущему ROE (не учитывает «уже выставлено один раз»)."""
    if config.em6_bybit_use_nw_smoother():
        return em6_bybit_smoother_trail_gap_for_max_roe(current_roe)
    if current_roe + 1e-6 >= config.em6_bybit_trail_tight_arm_roe():
        return config.em6_bybit_trail_tight_dist_roe()
    if current_roe + 1e-6 >= config.em6_bybit_trail_profit_arm_roe():
        return config.em6_bybit_trail_mid_dist_roe()
    if current_roe + 1e-6 >= config.em6_bybit_trail_be_arm_roe():
        return config.em6_bybit_trail_be_dist_roe()
    return em6_bybit_initial_trail_roe_pct()


def em6_bybit_active_trail_roe_pct(
    current_roe: float,
    locked_trail_gap_roe: float | None = None,
) -> float:
    """Фактический зазор на бирже: зафиксированный после ступени лестницы."""
    if locked_trail_gap_roe is not None and 0 < locked_trail_gap_roe <= 900:
        return locked_trail_gap_roe
    return em6_bybit_ladder_trail_gap_candidate(current_roe)


def normalize_locked_trail_gap(raw: float | None) -> float:
    """Колонка locked_stop_roe в БД хранит зазор trailing (10 / 15 / 50)."""
    initial = em6_bybit_initial_trail_roe_pct()
    if raw is None:
        return initial
    v = float(raw)
    if config.em6_bybit_use_nw_smoother() and v <= 0:
        return config.em6_bybit_smoother_trail_initial_roe()
    ok_gaps = [
        initial,
        config.em6_bybit_trail_be_dist_roe(),
        config.em6_bybit_trail_mid_dist_roe(),
        config.em6_bybit_trail_tight_dist_roe(),
        config.em6_bybit_stoch_trail_dist_roe(),
    ]
    if config.em6_bybit_use_nw_smoother():
        ok_gaps.append(config.em6_bybit_smoother_trail_initial_roe())
        for _s, _a, dist in config.em6_bybit_smoother_trail_milestones():
            ok_gaps.append(dist)
    for ok in ok_gaps:
        if abs(v - ok) < 0.05:
            return ok
    if v <= 0 or v > 900:
        return initial
    return initial


def infer_trail_ladder_step(locked_gap: float, max_roe: float) -> int:
    """Восстановление ступени после рестарта (10% зазор на шагах 1 и 3)."""
    gap = normalize_locked_trail_gap(locked_gap)
    if config.em6_bybit_use_nw_smoother():
        if abs(gap - config.em6_bybit_stoch_trail_dist_roe()) < 0.05:
            return 5
        for step, _arm, dist in config.em6_bybit_smoother_trail_milestones():
            if abs(gap - dist) < 0.05:
                return step
        if abs(gap - config.em6_bybit_smoother_trail_initial_roe()) < 0.05:
            return 0
        return 0
    initial = em6_bybit_initial_trail_roe_pct()
    if abs(gap - config.em6_bybit_stoch_trail_dist_roe()) < 0.05:
        return 1
    if abs(gap - config.em6_bybit_trail_be_dist_roe()) < 0.05:
        if max_roe + 1e-6 >= config.em6_bybit_trail_tight_arm_roe():
            return 3
        return 1
    if abs(gap - config.em6_bybit_trail_mid_dist_roe()) < 0.05:
        return 2
    if abs(gap - config.em6_bybit_trail_tight_dist_roe()) < 0.05:
        return 3
    if abs(gap - initial) < 0.05:
        return 0
    return 0


def em6_bybit_be_plus_stop_price(
    side: str,
    entry: float,
    margin: float,
    *,
    qty: float = 0.0,
    leverage: int | None = None,
    entry_fee: float = 0.0,
    funding_paid: float = 0.0,
    net_roe: float | None = None,
) -> float:
    """SL: нетто ROE = be_plus_net (по умолчанию +2%) после комиссий; плечо — факт с биржи."""
    target = net_roe if net_roe is not None else config.em6_bybit_be_plus_net_roe()
    lev = effective_leverage_for_stop(margin, qty, entry, leverage)
    if side == "long":
        return net_roe_stop_price_long(
            entry, margin, target, lev, entry_fee, funding_paid
        )
    return net_roe_stop_price(entry, margin, target, lev, entry_fee, funding_paid)


def em6_bybit_stop_with_be_plus_floor(
    side: str, trail_stop: float, floor_stop: float
) -> float:
    if floor_stop <= 0:
        return trail_stop
    if side == "long":
        return max(trail_stop, floor_stop)
    return min(trail_stop, floor_stop)


def excursion_roe_for_display(
    *,
    side: str,
    entry: float,
    best: float,
    worst: float,
    leverage: int,
    current_roe: float | None,
) -> tuple[float, float]:
    """Пик PnL (ROE) >= 0; просадка <= 0. Текущий минус не попадает в «макс»."""
    cur = float(current_roe) if current_roe is not None else 0.0
    peak = 0.0
    trough = 0.0
    if entry > 0 and best > 0 and worst > 0:
        if side == "long":
            peak = long_roe_pct(entry, best, leverage)
            trough = long_roe_pct(entry, worst, leverage)
        else:
            peak = roe_pct(entry, best, leverage)
            trough = roe_pct(entry, worst, leverage)
    peak = max(peak, 0.0)
    if cur > 0:
        peak = max(peak, cur)
    trough = min(trough, cur, 0.0)
    return round(peak, 2), round(trough, 2)


def chart_stop_line_price(
    side: str,
    *,
    entry: float,
    mark: float,
    margin: float,
    qty: float,
    gap_roe: float,
    max_roe: float,
    ref_best: float,
    stop_loss: float,
    be_armed: bool = False,
    be_px: float = 0.0,
    entry_fee: float = 0.0,
    trailing_active_exchange: bool = False,
) -> float:
    """Линия SL/трейла на графике: до arm трейла — биржевой SL, не цена у mark."""
    sl = float(stop_loss or 0)
    if config.em6_bybit_use_nw_smoother():
        trail_gap = float(gap_roe or 0)
        trail_on = trailing_active_exchange or trail_gap > 0
        if not trail_on:
            if sl > 0:
                return sl
            return hard_stop_price(
                side,
                entry,
                margin,
                qty,
                stop_roe=config.em6_bybit_hard_stop_roe(),
            )
        ref = ref_best if ref_best > 0 else mark
        trail = stop_price_for_trail_gap(
            side,
            entry,
            ref,
            margin,
            trail_gap,
            entry_fee=entry_fee,
        )
        if be_armed and be_px > 0:
            trail = em6_bybit_stop_with_be_plus_floor(side, trail, be_px)
        return trail
    if sl > 0:
        return sl
    if trail_gap := float(gap_roe or 0):
        ref = ref_best if ref_best > 0 else mark
        return stop_price_for_trail_gap(
            side, entry, ref, margin, trail_gap, entry_fee=entry_fee
        )
    return hard_stop_price(
        side, entry, margin, qty, stop_roe=config.em6_bybit_hard_stop_roe()
    )


def stop_price_for_trail_gap(
    side: str,
    entry: float,
    ref_price: float,
    margin: float,
    trail_gap_roe: float,
    *,
    entry_fee: float = 0.0,
    funding_paid: float = 0.0,
) -> float:
    """Ориентир SL: ref_price минус trail_gap в ROE (для журнала/UI)."""
    lev = config.em6_bybit_leverage()
    if side == "long":
        roe_at_ref = long_roe_pct(entry, ref_price, lev)
    else:
        roe_at_ref = roe_pct(entry, ref_price, lev)
    stop_roe = roe_at_ref - abs(trail_gap_roe)
    if margin > 0:
        fee = entry_fee
        if side == "long":
            return net_roe_stop_price_long(entry, margin, stop_roe, lev, fee, funding_paid)
        return net_roe_stop_price(entry, margin, stop_roe, lev, fee, funding_paid)
    if side == "long":
        return price_for_long_roe(entry, stop_roe, lev)
    return price_for_roe(entry, stop_roe, lev)


def em6_bybit_trailing_stop_price(
    entry: float,
    best_price: float,
    *,
    side: str,
    margin: float,
    entry_fee: float = 0.0,
    funding_paid: float = 0.0,
    current_roe: float | None = None,
    locked_trail_gap_roe: float | None = None,
    ref_price: float | None = None,
) -> float:
    lev = config.em6_bybit_leverage()
    ref = ref_price if ref_price and ref_price > 0 else best_price
    if side == "long":
        roe_for_trail = current_roe if current_roe is not None else long_roe_pct(entry, ref, lev)
    else:
        roe_for_trail = current_roe if current_roe is not None else roe_pct(entry, ref, lev)
    gap = em6_bybit_active_trail_roe_pct(roe_for_trail, locked_trail_gap_roe)
    return stop_price_for_trail_gap(
        side,
        entry,
        ref,
        margin,
        gap,
        entry_fee=entry_fee,
        funding_paid=funding_paid,
    )


def trailing_stop_distance_price(ref_price: float, trail_roe_pct: float | None = None) -> float:
    lev = config.em6_bybit_leverage()
    roe = (
        abs(float(trail_roe_pct))
        if trail_roe_pct is not None
        else config.em6_bybit_trail_initial_roe()
    )
    return ref_price * (roe / 100.0) / lev


def trail_roe_pct_from_trailing_distance(ref_price: float, trail_distance: float) -> float:
    lev = config.em6_bybit_leverage()
    if ref_price <= 0 or trail_distance <= 0:
        return 0.0
    return trail_distance / ref_price * lev * 100.0


def em6_bybit_display_trail_fields(
    pos: dict,
    *,
    max_roe: float,
    locked_trail_gap_roe: float | None = None,
) -> dict[str, float]:
    """Зазор trail для UI: сначала trailing с Bybit, иначе лестница по пику ROE."""
    mark = float(pos.get("mark_price") or 0)
    trail_dist = float(pos.get("trailing_stop") or 0)
    exchange = (
        trail_roe_pct_from_trailing_distance(mark, trail_dist)
        if mark > 0 and trail_dist > 0
        else 0.0
    )
    target = em6_bybit_ladder_trail_gap_candidate(max_roe)
    locked = locked_trail_gap_roe if trail_dist > 0 else None
    if exchange > 0:
        gap = exchange
    else:
        gap = target
    return {
        "trail_roe_target": round(target, 4),
        "trail_roe_exchange": round(exchange, 4),
        "trail_roe_pct": round(gap, 4),
        "gap_roe": gap,
    }


def em6_bybit_stop_rule_text(
    *,
    gap_roe: float,
    max_roe: float,
    trailing_active: bool,
    be_armed: bool = False,
    stoch_trail_armed: bool = False,
) -> str:
    """Короткая подпись этапа выхода для таблицы (без цен)."""
    hard = config.em6_bybit_hard_stop_roe()
    if not config.em6_bybit_use_nw_smoother():
        if trailing_active and gap_roe > 0:
            return f"Трейл {gap_roe:.0f}%"
        if be_armed:
            return f"Безубыток +{config.em6_bybit_be_plus_net_roe():.0f}%"
        return f"Вход −{hard:.0f}%"

    stoch_gap = config.em6_bybit_stoch_trail_dist_roe()
    init_gap = config.em6_bybit_smoother_trail_initial_roe()
    target_gap = em6_bybit_smoother_trail_gap_for_max_roe(max_roe)

    if trailing_active:
        gap = gap_roe if gap_roe > 0 else target_gap
        if stoch_trail_armed or abs(gap - stoch_gap) < 0.75:
            return f"Трейл {stoch_gap:.0f}% (stoch)"
        return f"Трейл {gap:.0f}%"
    return f"Трейл {init_gap:.0f}% (цель {target_gap:.0f}%)"


def em6_bybit_stop_hint_text(
    *,
    gap_roe: float,
    max_roe: float,
    trailing_active: bool,
    stop_loss: float = 0.0,
    be_armed: bool = False,
    be_px: float = 0.0,
    stoch_trail_armed: bool = False,
) -> str:
    del stop_loss, be_px  # цены в таблице не показываем
    return em6_bybit_stop_rule_text(
        gap_roe=gap_roe,
        max_roe=max_roe,
        trailing_active=trailing_active,
        be_armed=be_armed,
        stoch_trail_armed=stoch_trail_armed,
    )
