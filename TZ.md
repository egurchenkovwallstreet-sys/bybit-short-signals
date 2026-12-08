# Техническое задание — вкладка «НВ» (автоторговля Bybit Demo)

## Цель

Бот на своём сервере торгует **учебным счётом Bybit** (не реальные деньги): ищет монеты по правилам, сам открывает и сопровождает сделки. Интерфейс — одна вкладка **«НВ»** в браузере.

## Архитектура (минимум)

| Процесс | Роль для «НВ» |
|---------|----------------|
| **signal-engine** | Стратегия `Em6BybitStrategy`, REST к demo Bybit, журнал в SQLite, снимок в Redis |
| **ws-server** | `GET /api/em6-bybit/snapshot`, WebSocket, `ws_server/static/em6_bybit.js` |
| **collector** | Опционально: live-цены в Redis для остального кода; вход «НВ» в основном через REST свечей |

Связь UI ↔ движок: ключ Redis **`em6_bybit:snapshot`** (пишется каждый тик em6 в `signal_engine/service.py`).

Включение: `EM6_BYBIT_ENABLED=1`, `BYBIT_DEMO_API_KEY`, `BYBIT_DEMO_API_SECRET`. Режим prod: **`EM6_BYBIT_ENTRY_MODE=nw_smoother`**.

## UI «НВ»

- Кошелёк Demo, претенденты (watch), блоки кандидатов (NW/стох, 3TF стох), открытые и закрытые сделки.
- Подсказка стопа `stop_hint` (в т.ч. **BE+**), стадия трейла с биржи где возможно.
- График **5m** с линией входа (время/цена: биржа + журнал, при расхождении — правила в `entry_time.py` / `history.py`).
- Подписи: **%D M15 · вход M5** (настраивается `EM6_BYBIT_ENTRY_ARROW_INTERVAL`; на графике также **3m** и старше).

## Режимы `EM6_BYBIT_ENTRY_MODE`

| Режим | Суть |
|--------|------|
| **`nw_smoother`** (prod) | Watch **§2.1** → вход **§3** (стрелка NW на закрытой **M5**) |
| **`nw_envelope`** | Пересечение конверта NW на **1h** (legacy, один скан раз в 5 мин) |
| **`ema60`** | Legacy, не использовать в prod |

Ниже — **`nw_smoother`**.

## 1. Юниверс

- USDT-перпы Bybit, сортировка по обороту 24h.
- **`EM6_BYBIT_NW_UNIVERSE_TOP`** (по умолчанию **500**).
- REST klines, лимит **`EM6_BYBIT_NW_KLINE_LIMIT`** (1000).
- NW: **`EM6_BYBIT_NW_BANDWIDTH`** (8), окно **`EM6_BYBIT_NW_WINDOW`** (500).

## 2. Watch (тяжёлый скан)

- Поток **`em6-watch-scan`**: полный топ-N каждые **`EM6_BYBIT_WATCH_SCAN_MS`** (5 мин).
- **Universe watch:** один проход **`scan_unified_watch_universe`** по топ **`EM6_BYBIT_NW_UNIVERSE_TOP`** (500), `turnover24h ≥ 1M` → списки **NB1** и **NB3** (M3/M5 только при M15 в зоне NB3). Списки **3TF / 4TF** **удалены**.
- Основной watch **NB1** — критерии **§2.1** (часть фильтров в коде — по команде «внедряй»; флэт на претенденте **не** проверяется).
- Список не обнулять на каждом проходе: снять только если на полном скане условия не выполнены (`_apply_stoch_watch_list`).
- После рестарта (деплой): восстановление из SQLite meta `nw_watch_snapshot_v1`; watch-scan **сначала** перепроверяет кэшированных претендентов, затем полный топ-N.
- Пока скан идёт, UI может показывать **`_last_universe_watch`** (`watch_list_stale`).

### 2.1. Претендент NB1 (watch) — согласованные правила

