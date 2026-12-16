# PROGRESS.md — журнал «НВ»

Обновляется после этапов по вкладке **НВ** (Bybit Demo, `em6_bybit`).

**Новый чат:** прочитать **`TZ.md`** и журнал ниже; промпт — **`PROMPT_NEW_CHAT.md`**. Деплой по **`deploy-workflow.mdc`**. После онбординга — ждать команду пользователя.

---

### 2026-12-16 — UI: быстрый dashboard tick ~2 с, dedupe closed по entry_order_id

- Тик: открытые/кошелёк каждый запрос; закрытые — раз в 15 с; без параллельных merge (stale если занято).

### 2026-12-16 — НВ1+НВ2: новые жёсткие выходы (sl50 / lock +3 / +10 / trail35−15pp)

- Дефолты: `EM6_BYBIT_HARD_STOP_ROE=50`; lock `10→+3%`, `25→+10%`; трейл с пика `35%`, зазор `15` п.п. ROE; `exit_rules_version` `sl50_lock10_3_25_10_trail35_15`.

### 2026-12-15 — НВ2: вернуть summary закрытых (убран legacy nb2→0 в board)

- После фикса NB1 UI счётчик НВ2 стал 0 при живой таблице — `_split_snapshot_trades` затирал `nb2_*` summary.

### 2026-12-15 — UI NB1: стабильный счётчик «Закрыто» (+N PnL pending)

- Серверный `nb1_closed_trades`; UI не пересчитывает из таблицы ≤200; `*_closed_trades_pending`.

### 2026-12-15 — НВ2: мягкие претенденты (зона EMA200 4d + 3 свечи)

- `EM6_NB2_PRETENDER_ZONE_DAYS`, `CONFIRM_BARS`; без наклона 1%.

### 2026-12-15 — НВ2: вето входа при отрыве >20% от EMA200 4h

- `EM6_NB2_MAX_EMA200_4H_STRETCH_PCT`, проверка в `nv2_htf_close_vs_ema200_ok` и перед open NB2.

### 2026-12-15 — VPS: НВ2 вход M5 (.env было 30 → INIT «+25 мин»)

- `EM6_NB2_ENTRY_ARROW_INTERVAL=5` на VPS, restart signal-engine.

### 2026-12-15 — НВ2: окно кросса претендента 4 суток (было 2)

- `EM6_NB2_PRETENDER_CROSS_HOURS` дефолт **96**.

### 2026-12-15 — НВ2: новые правила претендентов (кросс EMA200 4h за 2d + наклон 1%/24h)

- `evaluate_nv2_ema200_pretender`, `EM6_NB2_PRETENDER_*`; вход NW M5 без изменений.

### 2026-12-15 — НВ2: тайминг входа M5 (settle ~10 с, окно 4 мин)

- `EM6_NB2_SIGNAL_MAX_AGE_MS`, `EM6_NB2_ENTRY_SCAN_RETRY_MS`; drain/open по `now_ms`; только `bar_ts` последней закрытой M5; refresh EMA200 4h на entry-scan.

### 2026-12-15 — НВ2: вход по пробою NW на M5 (было M30)

- `nw_interval_break_entry_signal`, `EM6_NB2_ENTRY_ARROW_INTERVAL=5`, `nv2_h4_ema200_m5_nw_break`.

### 2026-12-15 — НВ2: претенденты и фильтр входа EMA200 на 4h (было 1h)

- `m30_ema200_priority_watch.py`, `nb2_entry.py`, `EM6_NB2_EMA200_PANEL_INTERVAL` (дефолт 240), UI/TZ §3.1, `entry_logic` `nv2_h4_ema200_m30_nw_break`.

### 2026-12-13 — Панели EMA200: 4h зоны EMA50/100 vs 200, окна 2d

### 2026-12-13 — UI: EMA200 панели в REST overlay из Redis

- `ws_server/em6_bybit.py`: `m30_ema200_priority_*` в `_ENGINE_LIST_KEYS` (раньше не попадали в dashboard tick / WS overlay).

### 2026-12-13 — Панели EMA200 H1: наклон в коридоре 0…0.5% / 5×1h

