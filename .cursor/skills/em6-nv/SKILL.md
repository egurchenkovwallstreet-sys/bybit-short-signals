---
name: em6-nv
description: Bybit Demo вкладка НВ (em6_bybit). Use for changes to live demo trading, NW/stoch entry, stops, journal, UI em6_bybit.js, or analyzing closed em6 trades.
---

# Skill «НВ» (em6_bybit)

Перед правками: **TZ.md**, **PROGRESS.md**, `config.py` блок `EM6_BYBIT_*`.

## Модули

- Вход/watch: `rest_nw_universe.py`, `nw_entry_filters.py`, `em6_scan_schedule.py`
- Оркестрация: `strategy.py`
- Биржа/стопы: `broker.py`, `stops.py`, `stoch_trail.py`
- UI snapshot: `board.py`, `history.py`, `entry_time.py`, `service.py` (Redis)
- Фронт: `ws_server/static/em6_bybit.js`

## Правила работы

1. Одно изменение — одна гипотеза; тесты `tests/test_em6_*.py`.
2. Не ослаблять подтверждение стопов на бирже ради «быстрее».
3. Не включать подхват чужих позиций без явного запроса.
4. Legacy paper/памп не трогать.

## Разбор сделок

Скрипты `scripts/em6_*`, `scripts/export_em6_bybit_stats.py`, журнал `em6_bybit_trades` в БД на VPS (не в git).