Все проверки — по **последним закрытым** свечам соответствующего TF. Сторона: **long** или **short**.

**Общие (любая сторона)**

| # | Условие |
|---|---------|
| O1 | Символ в топе по обороту, **`turnover24h ≥ 1M USDT`**. |
| O2 | **Не флэт** M15: **`EM6_BYBIT_FLAT_LOOKBACK_HOURS`** = **6h**, диапазон high–low **≤ 7%** (`EM6_BYBIT_FLAT_MAX_RANGE_PCT`) → монету **не** берём в претенденты NB1. (**NB3** — тот же флэт.) |
| O3 | Нет открытой позиции бота по символу (новый вход не ищем). |
| O4 | На **M15** за **`EM6_BYBIT_EMA200_PIERCE_LOOKBACK_HOURS`** (дефолт **1h**, 4 бара): **не было пробоя EMA200** — пересечения close через линию или свеча с `low < EMA200 < high` и close по другую сторону от пред. бара. Иначе **не** претендент и **не** вход. |
| O5 | **Близость к EMA200** M15 (`EM6_BYBIT_EMA200_PROXIMITY_BLOCK_PCT`, дефолт **2%**): **long** запрет, если close **выше** EMA200, но не дальше **2%**; **short** — если close **ниже** EMA200, но не дальше **2%**. |
| O6 | **Close vs EMA100** M15: **long** — close **не ниже** EMA100; **short** — close **не выше** EMA100. |

**Зона стохастика (M15, %D)**

| Сторона | %D на последней закрытой M15 |
|---------|------------------------------|
| long | **≤ 30** (`EM6_BYBIT_STOCH_LONG_MAX`) |
| short | **≥ 70** (`EM6_BYBIT_STOCH_SHORT_MIN`) |

**Nadaraya–Watson (HTF): `EM6_BYBIT_HTF_INTERVAL` = 1h (60), не 4h**

- Последняя **историческая** стрелка NW на **1h** (как сейчас для 4h: `htf_confirms_last_arrow`) — **в ту же сторону**, что и претендент.

**EMA 20 / EMA 60** — на **M15** и на **1h** (close последнего закрытого бара):

| Сторона | Цена vs EMA20 | EMA20 vs EMA60 | Наклон EMA20 |
|---------|---------------|----------------|--------------|
| **short** | цена **ниже** EMA20 | EMA20 **ниже** EMA60 | EMA20 **падает** (закрытый бар: EMA20 < EMA20 на пред. закрытом баре) |
| **long** | цена **выше** EMA20 | EMA20 **выше** EMA60 | EMA20 **растёт** (EMA20 > EMA20 на пред. баре) |

**UI:** после полного watch-скана — **4 окна воронки** (`nb1_funnel_columns`): Watch OK (NW+EMA), упёрлись в NW 1h / EMA M15 / EMA 1h; клик → график.

## 3. Вход NB1 (лёгкий скан)

- **M5:** каждые **5 мин**, **+1 с** после закрытия M5 — entry-scan **NW-стрелка** только на последней закрытой **M5** (`EM6_BYBIT_ENTRY_ARROW_INTERVAL=5`, без скана M3).
- Только символы **уже в watch NB1** (претендент M15); **повторить претендент**; **без обязательного K/D** на TF входа; **`entry_arrow_bars_ago = 0`** на последнем баре.
- По сигналу — **рыночный вход всегда**; сразу после fill — **полный `entry_json` в SQLite** (audit), затем стоп на бирже.
- С закрытия бара стрелки прошло не более **`EM6_BYBIT_SMOOTHER_SIGNAL_MAX_AGE_MS`** (**6 мин**).
- Рыночный вход; **только бот**; `EM6_BYBIT_RECOVER_ADOPT_EXCHANGE=0`.
- Выход — **§ выход НВ1** в `nv-project.mdc` / ниже в TZ.