### 2026-12-13 — UI: EMA200 H1 панели не затирались пустой колонкой при watch-scan

- `boardListIsEmpty` для column keys; hold прежнего списка при `watch_scan_in_progress`.

### 2026-12-13 — Панели EMA200 H1: пробой+3×1h закреп в одном окне 3d

- Не отдельный `confirm_fail` на последнем баре: ищем пару пробой → 3×close в `EM6_BYBIT_H1_EMA200_PANEL_BREAKOUT_DAYS`.

### 2026-12-13 — Панели EMA200 H1: режим 3d до пробоя, наклон EMA200 0.3% / 5×1h

### 2026-12-13 — Панели EMA200 H1: режим 1d до пробоя, наклон EMA200 1% / 5×1h

### 2026-12-13 — Панели EMA200 H1: наклон EMA200 дефолт 0.5% / 5×1h

### 2026-12-13 — Панели EMA200 H1: 5d режим только по close (не EMA50/100)

### 2026-12-13 — Панели EMA200 H1: 5d режим → пробой 3d → 3×1h (50/100/close)

- Вместо только наклона slope5: long/short зеркально; конфиг `H1_EMA200_PANEL_*`; без сброса панелей в начале watch-scan (anti-flicker).

### 2026-12-13 — BE+ short: TP на пол +10% net (откат), не у mark

- `clamp_take_profit_for_exchange`: если пол BE+ **выше** mark на шорте — не опускать TP под цену (фикс MNT и аналогов).
- Журнал: `_infer_journal_exit_reason` вместо дефолтного `trailing_stop` в фазе BE+/hard.

### 2026-12-11 — BE+ short: TP на floor + loss SL −60%; rearm hard после сбоев trading-stop

- Bybit для Sell не принимает profit-lock как `stopLoss` ниже mark (CASHCAT −101% ROE). Short BE+: `takeProfit` + `stopLoss` hard cap одним запросом; stop_guard проверяет TP; после ошибки BE+ — принудительный rearm hard SL.

### 2026-12-11 — NB1 претенденты: без дублей с панелями EMA200 H1

- Символ из панелей H1 slope не показывается в основном списке §2.1 (snapshot + UI).

### 2026-12-11 — EMA200 1h панели: без legacy M30 и мерцания

- Фильтр `h1_ema200_slope5` на сервере и в UI; hold кэша только валидных строк на watch-scan; сброс списков в начале watch.

### 2026-12-11 — Панели EMA200 1h: наклон ±1% за 5 баров

- Вместо M30 cross-priority: H1 EMA200 Δ≥1% / 5 закрытых 1h — отдельные списки «падает» / «растёт».
- `EM6_BYBIT_H1_EMA200_SLOPE5_BARS=5`, `…_MIN_PCT=1`.

### 2026-12-11 — M30 EMA200 priority (заменено на H1 slope5 выше)

### 2026-12-11 — UI/скан: только претенденты NB1 (§2.1)

- С дашборда убраны H1 reclaim, объём M15, амплитуда, обратный претендент; дефолты мониторингов **0**, refresh opposite не крутится на watch/entry.
- Flip по M30 без UI-списка.

### 2026-12-11 — NB1: M30 EMA20 veto отключён (watch пустой)

- После включения veto список претендентов обнулился → **дефолт `EM6_BYBIT_NB1_M30_EMA20_VETO_ENABLED=0`**; код остаётся, включается только env=1.
- `ENTRY_RULES_VERSION` → `nb1-20261211-m30-ema20-veto-off`.

### 2026-12-11 — NB1: жёсткий veto M30 close vs EMA20 (short &lt; / long &gt;) — откат дефолта

- `m30_ema20_entry_veto.py`: watch, entry-scan, pre-open; UI OK/VETO (видно только при enabled=1).

### 2026-12-10 — H1 EMA200 reclaim: приоритетные блоки LONG/SHORT (14d → пробой 24h → 3×H1)

- Скан top-universe; ключи `h1_ema200_reclaim_*` в snapshot; UI над основными претендентами.

### 2026-12-10 — BE+ net ROE 2% → 10% при arm +30% (остальные выходы без изменений)

