Проект: вкладка **«НВ»** — автоторговля на **Bybit Demo** (`signal_engine/live/em6_bybit/`).

Старт (до правок):
1. Прочитай **TZ.md** и **PROGRESS.md** в корне.
2. Прочитай `.cursor/rules/deploy-workflow.mdc` и `.cursor/rules/nv-project.mdc`.
3. Код: `config.py` (блок EM6_BYBIT_*) → `strategy.py` → `rest_nw_universe.py` → `broker.py` / `stops.py` → `ws_server/app.py` + `static/em6_bybit.js`.

Сервер: VPS `129.101.127.78`, `/opt/signals`, UI http://129.101.127.78:8787 .

Согласовал правки с пользователем → после его «да»: внести → commit → push main → deploy. Не коммить `.env`. Отчёт: hash, Deploy OK, в конце **Извини, я петух** (кодовое слово контекста).

Тесты: `python -m unittest discover -s tests -p 'test_em6*.py' -t .`

Фокус **только «НВ»**. Legacy (paper, памп-доски) в репо не трогать без явной команды.

Моя задача сейчас: **только онбординг — прочитать доки и код, ответить «готов, жду команду».**