**Код:** `nb1_m15_pretender.py` + `unified_watch.py` / `scan_stoch_entries_for_watch` — флэт, %D, EMA; вход — повтор претендента + NW на M3/M5.

**Снимок входа v4:** при OPEN (async) — `entry_context_v4` в `em6_bybit_entry_research`: **20** закрытых баров на **M5/M15/M30/1h/4h** (OHLC, turnover, NW, стох K/D, EMA20/60/200, RSI14, объём vs среднее, RS vs BTC), плюс **BTC** по тем же TF и **рынок** (альты, funding top-30). Параметр `EM6_BYBIT_ENTRY_CONTEXT_V4_BARS` (дефолт 20).

## 3.0. Линия NB3 (НВ3)

Линия в UI и watch: **`EM6_NB3_ENABLED`** (дефолт **1**). Рыночные сделки: **`EM6_NB3_TRADING`** (дефолт **0** — только претенденты). Журнал **`nb3_trades`**, ордера **`e6b3-*`**.

Блок UI — **под НВ2** (NB1 → NB2 → NB3).

**Претенденты (строго):** turnover ≥1M как у всех линий; **флэт M15 как NB1**; на **M3, M5 и M15** %D — все **≤20** (long) или все **≥80** (short). Без «M15+4H» и без 3TF/4TF.

**Вход:** (1) претендент M3+M5+M15 в зоне 20/80; (2) **очередь** — выход M3 из зоны (вверх→long / вниз→short), M15 ещё в зоне; (3) **вход** — выход M5 из зоны **после** M3, M15 ещё в зоне + NW-стрелка на **`EM6_NB3_ENTRY_ARROW_INTERVAL`** (дефолт **M3**); если M3 снова в зоне и все три TF в зоне — сброс очереди. **Выход** — как NB1/NB2. Сделки: **`EM6_NB3_TRADING=1`**.

**Выходы:** как NB1 (−30% / BE+ / trail / stoch).

UI: блок НВ3 (претенденты, открытые, закрытые, статистика).

## 3.1. Претенденты NB2 (3TF и 4TF)

Отбор в том же **watch-scan**, что и NB1 (сначала **флэт M15** — иначе ни в один список):

| Список NB2 | Условие |
|------------|---------|
| **3TF** | M15 + M30 + **1h** %D в одной зоне (long ≤25 / short ≥75) |
| **4TF** | M15 + M30 + 1h + **4h** %D в одной зоне |

**Вход NB2** только из этих списков (очередь: сначала 4TF, затем 3TF без дубля символа) → стрелка NW на закрытой **M15** (`EM6_NB2_ENTRY_ARROW_INTERVAL`). **Не** дублирует watch NB1 (M15 %D + 4H NW).

## 3.2. Сбор статистики на каждом входе NB1

На **каждом** открытии NB1 (`e6b-*`) фоново пишется полный снимок в **`em6_bybit_entry_research`** и краткая выжимка в **`entry_json.entry_research`** (`entry_research.py`, схема **v2**).

| Блок | Поля (момент входа) |
|------|---------------------|
| **Монета — стох** | %K / %D, зона, `ret_last_bar` на **M5, M15, M30, 1h, 4h** |
| **Монета — NW** | последняя стрелка и `nw_out` на тех же TF; история стрелок в `arrows_by_tf` |
| **Претенденты (watch)** | в `entry_filters`: `research_tf_stoch` + `research_tf_nw` по **M5…4h** (тот же набор TF) |
| **BTC** | стох и NW на **M5…4h**; доходность последнего закрытого бара по каждому из этих TF |
| **Доходность монеты** | **1h, 4h, 1d, 2d** (% к предыдущему закрытому бару соответствующего TF) |
| **Биржа по монете** | оборот/объём 24h, OI, funding, изменение OI за 5m, доля агрессивных покупок в последних сделках |
| **Альт-рынок** | выборка топ-ликвидных (без BTC): доля роста за 1h, средний ret 1h, доля роста за 24h по тикеру |
| **Лаг входа** | `ms_after_arrow_close` относительно стрелки на TF входа (`EM6_BYBIT_ENTRY_ARROW_INTERVAL`, дефолт M5) |