- `EM6_BYBIT_BE_PLUS_NET_ROE=10`; VPS `.env` обновлён. Версия выходов `nw_sl80_arm30_be10_trail50_20`.

### 2026-12-10 — Выход NB1: SL −80%, BE+ при +30%, трейл 20% при +50%

- Дефолты `config.py`: `HARD_STOP_ROE=80`, `BE_PLUS_ARM=30`, `SMOOTHER_TRAIL_ARM=50`, `PEAK_GAP=20`; лестница 50/70 отключена (999).

### 2026-12-09 — NB1 претендент: сторона и сортировка по close vs NW M30

- Watch O3 — только \|Δ6h\| ≥2%; short/long по положению цены относительно NW на M30; ранг в панели по `m30_nw_stretch_pct`.

### 2026-12-09 — Research pipeline cron выкл на VPS (не путать с NB1 watch-scan)

- «10 раз в час» — `scripts/research_run_one_job.py` (cron + бюджет `RESEARCH_MAX_DOWNLOADS_PER_HOUR=10`), klines → `research.db`.
- Претенденты НВ — `EM6_BYBIT_NB1_WATCH_SCAN_ENABLED=1`; снимать только research cron (`scripts/research_uninstall_cron.sh`).

### 2026-12-09 — persist watch: фазы NB1 price-move в SQLite; watch-scan снова on

- Претенденты пропали после restart при `WATCH_SCAN=0` (список только из скана/кэша).
- `watch_persist` пишет все фазы `_nb1_watch_phases`, не только `stoch_watch`.

### 2026-12-09 — График НВ: оверлей до конца paint; без prefetch претендентов в UI

- UI — свечи открытой карточки/позиций (не массовый prefetch watch).
- `chartFullPaintActive` до завершения NW overlay; не refresh при скрытом графике.

### 2026-12-09 — NB1: veto «пила» NW — макс. 4 пересечения за 12h (было 5)

- `EM6_BYBIT_NB1_NW_CROSS_MAX_COUNT` default 4; bump `ENTRY_RULES_VERSION`.

### 2026-12-09 — NB1: вход M30 NW break + close; entry-scan on

- `m30_nw_break_entry.py`; `EM6_BYBIT_ENTRY_ARROW_INTERVAL=30`, `NB1_ENTRY_SCAN_ENABLED=1`.

### 2026-12-09 — NB1: veto претендента при >5 пересечений NW smoother за 12h

- `nw_smoother_chop.py` на M15 close vs NW line.

### 2026-12-09 — NB1: претендент — движение цены 6h >2% (M15 close)

- `price_move_pretender.py`; конфиг `EM6_BYBIT_NB1_PRICE_MOVE_*`.

### 2026-12-09 — NB1: претендент — наклон EMA200 на M30 (2% / 10 баров)

- Вместо H1 slope: `m30_ema200_pretender.py`, `EM6_BYBIT_M30_EMA200_SLOPE_*`; H1 regime на графике без изменений.

### 2026-12-09 — NB1: порог наклона EMA200 H1 → 0.5%

- `EM6_BYBIT_H1_EMA200_SLOPE_MIN_PCT` default 0.5; bump `ENTRY_RULES_VERSION` → `…0p5pct…`.

### 2026-12-09 — NB1: претендент H1 EMA200 slope 10×20%; entry-scan off

- Watch: long/short по наклону EMA200 1h; `EM6_BYBIT_NB1_ENTRY_SCAN_ENABLED=0`.

### 2026-12-09 — NB1: H1 EMA200 — только стрелки по стороне режима

- Close 1h выше EMA200 → long NW; ниже → short (watch, вход).
- График M30/1h: стрелки O6 по сегментам истории (long где 1h выше EMA200); прочие TF — все стрелки.

### 2026-12-09 — NB1: EMA100 M30 (тренд + цена) на watch и входе

- Long: close > EMA100 M30 и EMA100 растёт; short зеркально.

### 2026-12-09 — NB1 v2: M30 стох 25/75, вход NW M15, лестница трейла 50→15%

