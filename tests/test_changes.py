"""Тесты 6в: перенос, отмена с подтверждением, освобождение интервала, явка и неявка, журнал."""

from datetime import datetime

import pytest

import db as dbmod
from blueprints import booking
from messages import text
from tests.conftest import page

SLOT, SLOT2 = (
    505,
    506,
)  # врач 1, 2026-11-10 09:00 и 09:20, оба свободны в начальных данных
DAY = datetime(2026, 11, 10, 8, 0)


@pytest.fixture
def clock(monkeypatch):
    t = [datetime(2026, 11, 9, 8, 0)]
    monkeypatch.setattr(booking, "now_dt", lambda: t[0])
    return t


@pytest.fixture
def sql(app):
    """Выполнить запрос (в том числе изменяющий) к базе теста; вернуть все строки."""

    def run(query, *args):
        con = dbmod.connect(app.config["DATABASE"])
        try:
            return con.execute(query, args).fetchall()
        finally:
            con.close()

    return run


@pytest.fixture
def appt(sql):
    """Создать запись пациента на интервал (интервал становится занятым); вернуть id записи."""

    def make(slot=SLOT, login="patient_sidorov", status="активна"):
        pid = sql(
            "SELECT p.id FROM patients p JOIN users u ON u.id = p.user_id WHERE u.login = ?",
            login,
        )[0][0]
        sql("UPDATE schedule_slots SET state = 'занят' WHERE id = ?", slot)
        sql(
            "INSERT INTO appointments (patient_id, slot_id, created_by_user_id, created_at, status) VALUES (?, ?, 2, '2026-11-08 12:00:00', ?)",
            pid,
            slot,
            status,
        )
        return sql("SELECT max(id) FROM appointments")[0][0]

    return make


def post(client, appt_id, action, **form):
    return client.post(f"/booking/{appt_id}/{action}", data=form, follow_redirects=True)


def status(sql, appt_id):
    return sql("SELECT status FROM appointments WHERE id = ?", appt_id)[0][0]


def state(sql, slot):
    return sql("SELECT state FROM schedule_slots WHERE id = ?", slot)[0][0]


def last_log(sql):
    return tuple(
        sql(
            "SELECT user_id, event_kind, operation_type, object_name, description FROM operation_logs ORDER BY id DESC LIMIT 1"
        )[0]
    )


def test_reschedule(client, login, sql, appt, clock):
    a = appt()
    login(client, "patient_sidorov")
    ask = page(post(client, a, "reschedule", slot_id=SLOT2, reason="Изменились планы"))
    assert (
        text(
            "M17",
            **{"старое время": "10.11.2026 09:00", "новое время": "10.11.2026 09:20"},
        )
        in ask
        and "Подтвердить перенос" in ask
    )
    assert (status(sql, a), state(sql, SLOT), state(sql, SLOT2)) == (
        "активна",
        "занят",
        "свободен",
    )  # без подтверждения ничего не изменилось
    done = page(
        post(
            client,
            a,
            "reschedule",
            slot_id=SLOT2,
            reason="Изменились планы",
            confirm="yes",
        )
    )
    assert text("M18", дата="10.11.2026", время="09:20") in done
    assert (
        status(sql, a) == "перенесена"
        and sql("SELECT change_reason FROM appointments WHERE id = ?", a)[0][0]
        == "Изменились планы"
    )
    new = sql(
        "SELECT id, patient_id, created_by_user_id, status FROM appointments WHERE slot_id = ? AND status = 'активна'",
        SLOT2,
    )
    assert len(new) == 1 and new[0][0] != a
    assert sql("SELECT patient_id FROM appointments WHERE id = ?", a)[0][0] == new[0][1]
    assert (state(sql, SLOT), state(sql, SLOT2)) == ("свободен", "занят")
    user_id, kind, op, obj, descr = last_log(sql)
    assert (
        (kind, op, obj) == ("операция", "перенос", "appointments")
        and "Изменились планы" in descr
        and str(new[0][0]) in descr
    )


