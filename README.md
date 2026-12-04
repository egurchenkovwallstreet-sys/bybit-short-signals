# «НВ» — автоторговля на Bybit Demo

Бот на сервере торгует **учебным счётом** Bybit: сканирует топ монет, входит по правилам NW/стох, выставляет стопы на бирже. Управление и мониторинг — вкладка **«НВ»** в браузере.

Подробности — [TZ.md](TZ.md). Журнал изменений — [PROGRESS.md](PROGRESS.md).

## Запуск (разработка)

Нужны Redis, зависимости из `requirements.txt`, `.env` с `BYBIT_DEMO_*` и `EM6_BYBIT_ENABLED=1`.

```bash
python -m collector          # опционально
python -m signal_engine      # em6_bybit внутри
python -m ws_server            # UI :8787
```

Prod: VPS, см. TZ.md «Деплой».

## Где код «НВ»

- `signal_engine/live/em6_bybit/` — логика и биржа
- `ws_server/static/em6_bybit.js` — интерфейс
- `tests/test_em6_*.py` — тесты

Остальные каталоги в репозитории — legacy, для «НВ» не документируются.