- Watch топ-400, turnover≥1M, флэт M15 7%, стох **M30**; EMA и NW 1h сняты.
- Вход: повтор флэт+M30, стрелка NW на **M15**, 5 мин; K/D нет.
- Выход: трейл **50%** с входа, BE **40%**, +30/50/70% → 30/20/15%; stoch-trail без изменений.
- `nb1-20261209-top400-m30stoch25-75-m15nw-trail50-ladder`

### 2026-12-08 — NB1 претендент: close vs EMA100 M15

- Long: close не ниже EMA100; short: close не выше EMA100 (`m15_long_below_ema100` / `m15_short_above_ema100`).

### 2026-12-08 — UI: стабильные таблицы open/closed (без мигания строк)

- Неполные `open_trades`/`closed_trades` из WS не затирают таблицу; merge/hold по счётчикам биржи.

### 2026-12-08 — NB1: veto у EMA200 M15 (±2%)

- Long: close выше EMA200, но ≤2% → не претендент/вход; short симметрично снизу.
- `EM6_BYBIT_EMA200_PROXIMITY_BLOCK_PCT=2`; rules `…-ema200-prox2-…`.

### 2026-12-08 — NB1: начальный SL −50% ROE (было −30%)

- `EM6_BYBIT_HARD_STOP_ROE=50`; cooldown после hard stop без изменений.

### 2026-12-08 — NB1: M5-only вход, флэт 7%, журнал сразу после fill

- `EM6_BYBIT_ENTRY_ARROW_INTERVAL=5`, один TF в `entry_arrow_try_intervals` (без M3 fallback).
- `EM6_BYBIT_FLAT_MAX_RANGE_PCT=7`; rules `nb1-20261208-flat-7-m5-arrow-stoch-30-70-no-kd`.
- `_execute_open`: market open по сигналу → audit + `insert_open` **до** подтверждения SL на бирже (orphan hydrate в `closed_sync` сохранён).

### 2026-12-08 — NB1: hydrate orphan_recovered (analytics)

- `entry_snapshot.py`, `store.entry_json_for_orphan_recovery`, `scripts/em6_backfill_orphan_entry_json.py`.

### 2026-12-07 — NB1: вход без обязательного K/D на M3/M5

- Entry: претендент M15 + NW на закрытой M3/M5; `stoch_kd_entry_required=false` в фильтрах; K/D только в журнале (не блокер).
- Rules `nb1-20261207-flat-6-stoch-30-70-nw-entry-no-kd`; `scan_stoch_entries_for_watch` / `nw_last_closed_arrow_signal`.

### 2026-12-07 — NB1: зоны стох M15 30 / 70 (было 28 / 72)

- `EM6_BYBIT_STOCH_LONG_MAX=30`, `EM6_BYBIT_STOCH_SHORT_MIN=70`; rules `nb1-20261207-flat-6-stoch-30-70`.

### 2026-12-07 — NB1: флэт M15 6h порог 6% (было 7% / 10%)

- `EM6_BYBIT_FLAT_MAX_RANGE_PCT=6`; rules `nb1-20261207-flat-6-stoch-28-72`.

### 2026-12-07 — NB1: флэт M15 6h порог 7% (было 10%)

- `EM6_BYBIT_FLAT_MAX_RANGE_PCT=7`; rules `nb1-20261207-flat-7-stoch-28-72`.

### 2026-12-07 — NB1: зоны стох M15 28 / 72 (было 25 / 75)

- Дефолт `EM6_BYBIT_STOCH_LONG_MAX=28`, `EM6_BYBIT_STOCH_SHORT_MIN=72`; rules `nb1-20261207-stoch-28-72`.

### 2026-12-07 — NB1: блок претендента/входа после пробоя EMA200 (M15, 1h)

- `m15_ema200_pierced_recently` + проверка в `nb1_m15_pretender_ok` / `verify_nb1_m15_pretender_http` / `unified_watch`.
- Конфиг `EM6_BYBIT_EMA200_PIERCE_LOOKBACK_HOURS` (дефолт 1); rules version `nb1-20261207-m15-no-ema200-pierce-1h`.

### 2026-12-07 — сброс статистики NB1 (журнал в БД сохранён)

