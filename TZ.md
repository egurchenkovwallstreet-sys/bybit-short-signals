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
- **`EM6_BYBIT_NW_UNIVERSE_TOP`** (по умолчанию **400**).
- REST klines, лимит **`EM6_BYBIT_NW_KLINE_LIMIT`** (1000).
- NW: **`EM6_BYBIT_NW_BANDWIDTH`** (9), окно **`EM6_BYBIT_NW_WINDOW`** (500).

## 2. Watch (тяжёлый скан)

- Поток **`em6-watch-scan`**: полный топ-N каждые **`EM6_BYBIT_WATCH_SCAN_MS`** (5 мин).
- **Universe watch:** один проход **`scan_unified_watch_universe`** по топ **`EM6_BYBIT_NW_UNIVERSE_TOP`** (400), `turnover24h ≥ 1M` → списки **NB1** и **NB3**. Списки **3TF / 4TF** **удалены**.
- Основной watch **NB1** — критерии **§2.1**.
- Список не обнулять на каждом проходе: снять только если на полном скане условия не выполнены (`_apply_stoch_watch_list`).
- После рестарта (деплой): восстановление из SQLite meta `nw_watch_snapshot_v1`; watch-scan **сначала** перепроверяет кэшированных претендентов, затем полный топ-N.
- Пока скан идёт, UI может показывать **`_last_universe_watch`** (`watch_list_stale`).

### 2.1. Претендент NB1 (watch)

| # | Условие |
|---|---------|
| O1 | Топ **`EM6_BYBIT_NW_UNIVERSE_TOP`** (400), **`turnover24h ≥ 1M USDT`**. |
| O2 | **Не флэт** M15: **6h**, диапазон **≤ 7%** (`EM6_BYBIT_FLAT_MAX_RANGE_PCT`). |
| O3 | **Движение цены:** за **`EM6_BYBIT_NB1_PRICE_MOVE_LOOKBACK_HOURS`** (6) на **M15** — \|Δclose\| **≥ `EM6_BYBIT_NB1_PRICE_MOVE_MIN_PCT`** (2%) vs close 6h назад. Иначе не претендент. |
| O3a | **Сторона претендента / сортировка:** последняя закрытая **M30** — **short**, если **close > NW smoother**; **long**, если **close < NW**; на линии — не в списке. В UI: выше в колонке — дальше от NW в сторону стороны (`m30_nw_stretch_pct`). |
| O4 | **Не «пила» NW:** за **`EM6_BYBIT_NB1_NW_CROSS_LOOKBACK_HOURS`** (6h) на **M15** — **до последнего сигнального** пересечения (в сторону бокса: short выше NW / long ниже) не больше **`EM6_BYBIT_NB1_NW_CROSS_MAX_COUNT`** (2); **само сигнальное не считается**. Иначе не претендент. |
| O4a | **M30 EMA20 (опционально, выкл.):** при `EM6_BYBIT_NB1_M30_EMA20_VETO_ENABLED=1` — **short** только **close &lt; EMA20**, **long** только **close &gt; EMA20** на последней закрытой M30. **Дефолт: 0.** Код: `m30_ema20_entry_veto.py`. |
| O5 | График M30/1h: NW-стрелки по режиму close vs EMA200 1h **по истории** (`h1_ema200_arrow_gate`); M15/M5 — все стрелки. |

**Код:** `price_move_pretender.py`, `unified_watch.py`, `m30_ema20_entry_veto.py`.

**UI претендентов:** **§2.1** (short/long NW) + две панели **EMA200 1h** (скролл): пробой **close** через **EMA200** за **24ч**; **≥24ч** до пробоя — цена с противоположной стороны 200. Дальше **либо** **EMA50 и EMA100** обе за 200 (шорт: ниже; лонг: выше), **либо** пересекла только цена, а **50/100 сходятся к 200** по направлению пробоя. Код: `m30_ema200_priority_watch.py`, `EM6_BYBIT_M30_EMA200_PRIORITY_ENABLED`, `EM6_BYBIT_H1_EMA200_PANEL_*` (**1d**). Прочие мониторинги с UI сняты (дефолт **0**).

**Вход NB1:** `EM6_BYBIT_NB1_ENTRY_SCAN_ENABLED=1` (нужен ещё `EM6_BYBIT_TRADING=1`).

## 3. Вход NB1 (лёгкий скан)