def test_reschedule_without_reason_and_by_registrar(client, login, sql, appt, clock):
    a = appt()
    login(client, "registrar")
    assert text("M18", дата="10.11.2026", время="09:20") in page(
        post(client, a, "reschedule", slot_id=SLOT2, confirm="yes")
    )
    assert (
        "Причина" not in last_log(sql)[4]
        and sql("SELECT change_reason FROM appointments WHERE id = ?", a)[0][0] is None
    )


@pytest.mark.parametrize("target", ["busy", "same"])
def test_reschedule_to_busy_or_same_slot_refused(
    client, login, sql, appt, clock, target
):
    a = appt()
    if target == "busy":
        appt(SLOT2, "patient_morozov")
    login(client, "patient_sidorov")
    before = sql("SELECT count(*) FROM appointments")[0][0]
    assert text("M12") in page(
        post(
            client,
            a,
            "reschedule",
            slot_id=SLOT2 if target == "busy" else SLOT,
            confirm="yes",
        )
    )
    assert (
        status(sql, a) == "активна"
        and sql("SELECT count(*) FROM appointments")[0][0] == before
        and state(sql, SLOT) == "занят"
    )


FUTURE_SLOT = 510  # свободен в тестовой копии (conftest.TEST_FREE_SLOTS), позже 09:30


def test_reschedule_to_past_slot_refused(client, login, sql, appt, clock):
    a = appt(FUTURE_SLOT)  # интервал ещё впереди
    clock[0] = datetime(2026, 11, 10, 9, 30)
    login(client, "patient_sidorov")
    assert text("M11") in page(
        post(client, a, "reschedule", slot_id=SLOT2, confirm="yes")
    )  # 09:20 уже прошло
    assert (status(sql, a), state(sql, FUTURE_SLOT), state(sql, SLOT2)) == (
        "активна",
        "занят",
        "свободен",
    )


def test_cancel_with_confirmation_frees_slot(client, login, sql, appt, clock):
    a = appt()
    login(client, "patient_sidorov")
    ask = page(post(client, a, "cancel"))
    assert (
        text("M15", дата="10.11.2026", время="09:00", врач="Иванова А. С.") in ask
        and "Да, отменить запись" in ask
        and "Нет, оставить" in ask
    )
    assert (status(sql, a), state(sql, SLOT)) == ("активна", "занят")
    assert text("M16") in page(post(client, a, "cancel", confirm="yes"))
    assert (status(sql, a), state(sql, SLOT)) == ("отменена", "свободен")
    uid = sql("SELECT id FROM users WHERE login = 'patient_sidorov'")[0][0]
    assert last_log(sql)[:4] == (uid, "операция", "отмена", "appointments")


def test_slot_free_again_after_cancel(client, login, sql, appt, clock):
    a = appt()
    login(client, "registrar")
    post(client, a, "cancel", confirm="yes")
    resp = client.post(
        f"/booking/new/{SLOT}", data={"card_number": "000104"}
    )  # новая запись на освобождённый интервал
    assert resp.status_code == 302 and state(sql, SLOT) == "занят"
    assert sorted(
        r[0] for r in sql("SELECT status FROM appointments WHERE slot_id = ?", SLOT)
    ) == ["активна", "отменена"]


def test_cancel_unavailable_slot_not_touched(client, login, sql, appt, clock):
    a = appt()
    sql("UPDATE schedule_slots SET state = 'недоступен' WHERE id = ?", SLOT)
    login(client, "registrar")
    post(client, a, "cancel", confirm="yes")
    assert (status(sql, a), state(sql, SLOT)) == ("отменена", "недоступен")


@pytest.mark.parametrize(
    "current,code",
    [("отменена", "M19"), ("перенесена", "M19"), ("неявка", "M19"), ("явился", "M19")],
)
def test_change_refused_for_non_active(client, login, sql, appt, clock, current, code):
    a = appt(status=current)
    login(client, "registrar")
    for action, form in (
        ("cancel", {"confirm": "yes"}),
        ("reschedule", {"slot_id": SLOT2, "confirm": "yes"}),
    ):
        assert text(code, статус=current) in page(post(client, a, action, **form))
    assert status(sql, a) == current and state(sql, SLOT2) == "свободен"