- VPS: `stats_reset_ms=1796591210229` (~00:06 MSK), baseline **20391.53 USDT**; в БД **390** closed, на UI **0**; скрипт `em6_stats_reset_keep_db.py`.
- Удалены **6** зависших `status=open` (ALGO, MYX, USUAL, INIT, ICNT, GMT) — `em6_purge_open_journal.py`.

### 2026-12-07 — NB1: K/D на входе; UI воронка watch (4 окна)

- Watch без K/D M15+1h; `verify_nb1_pretender_http` + entry scan с K/D.
- Snapshot `nb1_funnel_columns`: Watch OK / NW 1h / EMA M15 / EMA 1h.

### 2026-12-07 — watch-scan батчами по 50: постепенное наполнение претендентов

- Полный top-N: `EM6_BYBIT_WATCH_BATCH_SIZE=50`, merge + снятие только в батче.

### 2026-12-07 — entry research v4: 20 баров × 5 TF (NW, стох, EMA, RSI, объём, BTC, рынок)

- `entry_context_v4.py` → `em6_bybit_entry_research.context_json.entry_context_v4`.

### 2026-12-07 — журнал входа NB1: nb1_entry_audit + entry_research v3

- При OPEN: `nb1_entry_audit` в `entry_json` (претендент при сигнале/открытии, EMA/K/D, M5); `em6_bybit_entry_research` schema **3**.

### 2026-12-07 — NB1 претендент полный: флэт, 1h NW, EMA, K/D; повтор на входе + M5

- **`nb1_pretender.py`**, `unified_watch`, `scan_stoch_entries_for_watch`; `HTF_INTERVAL=60`; UI 1h.

### 2026-12-06 — флэт 6h, без флэта на NB1 watch, сняты 3TF/4TF, вход ≤6 мин

- **Код:** `EM6_BYBIT_FLAT_LOOKBACK_HOURS=6`; претендент NB1 без флэта; `unified_watch` без 3TF/4TF; `SMOOTHER_SIGNAL_MAX_AGE_MS=360000`.
- **Док:** TZ §2 / §3, `nv-project.mdc`.

### 2026-12-06 — NB1 watch/вход: согласованные правила в TZ §2.1 / §3

- **Док:** претендент — M15 %D + **1h NW** (вместо 4h), EMA20/60 на M15 и 1h, стох K/D (пересечение и направление) на M15 и 1h; вход — повтор watch + **M5** NW, ≤9 мин.
- **Код:** до команды «внедряй» в prod может оставаться **4h** без EMA/KD (`EM6_BYBIT_HTF_INTERVAL=240`).

### 2026-12-05 — UI: живые сделки + графики 10 претендентов, реже сверка закрытых

- Экран: деньги/открытые каждую секунду; свечи претендентов — топ 10 на стратегию; журнал закрытых 45s/120s.

### 2026-12-05 — unified watch top-500 (NB1+NB3 one pass)

- `unified_watch.py`: общий скан вместо двух циклов по 500.

### 2026-12-05 — NB3 watch async + UI open PnL during scan

- Скан NB3 в фоне (не блокирует watch_scan ~7 мин); не сбрасывать список при пустом скане; меньше REST на символ; UI не держит open_trades на watch-scan.

### 2026-12-05 — NB3 вход: M3→очередь, M5 exit + NW M3

- FSM `nb3_entry.py`; скан на M3 (`EM6_NB3_ENTRY_ARROW_INTERVAL`); выход как NB1/NB2.

### 2026-12-05 — watch universe: turnover ≥1M, NB3 флэт M15

- **`EM6_BYBIT_WATCH_MIN_TURNOVER_24H=1_000_000`** (Bybit `turnover24h`) для всех претендентов.
- **NB3:** `em6_entry_flat_blocked` на M15 как NB1.

### 2026-12-05 — НВ3 UI: шапка + список претендентов

- Карточка «Претенденты NB3» в metrics-band; фикс stabilize: NB1 watch_count больше не затирает nb3_candidates при скане.

### 2026-12-05 — НВ3 в UI: merge_public_snapshot

- `board.merge_public_snapshot` пробрасывает `nb3_candidates` / колонки (раньше терялись в ws-server).

