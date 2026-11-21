## 0.1. Разобрать #QUESTION (выполнено)

**Найдено пометок #QUESTION:** одна — `app.py`, перед `BLUEPRINT_MODULES`: «почему отсутствует blueprints.emr_orders.py».
(Вопрос «о блоках/модулях» — это тот же комментарий: он описывает список модулей с экранами.)

**Ответ.** Файл `blueprints/emr_orders.py` существует. В `BLUEPRINT_MODULES` его нет намеренно: `blueprints.emr.init_app(app)`
импортирует и регистрирует `emr_orders.bp` (маршруты `/emr/appointment/<aid>/rx`, `/emr/rx/<rid>/result`, `/emr/rx/<rid>/cancel`).
`create_app` вызывает `init_app` у каждого модуля из списка, поэтому `emr_orders` подключается через `emr`.

**Сверка списка и модулей** (9 в списке + `auth` отдельно + `emr_orders` через `emr`): в `blueprints/` лежит 10 модулей;
в списке нет только `emr_orders`; лишних записей (без файла) нет. В `app.blueprints` зарегистрированы:
admin, auth, booking, changes, day, emr, emr_orders, patient_area, reports, schedule, system.

**Последствия.**
- Добавить `blueprints.emr_orders` в список нельзя: повторная регистрация → `ValueError: The name 'emr_orders' is already registered`
  (проверено экспериментально). Нужно было бы убрать `emr.init_app`.
- Импорт `emr_orders` берёт `OPEN, _doctor, _error` из `emr`, а `emr` импортирует `load_orders` из `emr_orders` лениво
  (внутри функций) — это защита от циклического импорта; при будущих задачах 5.x–9.x сохранять.
- Побочное свойство: при отсутствии `emr_orders.py` приложение упало бы на `init_app` (в отличие от модулей списка,
  которые пропускаются при `ModuleNotFoundError`). Менять не требуется.

**Изменения:** `app.py` — только комментарий (пометка заменена ответом); логика не менялась.
**Проверки:** pytest без `test_scenarios.py` — 170 пройдено (в извлечённой копии нет `scope_mvp.md`, поэтому
`test_messages_verbatim_from_scope` и сценарии не запускались — к задаче не относятся).