- **M30:** после закрытия M30, **≥ 10 с** settle (`EM6_BYBIT_ENTRY_M5_SETTLE_MS`), entry-scan: **пробой NW smoother** вниз/вверх и **close** ниже/выше линии на последней закрытой **M30** (`EM6_BYBIT_ENTRY_ARROW_INTERVAL=30`).
- Символы из watch; **на входе повтор** претендента O2–O4 (флэт, Δ6h, анти-пила; **без** требования совпадения бокса и пробоя). **Сторона входа = сторона пробоя M30**, не бокса watch. После открытия — символ **снимается** с watch. **`entry_arrow_bars_ago = 0`**.
- **Flip по обратному пробою M30** (закрытие + вход): entry-scan `scan_nb1_flip_break_arrows` — без отдельного списка в UI (`EM6_BYBIT_NB1_OPPOSITE_PRETENDER_MONITOR_ENABLED=0`).
- **Выход по M30 NW (без flip):** `EM6_BYBIT_NB1_M30_NW_LINE_EXIT_ENABLED=1` — после **settle** с закрытия M30: **long** и close **ниже** NW → закрытие; **short** и close **выше** NW → закрытие (без нового входа). Причина `nw_m30_close_against`. **Дефолт: 0 (выкл).** Код: `nb1_m30_nw_line_exit.py`.
- Сигнал действителен **5 мин** после close M15 (`EM6_BYBIT_SMOOTHER_SIGNAL_MAX_AGE_MS`).
- Рыночный вход → audit в SQLite → **трейл на бирже** (§4).
- `EM6_BYBIT_RECOVER_ADOPT_EXCHANGE=0`.

**Код:** `scan_stoch_entries_for_watch`, `m30_nw_break_entry.py`, `verify_nb1_price_move_pretender_http`.

**Снимок входа v4:** при OPEN (async) — `entry_context_v4` в `em6_bybit_entry_research`: **20** закрытых баров на **M5/M15/M30/1h/4h** (OHLC, turnover, NW, стох K/D, EMA20/60/200, RSI14, объём vs среднее, RS vs BTC), плюс **BTC** по тем же TF и **рынок** (альты, funding top-30). Параметр `EM6_BYBIT_ENTRY_CONTEXT_V4_BARS` (дефолт 20).

## 3.0. Линия NB3 (НВ3)

Линия в UI и watch: **`EM6_NB3_ENABLED`** (дефолт **1**). Рыночные сделки: **`EM6_NB3_TRADING`** (дефолт **0** — только претенденты). Журнал **`nb3_trades`**, ордера **`e6b3-*`**.

Блок UI — **под НВ2** (NB1 → NB2 → NB3).

**Претенденты (строго):** turnover ≥1M как у всех линий; **флэт M15 как NB1**; на **M3, M5 и M15** %D — все **≤20** (long) или все **≥80** (short). Без «M15+4H» и без 3TF/4TF.

**Вход:** (1) претендент M3+M5+M15 в зоне 20/80; (2) **очередь** — выход M3 из зоны (вверх→long / вниз→short), M15 ещё в зоне; (3) **вход** — выход M5 из зоны **после** M3, M15 ещё в зоне + NW-стрелка на **`EM6_NB3_ENTRY_ARROW_INTERVAL`** (дефолт **M3**); если M3 снова в зоне и все три TF в зоне — сброс очереди. **Выход** — как NB1/NB2. Сделки: **`EM6_NB3_TRADING=1`**.

**Выходы:** как NB1 (−30% / BE+ / trail / stoch).

UI: блок НВ3 (претенденты, открытые, закрытые, статистика).

## 3.1. НВ2 — EMA200 4h + пробой NW M5

**Претенденты** (топ по обороту / `EM6_BYBIT_WATCH_MIN_TURNOVER_24H`, как у watch): на закрытых **4h** — **Long:** за **`EM6_NB2_PRETENDER_CROSS_HOURS`** (дефолт **96ч** = **4 суток**) был переход цены **снизу вверх** через **EMA200**, сейчас close **выше** EMA200; **EMA200** за **`EM6_NB2_PRETENDER_EMA200_SLOPE_HOURS`** (дефолт **24ч**) выросла ≥ **`EM6_NB2_PRETENDER_EMA200_SLOPE_PCT`** (дефолт **1%**). **Short** — зеркально (кросс сверху вниз, close ниже, EMA200 ↓ ≥1%). Иных фильтров претендента нет.

**Вход** (журнал `nb2_trades`, `e6b2-*`):