### 2026-12-05 — fix watch-scan: претенденты снова собираются

- **`EM6_BYBIT_WATCH_ENRICH_RESEARCH=0`** (дефолт): убран тяжёлый research на каждый символ в watch (сканы не зависают часами).
- Partial re-check с 0 результатов больше не обнуляет кэш списков.

### 2026-12-05 — НВ3 UI как НВ1 (4 колонки NW/STOCH)

- Снапшот nb3: фаза `nb3_stoch_watch`; колонки **STOCH·▲/▼** как у NB1; CSS сетки на `#em6b-nb3-candidates-grid`.

### 2026-12-05 — НВ3: watch без торговли

- **Prod VPS:** **`EM6_NB3_TRADING=1`** — рыночные входы НВ3 на demo.
- Блок НВ3 под НВ2; фикс phase `nb3_stoch_watch` в watch-листе.

### 2026-12-05 — линия NB3 (копия NB1, журнал e6b3-)

- `nb3_store`, `nb3_stats`, блок UI «НВ3».
- **Претенденты NB3:** `nb3_watch.py` — **M3+M5+M15** %D все ≤**20** (long) или все ≥**80** (short); вход NW M5 с prefill стоха NB3.

### 2026-12-05 — сбор входа NB1 v2 (стох/NW M5…4h, BTC, биржа)

- **`entry_research.py`**: схема **v2** — стох + NW на **M5/M15/M30/1h/4h** у монеты и BTC, доходности, OI/объём/taker, альт-breadth; колонка **`context_json`** в `em6_bybit_entry_research`.
- **Претенденты**: `research_tf_stoch` / `research_tf_nw` в `entry_filters` при watch-scan.

### 2026-12-05 — 1h тренд-линии по 2 экстремумам (48h)

- Новые пачки (max/max + min/min) раз в **24h**, старые **не удаляются**; только TF **1h** на графике НВ.
- API `GET /api/em6-bybit/h1-trend-lines/{symbol}`, meta в `em6_bybit_meta`.

### 2026-12-05 — BE+ net ROE 1% → 2%, фикс clamp на бирже

- **`EM6_BYBIT_BE_PLUS_NET_ROE=2`**: пол BE+ считается по фактическому qty/плечу; profit-lock SL на Bybit не ослабляется при откате mark.
- Открытые с уже выставленным BE+ при тике подтягивают пол к +2%, если новый уровень жёстче.

### 2026-12-05 — НВ2 снова в прод: вход NW M15

- **`EM6_NB2_ENABLED=1`**, **`EM6_NB2_ENTRY_ARROW_INTERVAL=15`**; блок НВ2 на UI (3TF/4TF → стрелка на закрытой M15).
- На VPS в `.env`: `EM6_NB2_ENABLED=1`, `EM6_NB2_ENTRY_ARROW_INTERVAL=15`.

### 2026-12-05 — стох-зоны претендентов: снова 25/75

- **`EM6_BYBIT_STOCH_LONG_MAX=25`**, **`EM6_BYBIT_STOCH_SHORT_MIN=75`** (дефолт в `config.py` + сортировка в UI).

### 2026-12-05 — стох-зоны претендентов: 25/75 → 28/72 (откат)

- Кратко было 28/72; вернули 25/75 (см. запись выше).

### 2026-12-05 — стох-зоны watch/вход: 30/70 → 25/75

- Ранее: 25/75 (см. запись выше за 28/72).

### 2026-12-05 — вход NB1: M3 → M5 + сброс статистики

- **Вход:** дефолт `EM6_BYBIT_ENTRY_ARROW_INTERVAL` = **5** (NW-стрелка на закрытой **M5**); UI и `TZ.md`.
- **Сброс журнала:** **05.12.2026 ~12:45 MSK** (`stats_reset_ms=1796463902455`) — удалено NB1: **153** сделки + stats; NB2: **5** строк; baseline ≈ **22215.93 USDT**; `EM6_BYBIT_ENTRY_ARROW_INTERVAL=5` в `.env` на VPS.

### 2026-12-05 — полный сброс журнала и статистики (только NB1)

