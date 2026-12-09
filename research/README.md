# Research: открытые данные, индикаторы, MTF

Контур **не зависит** от prod НВ (`em6_bybit`, demo-бот, UI).

| Документ | Назначение |
|----------|------------|
| [INDICATORS_TOP100.md](./INDICATORS_TOP100.md) | **Фиксированный** список 100 индикаторов (`indicators-top100-v1`) |
| [MTF_OVERLAY.md](./MTF_OVERLAY.md) | Наложение M15/M30/1h/4h на базовый TF (`mtf-overlay-v1`) |
| [MANUAL_QUEUE.md](./MANUAL_QUEUE.md) | Очередь top‑200, недели UTC |
| [RETENTION_NV.md](./RETENTION_NV.md) | **Только НВ:** 2×/час, дневной digest, чистка диска |
| [schema.sql](./schema.sql) | SQLite `research.db` (отдельно от prod) |

Данные: публичные OHLCV фьючерсов.  
Прогон: **вручную** по 1 job (монета × неделя × TF), TF: **M5, M15, M30, 1h, 4h**.

Следующий шаг кода: `scripts/research_run_one_job.py` + генератор очереди (по команде).