def test_cancel_and_reschedule_past_refused(client, login, sql, appt, clock):
    a = appt()
    clock[0] = datetime(2026, 11, 10, 9, 30)
    login(client, "registrar")
    assert text("M20") in page(post(client, a, "cancel", confirm="yes"))
    assert text("M20") in page(
        post(client, a, "reschedule", slot_id=507, confirm="yes")
    )
    assert (status(sql, a), state(sql, SLOT)) == ("активна", "занят")


@pytest.mark.parametrize(
    "result,expected", [("present", "явился"), ("absent", "неявка")]
)
def test_attendance(client, login, sql, appt, clock, result, expected):
    a = appt()
    clock[0] = DAY
    login(client, "registrar")
    assert text("M22", статус=expected) in page(
        post(client, a, "attendance", result=result)
    )
    assert (
        status(sql, a) == expected and state(sql, SLOT) == "занят"
    )  # интервал остаётся занятым
    assert (
        sql("SELECT attendance_marked_at FROM appointments WHERE id = ?", a)[0][0]
        == "2026-11-10 08:00:00"
    )
    assert (
        last_log(sql)[:4] == (2, "операция", "явка", "appointments")
        and expected in last_log(sql)[4]
    )
    assert text("M19", статус=expected) in page(
        post(client, a, "attendance", result="absent")
    )  # повторно нельзя


def test_noshow_keeps_slot_busy_for_booking(client, login, sql, appt, clock):
    a = appt()
    clock[0] = DAY
    login(client, "registrar")
    post(client, a, "attendance", result="absent")
    assert (
        client.post(f"/booking/new/{SLOT}", data={"card_number": "000104"}).status_code
        == 200
    )  # M12, второй записи нет
    assert sql("SELECT count(*) FROM appointments WHERE slot_id = ?", SLOT)[0][0] == 1


def test_attendance_only_on_appointment_day(client, login, sql, appt, clock):
    a = appt()  # «сегодня» 2026-11-09, приём 2026-11-10
    login(client, "registrar")
    assert text("M21") in page(post(client, a, "attendance", result="present"))
    assert status(sql, a) == "активна"
    clock[0] = datetime(2026, 11, 11, 8, 0)
    assert text("M21") in page(post(client, a, "attendance", result="present"))


def test_attendance_by_doctor_only_own(client, login, sql, appt, clock):
    a = appt()
    clock[0] = DAY
    login(client, "dr_petrov")
    assert text("M28") in page(post(client, a, "attendance", result="present"))
    assert status(sql, a) == "активна"
    client.get("/logout")
    login(client, "dr_ivanova")
    assert text("M22", статус="явился") in page(
        post(client, a, "attendance", result="present")
    )


def test_access_rules(client, login, sql, appt, clock):
    a = appt()
    errors_before = sql(
        "SELECT count(*) FROM operation_logs WHERE event_kind = 'ошибка'"
    )[0][0]
    login(client, "patient_morozov")  # чужая запись пациента - 404
    assert (
        client.post(f"/booking/{a}/cancel", data={"confirm": "yes"}).status_code == 404
    )
    assert (
        client.post(f"/booking/{a}/attendance", data={"result": "present"}).status_code
        == 403
    )  # пациент не отмечает явку
    client.get("/logout")
    login(client, "dr_ivanova")
    assert (
        client.post(f"/booking/{a}/cancel", data={"confirm": "yes"}).status_code == 403
    )  # врач не отменяет
    client.get("/logout")
    assert (
        client.post(f"/booking/{a}/cancel", data={"confirm": "yes"}).status_code == 302
    )  # без входа - на страницу входа
    assert status(sql, a) == "активна"
    assert (
        sql("SELECT count(*) FROM operation_logs WHERE event_kind = 'ошибка'")[0][0]
        == errors_before + 2
    )


def test_bad_input(client, login, sql, appt, clock):
    a = appt()
    clock[0] = DAY
    login(client, "registrar")
    assert text("M05", поля="Явка") in page(post(client, a, "attendance", result="x"))
    assert text("M05", поля="Новый интервал") in page(
        post(client, a, "reschedule", confirm="yes")
    )
    assert (
        client.post("/booking/9999/cancel", data={"confirm": "yes"}).status_code == 404
    )
    assert text("M05", поля="Новый интервал") in page(
        post(client, a, "reschedule", slot_id="99999999", confirm="yes")
    )
    assert status(sql, a) == "активна"