Фильтры входа (вето по %D, K−D и т.д.) **не** меняются этим сбором — только данные для аналитики.

## 4. Позиция и выход

| Механизм | Условие |
|----------|---------|
| Размер | **`EM6_BYBIT_MARGIN_USD`** ($50) × **`EM6_BYBIT_LEVERAGE`** (10), макс. **`EM6_BYBIT_MAX_OPEN_TRADES`** (50) |
| Начальный SL | **−50% ROE** на бирже (`EM6_BYBIT_HARD_STOP_ROE`, дефолт 50) |
| **BE+** | пик ROE ≥ **10%** → стоп не хуже **+2%** net (`BE_PLUS_ARM` / `BE_PLUS_NET`) |
| Трейл ROE | пик ROE ≥ **20%** → trailing зазор **15%** (`TRAIL_BE_ARM` / `TRAIL_BE_DIST`) |
| Stoch-trail | закрытый **M15**: экстремум %K против позиции → зазор trailing **10%** (`STOCH_TRAIL_*`) |
| Разворот | противоположная NW-стрелка при открытой позиции → закрытие рынком (`nw_flip`) |
| Пауза после hard stop | убыток по hard stop (пик &lt; **+10%**, просадка ~**−50%** ROE) → **нет входов** в символ **`EM6_BYBIT_INITIAL_STOP_COOLDOWN_MS`** (дефолт **30 мин**) |

Стопы на бирже: **подтверждение** при каждом переходе (`broker.py`, `stops.py`). НВ1: каждый уровень (**−30% → +2% net → трейл 15% → stoch 10%**) выставляется **один раз** («выставил — проверил — не перевыставлять»); нет повторного hard SL и нет re-arm трейла при пропаже на бирже.

Живые позиции вести до закрытия; журнал `e6b-*` / `e6b2-*` — **`entry_fill_ms` и колонка «Открыта» = последнее исполнение входа с Bybit** (max: fill по orderLinkId, последний e6b-вход, последняя сделка в сторону позиции за 5 дней), не старый `opened_at` и не `createdTime` позиции.

## 5. Журнал и статистика

- SQLite: `em6_bybit_trades`, `entry_json`; NB2 — `nb2_trades` (`nb2_store.py`).
- Закрытые в UI: журнал бота после **`stats_reset`**, не полный дамп аккаунта (`EM6_BYBIT_STATS_JOURNAL_ONLY`, `history.py`, `closed_sync.py`).
- Граница считается по meta **`stats_reset_ms`** / **`stats_since_ms`** и опционально **`wallet_baseline_usdt`** (`store.record_stats_reset`, `ensure_stats_since_ms`).
- **Последний полный сброс журнала (NB1+NB2):** **04.12.2026 23:38:32 MSK** — `stats_reset_ms=1796416712542`, baseline ≈22820 USDT; см. **`PROGRESS.md`** и `scripts/em6_reset_all_trades.py`.
- Повторный сброс на VPS: `PYTHONPATH=/opt/signals .venv/bin/python scripts/em6_reset_all_trades.py`.
- API: **`GET /api/em6-bybit/stats`**, скрипт `scripts/export_em6_bybit_stats.py`.

### 5.1. Два журнала сделок (NB1 и NB2)

| Список | Хранилище | orderLinkId | Вход | Статистика в UI |
|--------|-----------|-------------|------|-----------------|
| **NB1** | `em6_bybit_trades` (без `e6b2-*`) | `e6b-{symbol}-…` | Watch M15 %D + 4H NW → стрелка NW на **M5** | `open_trades` / `closed_trades`, `nb1_performance`, `nb1_*` в summary |
| **NB2** | `nb2_trades` | `e6b2-{symbol}-…` | **3TF / 4TF** стох (см. §3.1) → NW **M15** | `nb2_open_trades` / `nb2_closed_trades`, `nb2_performance`, `nb2_*` |

