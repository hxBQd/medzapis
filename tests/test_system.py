"""Тесты S18: журнал по периоду, виду и пользователю, состояние системы (БД, шлюз, очередь, сбои)."""

import os

import pytest

import db as dbmod
from messages import text
from tests.conftest import page

ERR = "Шлюз уведомлений недоступен, напоминание оставлено в очереди"  # seed: вид «ошибка», 2026-11-05 10:00
OP = "Оформлена запись на приём"  # seed: вид «операция»
EV = "Сформировано расписание приёма на 14 дней"  # seed: вид «событие»
BAD_LOGIN = "Неверный пароль, неудачных попыток: 1"  # seed: ошибка, 2026-11-07, user 3


@pytest.fixture
def adm(client, login):
    login(client, "admin")
    return client


def sql(app, query, *args, many=False):
    con = dbmod.connect(app.config["DATABASE"])
    try:
        cur = con.execute(query, args)
        return cur.fetchall() if many else cur.fetchone()
    finally:
        con.close()


def test_only_admin(client, login, app):
    base = sql(app, "SELECT count(*) FROM operation_logs WHERE event_kind = 'ошибка'")[
        0
    ]
    login(client, "registrar")
    assert client.get("/admin/log").status_code == 403
    assert client.get("/admin/state").status_code == 403
    assert client.post("/admin/state/check").status_code == 403
    assert (
        sql(app, "SELECT count(*) FROM operation_logs WHERE event_kind = 'ошибка'")[0]
        - base
        == 3
    )


def test_admin_lands_on_log(client, login):
    body = page(login(client, "admin", follow=True))
    assert "Журнал операций" in body and "Состояние системы" in body


def test_log_all_rows_newest_first(adm, app):
    total = sql(app, "SELECT count(*) FROM operation_logs")[0]
    body = page(adm.get("/admin/log"))
    assert f"Записей: {total}" in body and ERR in body and OP in body and EV in body
    assert body.index("2026-11-07 08:50:00") < body.index("2026-11-05 10:00:00")
    assert "admin" in body and "dr_ivanova" in body


@pytest.mark.parametrize(
    "kind,present,absent",
    [("ошибка", ERR, OP), ("операция", OP, ERR), ("событие", EV, OP)],
)
def test_filter_by_kind(adm, kind, present, absent):
    body = page(adm.get("/admin/log", query_string={"kind": kind}))
    assert present in body and absent not in body


def test_filter_by_period_inclusive(adm):
    body = page(adm.get("/admin/log?date_from=2026-11-05&date_to=2026-11-05"))
    assert ERR in body and BAD_LOGIN not in body
    body = page(adm.get("/admin/log?date_from=2026-11-06"))
    assert BAD_LOGIN in body and ERR not in body
    body = page(adm.get("/admin/log?date_to=2026-11-05"))
    assert ERR in body and BAD_LOGIN not in body


def test_filter_by_user_and_combined(adm):
    body = page(adm.get("/admin/log?user=3"))
    assert BAD_LOGIN in body and ERR not in body
    assert BAD_LOGIN in page(
        adm.get("/admin/log?user=3&kind=ошибка&date_from=2026-11-07&date_to=2026-11-07")
    )
    assert "Записей по заданным условиям нет" in page(
        adm.get("/admin/log?user=3&kind=операция&date_from=2026-11-07")
    )


def test_reversed_period_m06(adm, app):
    body = page(adm.get("/admin/log?date_from=2026-11-07&date_to=2026-11-01"))
    assert text("M06") in body


def test_bad_filter_values_m05(adm):
    body = page(adm.get("/admin/log?date_from=вчера&kind=прочее&user=abc"))
    assert text("M05", поля="Дата с, Вид, Пользователь") in body


