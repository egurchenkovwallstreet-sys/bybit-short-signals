# НВ only: ежедневный анализ, сжатие диска, контроль сервера

**Сервер:** `129.101.127.78` (`/opt/signals`)  
**БД:** `/opt/signals/data/research/research.db` (отдельно от `paper_strategy.db`)  
**Прогон:** до **2 job/час** → [MANUAL_QUEUE.md](./MANUAL_QUEUE.md)

## Ответ: да, можем

1. **Качаем и считаем** → пишем в БД (бары + недельные summary).  
2. **Раз в сутки** (ночью) — **анализ** накопленного, выводы в **компактные таблицы** (`pattern_daily`, `rule_candidates`).  
3. **Очистка** сырых баров за обработанные дни — **суть сохранена** в summary + rules.  
4. **Перед каждым job** — проверка load/RAM; при перегрузе — `skipped`.

Память (RAM) на NV (~3.8 GiB): job **не держит демон**; один процесс, после exit RAM освобождается. «Чистить память» = не накапливать parquet в RAM, `del` + один job.

---

## Что хранить всегда (мало места)

| Таблица | Содержание | Порядок размера |
|---------|------------|-----------------|
| `universe_*` | топ‑200 снимки | KB |
| `job_queue` | статусы | MB |
| `week_summary` | OHLC stats недели + JSON core индикаторов (median/last) | ~1–5 KB/job |
| `pattern_daily` | агрегаты по символу/TF: корреляции, частые режимы | KB–MB/день |
| `rule_candidates` | правила с N, WR%, avg_ret (текст + числа) | KB/день |
| `analysis_log` | что удалили, checksum выборки | KB |

## Что удаляем после дневного анализа

| Таблица | Когда | Условие |
|---------|--------|---------|
| `bar_features` | после `daily_digest` для `week_id` | `week_id < cutoff` и job `done` |
| `m5_mtf_features` | то же | опционально, если MTF уже свёрнут в summary |
| старые `failed` job | по желанию | > 30 дней |

**Суть не теряется:** из `bar_features` до удаления считаем:
- распределения ключевых ID (median, p25, p75) → `week_summary.summary_json`
- лучшие однофакторные правила за неделю → `rule_candidates`
- счётчики режимов (тренд/флэт) → `pattern_daily`

---

## Ежедневный цикл (ручной или cron 04:30 MSK)

```
1. research_health_check.py   → exit 1 если не грузить
2. research_daily_digest.py   → READ bar_features за вчера/новые weeks
                               → INSERT pattern_daily, rule_candidates
                               → UPDATE week_summary (merge)
3. research_prune.py          → DELETE bar_features WHERE digested=1
                               → VACUUM (редко, раз в неделю) или PRAGMA incremental_vacuum
```

**Не трогаем:** prod PM2, `paper_strategy.db`, Redis.

---

## Проверка сервера (каждый job + раз в день)

| Проверка | Порог НВ (v1) | Действие |
|----------|----------------|----------|
| `loadavg(1m)` | > **3.0** | skip job |
| `MemAvailable` | < **1.0 GiB** | skip job |
| диск `/` free | < **5 GiB** | skip job + alert в `analysis_log` |
| PM2 signal-engine | not online | skip job (опционально) |

Лог: `data/research/health.log` (ротация 7 дней).

---

## Сжатие без потери смысла (правила)

1. **Не хранить 100 колонок на каждом баре** вечно — только на время до digest.  
2. В **week_summary** оставлять **HTF Core 25** + 10 ключевых (EMA200 dist, ADX, RSI, ATR%, BB width, vol_ratio).  
3. **rule_candidates** — одна строка на правило: `feature, op, thr, tf, horizon, n, p_hit, avg_ret, week_ids_json`.  
4. Старые rules **мерджить** по ключу (увеличивать N), не дублировать тысячи строк.

Оценка после prune: **~95%** меньше места чем полный `bar_features` за те же недели.

---

## Cron на НВ (пример, после появления скриптов)

```cron
# каждые 30 мин — один job (2/час)
15,45 * * * * cd /opt/signals && nice -n 19 .venv/bin/python3 scripts/research_run_one_job.py >> data/research/job.log 2>&1

# раз в день digest + prune
30 1 * * * cd /opt/signals && nice -n 19 .venv/bin/python3 scripts/research_daily_digest.py && .venv/bin/python3 scripts/research_prune.py >> data/research/digest.log 2>&1
```

(Время UTC на сервере — подстроить под 04:30 MSK.)

---

## Связь с индикаторами

Версия признаков: `indicators-top100-v1`. Digest считает только по **заранее заданному списку ID** для mining (см. INDICATORS_TOP100.md), не по всем 100 на каждом баре вечно.