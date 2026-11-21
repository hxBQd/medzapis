# АИС «МедЗапись»

Прототип автоматизированной информационной системы поликлиники: запись на приём и электронные медицинские карты.
Flask + SQLite. Учётные записи для входа – в `seed_accounts.md`, объём и сценарии – в `scope_mvp.md`.

## Запуск на Windows (PowerShell или cmd)

```bat
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
flask --app app init-db
flask --app app run
```

Приложение откроется на http://127.0.0.1:5000. База создаётся из `db\schema.sql` и `db\seed.sql` в `instance\medzapis.db`
(`flask --app app init-db --force` пересоздаёт её с начальными данными).
Даты начальных данных (расписание, записи, медкарты, назначения, уведомления, журнал) считаются от «сегодня»
на момент создания базы: при каждом новом `init-db` всё сдвигается на текущий день. Для демонстрации с фиксированной датой:
`flask --app app init-db --force --today 2026-11-09` (в тестах опорная дата — `SEED_TODAY` в `tests/conftest.py`).
Рассылка напоминаний: кнопка на экране «Состояние системы» или `flask --app app send-reminders`.

В PowerShell, если `venv\Scripts\activate` запрещён политикой, выполните один раз:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## Тесты

```bat
python -m pytest -q
```

`tests\test_scenarios.py` проходит 10 демонстрационных сценариев из `scope_mvp.md` (раздел 6). В тестах «сегодня» – 09.11.2026.

## Скриншоты для отчёта

Автоматически (Playwright, Chromium, окно 1280×800, 16 снимков в папку `shots`):

```bat
python -m playwright install chromium
python make_screenshots.py
```

Скрипт сам запускает сервер на чистой базе с датой 09.11.2026 08:00 и входит под нужной ролью.

### Запасной вариант: снять вручную по `shots.json`

1. Запустите приложение (`flask --app app run`), в `seed_accounts.md` возьмите пароль нужной роли.
2. Для каждой записи `shots.json` войдите под `login`, откройте `url`, выполните `action`, сохраните снимок
   (Win+Shift+S) в файл `file` (папка `shots`). Окно браузера – 1280×800.
3. Чтобы данные совпали с описанием сценариев, запускайте на свежей базе. Для экранов, где важна дата (записи на
   сегодня, S04, S09), в `shots.json` и `scope_mvp.md` принято «сегодня» = 09.11.2026; на другой дате отметки явки и
   запись на «сегодня» могут вести себя иначе (M11, M21).

## Структура

`app.py`, `auth.py`, `db.py`, `messages.py`, `reminders.py` – ядро; `blueprints\` – экраны; `templates\`, `static\` –
интерфейс; `db\` – схема и начальные данные; `tests\` – тесты; `make_screenshots.py` – снимки экранов.