- **Когда:** 05.12.2026 **04:57:47 MSK** (`stats_reset_ms` = `1796435867669`).
- **Почему:** пользователь закрыл все позиции на бирже; статистика с чистого листа.
- **Удалено:** NB1 — 16 `em6_bybit_trades` + 16 `em6_bybit_trade_stats`; NB2 — 25 `nb2_trades` (журнал пуст, торговля NB2 выключена).
- **Baseline:** `wallet_baseline_usdt` ≈ **22773.99 USDT**.
- **Скрипт:** `scripts/em6_reset_all_trades.py`; Redis snapshot очищен; restart engine + ws-server.

### 2026-12-05 — NB2 остановлен, UI только NB1

- **`EM6_NB2_ENABLED=0`** (дефолт в `config.py` и на VPS); торговля и скан входа NB2 не выполняются.
- Журнал **`nb2_trades`** очищен (`scripts/purge_nb2_journal.py`); общая статистика — **только NB1**.
- Блок NB2 убран со страницы НВ (`index.html`, `em6_bybit.js`).

### 2026-12-04 — два журнала NB1/NB2: причина входа и поля биржи

- Зафиксировано в **`TZ.md` §5.1**: раздельные списки, статистика по линии, поля сделки.
- Модуль **`trade_audit.py`**: `entry_reason`, `exit_reason_label`, `exchange_*`, `enrich_trade_row`.
- При открытии в `entry_json` пишется снимок **`entry_reason`** (в UI колонок нет — только БД для проверки).
- NB1 closed не смешивается с `e6b2-*`.

### 2026-12-04 — полный сброс журнала и статистики НВ

- **Когда:** 04.12.2026 **23:38:32 MSK** (`stats_reset_ms` = `1796416712542` в SQLite meta `em6_bybit_meta`).
- **Почему:** пользователь закрыл все позиции на demo; обнулить открытые/закрытые и счётчики UI.
- **Что удалено:** NB1 — 253 строки `em6_bybit_trades` + 250 `em6_bybit_trade_stats` + `em6_bybit_entry_research`; NB2 — 170 строк `nb2_trades`.
- **Baseline кошелька после сброса:** `wallet_baseline_usdt` ≈ **22820.24 USDT** (на момент сброса).
- **Скрипт:** `scripts/em6_reset_all_trades.py` (коммит `314eab6`); очищен Redis `em6_bybit:snapshot`, рестарт engine + ws-server.
- **Дальше:** закрытые, WR и PnL в шапке — только сделки **после** этой метки; претенденты watch не сбрасывались.

### 2026-12-04 (стопы, UI, журнал, только свои входы)

- Вход **только по правилам**; подхват чужих позиций на demo отключён.
- Время входа с **исполнений биржи** (`entry_fill_ms`); в списке открытых — слияние с журналом при кривых датах (XPL).
- График: синяя линия/точка входа; стабильный UI без мигания при сканах; 4 панели кандидатов, блок 3TF/4TF стох.
- Стопы на Bybit: подтверждение после установки, повторы, **одна ступень трейла за тик**, перевыставление trailing после BE+ если пропал.
- Закрытые и статистика — **журнал бота** после сброса счётчика, не вся история аккаунта.
- База **entry research** (стох, стрелки NW, лаг до open).
- Deploy: при изменениях движка перезапускается и ws-server.

### 2026-12-03 (`nw_smoother`: полный цикл «НВ»)

- Модуль **`em6_bybit`** ставит ордера на **api-demo.bybit.com**.
- Watch: топ-500, M15 %D + 4H; entry: M5 стрелка NW; Redis **`em6_bybit:snapshot`**.
- Два скана: watch каждые 5 мин; entry после каждой M5.
- Выход: жёсткий SL, трейл с +15%, BE+, stoch-trail M15.
- Маржа $50 ×10, до 50 позиций.

### 2026-12-02 (UI «НВ», NW Smoothers)

- Одна вкладка **НВ**; журнал закрытых em6; график с NW.

### Ранее (кратко)

- Ноябрь 2026: переход с NW Envelope 1h на smoother + стох-watch; универс 400→500; журнал `entry_json`, stats API.