В каждой строке (открытой и закрытой) ведём и отдаём в snapshot:

- **Время входа:** `entry_fill_ms` / `opened_at` (исполнение Bybit), опционально `opened_at_exchange`.
- **Цена входа:** `entry_price` / `exchange_entry_price` (avg с биржи для open).
- **Причина входа:** `entry_json.entry_reason` (снимок при open), фильтры NW/стох в `entry_json` / `entry_snapshot` (NB2) — **только журнал SQLite**, в UI не выводим.
- **Стох K/D на старших TF:** при open в `entry_json.stoch_htf_kd_cross` — пересечение %K и %D на **M15, M30, 1h, 4h** (`stoch_htf_cross.py`, поле `summary` — краткая строка).
- **Показатели биржи:** в журнале `entry_price`, `entry_fill_ms`, `last_exchange_stop`; при закрытии — `exit_price`, `pnl_usd`, `exit_json` (синх с demo). Live mark/uPnL — в UI как сейчас, без дублирования в журнал на каждый тик.
- **Закрытие:** `exit_reason`, `exit_json`, PnL/ROE в строке таблицы сделки.

**Выход NB2** — тот же контур, что NB1 (−30% → +2% net → трейл 15% → stoch 10%, без перевыставления).

Код записи причины входа: `trade_audit.build_entry_reason` → `entry_json` в `strategy._execute_open`. Разбор для отчётов: `trade_audit.py`, SQL `em6_bybit_trades` / `nb2_trades`.

## 6. Ключевые файлы

| Назначение | Путь |
|------------|------|
| Оркестрация | `signal_engine/live/em6_bybit/strategy.py` |
| Watch/entry REST | `signal_engine/live/em6_bybit/rest_nw_universe.py` |
| Расписание | `signal_engine/live/em6_bybit/em6_scan_schedule.py` |
| Стох, флэт | `signal_engine/live/em6_bybit/nw_entry_filters.py` |
| NW | `signal_engine/live/em6_bybit/nadaraya_watson.py` |
| Биржа | `signal_engine/live/em6_bybit/broker.py` |
| Стопы | `signal_engine/live/em6_bybit/stops.py`, `stoch_trail.py` |
| UI-модель | `signal_engine/live/em6_bybit/board.py`, `history.py`, `entry_time.py` |
| Хранилище | `signal_engine/live/em6_bybit/store.py`, `nb2_store.py` |
| Аудит сделки | `signal_engine/live/em6_bybit/trade_audit.py` |
| Redis snapshot | `signal_engine/service.py` |
| API + UI | `ws_server/app.py`, `ws_server/em6_bybit.py`, `ws_server/static/em6_bybit.js` |
| Конфиг | `config.py` блок **`EM6_BYBIT_*`**, **`BYBIT_DEMO_*`** |

Тесты: `tests/test_em6_*.py`.

## Деплой

- GitHub `bybit-short-signals`, ветка **main**.
- VPS **129.101.127.78**, `/opt/signals`, `.venv`, PM2 — `scripts/deploy.sh`.
- UI: **http://129.101.127.78:8787** → вкладка НВ.
- После задач с правками кода: commit → push → deploy (`.cursor/rules/deploy-workflow.mdc`).
- Проверка логов: `grep -E 'em6 (watch|entry) scan' /opt/signals/logs-engine.txt`.
- Тесты: `python -m unittest discover -s tests -p 'test_em6*.py' -t .`

## Новый чат

Сначала **`TZ.md`** + **`PROGRESS.md`**, затем код по таблице выше. Не переписывать архитектуру без запроса. Фокус проекта — только **«НВ»**; legacy-код в репозитории не трогать без явной команды.