| Сторона | Условие |
|---------|---------|
| **Short** | символ в short-панели; на закрытой **M5** пробой **NW smoother** сверху вниз; на **4h** close **ниже EMA200**, отрыв от EMA200 **≤ `EM6_NB2_MAX_EMA200_4H_STRETCH_PCT`** (дефолт **20%**) |
| **Long** | зеркально (панель long, пробой снизу вверх, close **выше EMA200** на 4h, отрыв **≤ 20%**) |

Скан входа — после settle закрытой **M5** (`EM6_NB2_ENTRY_ARROW_INTERVAL`, дефолт **5**); повтор скана каждые **~10 с** (`EM6_NB2_ENTRY_SCAN_RETRY_MS`) пока сигнал свежий. Открытие только по **последней закрытой M5** и не позже **`EM6_NB2_SIGNAL_MAX_AGE_MS`** (дефолт **4 мин**) после её close; панели EMA200 4h обновляются на каждом таком скане. **Выходы** — как NB1 (−60% ROE, BE+, trail, `stop_guard`, опц. M30 NW-close). Лимит позиций **общий** с NB1 (`EM6_BYBIT_MAX_OPEN_TRADES`, 50); при конкуренции за слот **приоритет НВ2**.

## 3.2. Сбор статистики на каждом входе NB1

На **каждом** открытии NB1 (`e6b-*`) **обязательно** в `entry_json`: `signal_bar_ts` + **`nb1_entry_audit`** (до записи журнала `open`); фоново — полный снимок в **`em6_bybit_entry_research`** и выжимка **`entry_json.entry_research`** (`entry_research.py`, схема **v2**). Без снимка строка `open` не коммитится (рыночный вход только после успешного `nb1_entry_audit`).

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
| Вход | фикс. **hard SL −60% ROE** (`EM6_BYBIT_HARD_STOP_ROE`); **без** трейла до arm |
| Пик ROE ≥ **`EM6_BYBIT_BE_PLUS_ARM_ROE`** (25%) | SL нетто **+10% ROE** (`BE_PLUS_NET`) |
| Пик ROE ≥ **`EM6_BYBIT_SMOOTHER_TRAIL_ARM_ROE`** (50%) | trailing **20%** от пика (`SMOOTHER_TRAIL_PEAK_GAP`) |
| Закрытие по M30 NW | **long** + close M30 **ниже** линии; **short** + close **выше** → только **закрытие** (`nw_m30_close_against`) |
| Пауза после hard stop | убыток по hard stop (пик &lt; **+25%** BE+, просадка ~**−60%** ROE) → **нет входов** в символ **`EM6_BYBIT_INITIAL_STOP_COOLDOWN_MS`** (дефолт **30 мин**) |

Стопы на бирже: **подтверждение** при каждом переходе (`broker.py`, `stops.py`); **`stop_guard.py`** на каждом тике — SL/трейл есть и не слабее hard **−60%**; в фазе BE+ — без биржевого trailing, SL ≥ пол **+10%** net. BE+ **+10%** — при **+25%** ROE; трейл **20%** от пика — при **+50%** ROE (зазор не откатывается при просадке текущего ROE).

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
| **НВ2** | `nb2_trades` | `e6b2-{symbol}-…` | Претенденты **EMA200 4h** → пробой **NW M5** + цена по сторону **EMA200 H4** | `nb2_open_trades` / `nb2_closed_trades`, `nb2_performance`, блок **НВ2** в UI |

В каждой строке (открытой и закрытой) ведём и отдаём в snapshot:

- **Время входа:** `entry_fill_ms` / `opened_at` (исполнение Bybit), опционально `opened_at_exchange`.
- **Цена входа:** `entry_price` / `exchange_entry_price` (avg с биржи для open).
- **Причина входа:** `entry_json.entry_reason` (снимок при open), фильтры NW/стох в `entry_json` / `entry_snapshot` (NB2) — **только журнал SQLite**, в UI не выводим.
- **Стох K/D на старших TF:** при open в `entry_json.stoch_htf_kd_cross` — пересечение %K и %D на **M15, M30, 1h, 4h** (`stoch_htf_cross.py`, поле `summary` — краткая строка).
- **Показатели биржи:** в журнале `entry_price`, `entry_fill_ms`, `last_exchange_stop`; при закрытии — `exit_price`, `pnl_usd`, `exit_json` (синх с demo). Live mark/uPnL — в UI как сейчас, без дублирования в журнал на каждый тик.
- **Закрытие:** `exit_reason`, `exit_json`, PnL/ROE в строке таблицы сделки.

**Выход НВ2** — тот же контур, что NB1 (NW smoother prod: −60% ROE, BE+, trail, `stop_guard`).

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