def test_log_limit(adm, app):
    con = dbmod.connect(app.config["DATABASE"])
    con.executemany(
        "INSERT INTO operation_logs (user_id, logged_at, event_kind, operation_type, description) VALUES (1, '2026-12-01 10:00:00', 'событие', 'тест', ?)",
        [(f"строка {i}",) for i in range(600)],
    )
    con.close()
    total = sql(app, "SELECT count(*) FROM operation_logs")[0]
    body = page(adm.get("/admin/log"))
    assert (
        f"Записей: {total}, показаны последние 500" in body
        and body.count("<tr><td>") == 500
    )


def test_viewing_changes_nothing(adm, app):
    n = sql(app, "SELECT count(*) FROM operation_logs")[0]
    adm.get("/admin/log?kind=ошибка")
    adm.get("/admin/state")
    assert sql(app, "SELECT count(*) FROM operation_logs")[0] == n
    assert adm.post("/admin/log").status_code == 405


def test_state_ok(adm, app):
    body = page(adm.get("/admin/state"))
    q = dict(
        sql(
            app, "SELECT status, count(*) FROM notifications GROUP BY status", many=True
        )
    )
    assert "доступна" in body and "Шлюз уведомлений" in body and "доступен" in body
    assert f"ожидает – {q.get('ожидает', 0)}, ошибка – {q.get('ошибка', 0)}" in body
    assert "Последняя копия" in body and "нет данных" in body and "КБ" in body
    assert text("M49") not in body and ERR in body


def test_state_gateway_down_warning(adm, app):
    app.config["GATEWAY_MODE"] = "down"
    resp = adm.get("/admin/state")
    body = page(resp)
    assert resp.status_code == 200 and text("M49") in body and "недоступен" in body
    assert "ожидает –" in body  # очередь показывается и при сбое шлюза


def test_gateway_mode_from_env(adm):
    os.environ["MEDZAPIS_GATEWAY"] = "down"
    try:
        assert text("M49") in page(adm.get("/admin/state"))
    finally:
        del os.environ["MEDZAPIS_GATEWAY"]
    assert text("M49") not in page(adm.get("/admin/state"))


def test_state_db_failure_reported(adm, app):
    con = dbmod.connect(app.config["DATABASE"])
    con.execute("DROP TABLE notifications")
    con.close()
    resp = adm.get("/admin/state")
    body = page(resp)
    assert (
        resp.status_code == 200
        and text("M09") in body
        and "недоступна" in body
        and "нет данных" in body
    )


def test_check_logs_event(adm, app):
    n = sql(app, "SELECT count(*) FROM operation_logs")[0]
    body = page(adm.post("/admin/state/check", follow_redirects=True))
    assert "Состояние системы" in body and text("M49") not in body
    new = sql(app, "SELECT * FROM operation_logs ORDER BY id DESC", many=True)[
        : sql(app, "SELECT count(*) FROM operation_logs")[0] - n
    ]
    assert [(r["event_kind"], r["operation_type"], r["user_id"]) for r in new] == [
        ("событие", "проверка состояния", 1)
    ]


def test_check_with_gateway_down_logs_error(adm, app):
    app.config["GATEWAY_MODE"] = "down"
    body = page(adm.post("/admin/state/check", follow_redirects=True))
    assert text("M49") in body
    rows = sql(
        app,
        "SELECT event_kind, operation_type FROM operation_logs ORDER BY id DESC LIMIT 2",
        many=True,
    )
    assert {(r[0], r[1]) for r in rows} == {
        ("событие", "проверка состояния"),
        ("ошибка", "шлюз"),
    }
    assert "Шлюз уведомлений недоступен" in page(adm.get("/admin/state?x=1"))


def test_state_shows_at_most_10_errors(adm, app):
    con = dbmod.connect(app.config["DATABASE"])
    con.executemany(
        "INSERT INTO operation_logs (user_id, logged_at, event_kind, operation_type, description) VALUES (1, ?, 'ошибка', 'тест', ?)",
        [(f"2026-12-01 10:{i:02d}:00", f"сбой {i}") for i in range(15)],
    )
    con.close()
    body = page(adm.get("/admin/state"))
    assert (
        "сбой 14" in body
        and "сбой 5" in body
        and "сбой 4" not in body
        and ERR not in body
    )
