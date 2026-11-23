"""Тесты 6г: самозапись, чужие данные, регистрация и дубль, напоминания (очередь, шлюз), выписка."""

from datetime import datetime

import pytest

import db as dbmod
import reminders
from blueprints import booking
from messages import text
from tests.conftest import page

SLOT, SLOT2 = 505, 506  # врач 1, 2026-11-10 09:00 и 09:20, свободны в начальных данных
OLD = {
    "last_name": "Сидоров",
    "first_name": "Алексей",
    "middle_name": "Иванович",
    "birth_date": "14.03.1985",
}  # карта 000101


@pytest.fixture
def clock(monkeypatch):
    t = [datetime(2026, 11, 9, 8, 0)]
    monkeypatch.setattr(booking, "now_dt", lambda: t[0])
    return t


@pytest.fixture
def sql(app):
    def run(query, *args):
        con = dbmod.connect(app.config["DATABASE"])
        try:
            return con.execute(query, args).fetchall()
        finally:
            con.close()

    return run


def uid(sql, login):
    return sql("SELECT id FROM users WHERE login = ?", login)[0][0]


def patient_id(sql, login):
    return sql(
        "SELECT p.id FROM patients p JOIN users u ON u.id = p.user_id WHERE u.login = ?",
        login,
    )[0][0]


def make_appt(sql, slot, login="patient_kuznetsova"):
    sql("UPDATE schedule_slots SET state = 'занят' WHERE id = ?", slot)
    sql(
        "INSERT INTO appointments (patient_id, slot_id, created_by_user_id, created_at, status) VALUES (?, ?, 1, '2026-11-08 12:00:00', 'активна')",
        patient_id(sql, login),
        slot,
    )
    return sql("SELECT max(id) FROM appointments")[0][0]


# ---------- личный кабинет ----------


def test_self_booking_appears_in_my_list(client, login, sql, clock):
    login(client, "patient_kuznetsova")
    resp = client.post(
        f"/booking/new/{SLOT}"
    )  # самозапись теми же функциями booking, карта берётся из учётной записи
    assert resp.status_code == 302
    appt = sql(
        "SELECT id, patient_id, status FROM appointments WHERE slot_id = ? AND status = 'активна'",
        SLOT,
    )
    assert len(appt) == 1 and appt[0][1] == patient_id(sql, "patient_kuznetsova")
    body = page(client.get("/my"))
    assert (
        "10.11.2026" in body
        and "09:00" in body
        and "активна" in body
        and "ожидает" in body
    )  # напоминание ожидает
    assert "Отменить запись" in body and "Перенести" in body and "Талон" in body


def test_my_shows_only_own_data(client, login, sql, clock):
    login(client, "patient_sidorov")
    body = page(client.get("/my"))
    assert "Сидоров" in body and "000101" in body and "1234567890123456" in body
    for other in ("Кузнецова", "000102", "2345678901234567", "Морозов", "000103"):
        assert other not in body
    other_rec = sql(
        "SELECT recommendations FROM medical_records WHERE appointment_id = 3 AND version_no = 1"
    )[0][0]
    assert other_rec and other_rec not in body  # чужая история обращений не видна


def test_foreign_appointment_is_404_and_roles(client, login, sql, clock):
    foreign = make_appt(sql, SLOT, "patient_kuznetsova")
    login(client, "patient_sidorov")
    assert client.get(f"/booking/{foreign}/ticket").status_code == 404
    assert client.get(f"/my/{foreign}/move").status_code == 404
    assert (
        client.post(f"/booking/{foreign}/cancel", data={"confirm": "yes"}).status_code
        == 404
    )
    assert (
        client.post(
            f"/booking/{foreign}/reschedule", data={"slot_id": SLOT2, "confirm": "yes"}
        ).status_code
        == 404
    )
    assert (
        sql("SELECT status FROM appointments WHERE id = ?", foreign)[0][0] == "активна"
    )
    assert (
        client.get("/patients").status_code == 403
    )  # пациент не работает с картотекой
    client.get("/logout")
    login(client, "registrar")
    assert (
        client.get("/my").status_code == 403
        and client.get("/my/extract").status_code == 403
    )


def test_patient_moves_and_cancels_own(client, login, sql, clock):
    a = make_appt(sql, SLOT)
    login(client, "patient_kuznetsova")
    assert str(SLOT2) in client.get(f"/my/{a}/move").get_data(
        as_text=True
    )  # свободный интервал того же врача предлагается
    ask = page(
        client.post(
            f"/booking/{a}/reschedule",
            data={"slot_id": SLOT2, "reason": "Изменились планы"},
            follow_redirects=True,
        )
    )
    assert "Подтвердить перенос" in ask
    done = page(
        client.post(
            f"/booking/{a}/reschedule",
            data={"slot_id": SLOT2, "reason": "Изменились планы", "confirm": "yes"},
            follow_redirects=True,
        )
    )
    assert text("M18", дата="10.11.2026", время="09:20") in done
    assert sql("SELECT status FROM appointments WHERE id = ?", a)[0][0] == "перенесена"
    new = sql(
        "SELECT id FROM appointments WHERE slot_id = ? AND status = 'активна'", SLOT2
    )[0][0]
    assert text("M16") in page(
        client.post(
            f"/booking/{new}/cancel", data={"confirm": "yes"}, follow_redirects=True
        )
    )
    assert sql("SELECT status FROM appointments WHERE id = ?", new)[0][0] == "отменена"
    assert [
        r[0]
        for r in sql("SELECT state FROM schedule_slots WHERE id IN (?, ?)", SLOT, SLOT2)
    ] == ["свободен", "свободен"]


# ---------- регистрация ----------


def test_register_new_patient(client, login, sql, clock):
    login(client, "registrar")
    form = {
        "last_name": "Орехов",
        "first_name": "Пётр",
        "middle_name": "Сергеевич",
        "birth_date": "03.04.1990",
        "phone": "+7 900 000-00-01",
        "policy_number": "9999888877776666",
    }
    resp = client.post("/patients/new", data=form, follow_redirects=True)
    last = sql("SELECT max(card_number) FROM patients")[0][0]
    assert (
        last == "000701"
        and text("M23", номер="000701") in page(resp)
        and "Орехов" in page(resp)
    )
    row = sql(
        "SELECT birth_date, phone, registered_at, user_id FROM patients WHERE card_number = '000701'"
    )[0]
    assert tuple(row) == ("1990-04-03", "+7 900 000-00-01", "2026-11-09 08:00:00", None)
    log = sql(
        "SELECT user_id, event_kind, operation_type, object_name FROM operation_logs ORDER BY id DESC LIMIT 1"
    )[0]
    assert tuple(log) == (uid(sql, "registrar"), "операция", "регистрация", "patients")
    assert "Орехов" in page(client.get("/patients?q=Орех")) and "000701" in page(
        client.get("/patients?q=9999888877776666")
    )
    assert (
        page(
            client.post(
                "/patients/new",
                data={**form, "last_name": "Орлов", "policy_number": ""},
                follow_redirects=True,
            )
        ).count("000702")
        >= 1
    )


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"last_name": "СИДОРОВ", "first_name": "алексей"},
        {"birth_date": "1985-03-14"},
        {"last_name": "  Сидоров "},
    ],
)
def test_register_duplicate_returns_existing_card(client, login, sql, clock, change):
    login(client, "registrar")
    before = sql("SELECT count(*) FROM patients")[0][0]
    resp = client.post("/patients/new", data={**OLD, **change}, follow_redirects=True)
    assert text("M24", номер="000101") in page(resp)
    assert (
        sql("SELECT count(*) FROM patients")[0][0] == before
    )  # новая карта не создана


def test_register_same_name_other_birth_date_is_new(client, login, sql, clock):
    login(client, "registrar")
    resp = client.post(
        "/patients/new", data={**OLD, "birth_date": "15.03.1985"}, follow_redirects=True
    )
    assert text("M23", номер="000701") in page(resp)


@pytest.mark.parametrize(
    "change,code,kw",
    [
        (
            {"last_name": "", "birth_date": ""},
            "M05",
            {"поля": "Фамилия, Дата рождения"},
        ),
        (
            {"first_name": "Иван", "last_name": "Новый", "birth_date": "31.02.2000"},
            "M26",
            {},
        ),
        (
            {"first_name": "Иван", "last_name": "Новый", "birth_date": "01.01.2027"},
            "M26",
            {},
        ),
        (
            {
                "first_name": "Иван",
                "last_name": "Новый",
                "birth_date": "01.01.2000",
                "policy_number": "1234567890123456",
            },
            "M25",
            {},
        ),
    ],
)
def test_register_validation(client, login, sql, clock, change, code, kw):
    login(client, "registrar")
    before = sql("SELECT count(*) FROM patients")[0][0]
    assert text(code, **kw) in page(
        client.post("/patients/new", data={**OLD, **change}, follow_redirects=True)
    )
    assert sql("SELECT count(*) FROM patients")[0][0] == before


# ---------- напоминания ----------


def run_reminders(app, now):
    with app.app_context():
        return reminders.run(now)


def tomorrow_active(sql):
    return sql(
        "SELECT a.id FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id "
        "WHERE a.status = 'активна' AND substr(s.start_at, 1, 10) = '2026-11-10'"
    )


def test_reminders_queue_and_send(app, sql):
    now = datetime(2026, 11, 9, 10, 0)
    due = [r[0] for r in tomorrow_active(sql)]
    queued = {r[0] for r in sql("SELECT appointment_id FROM notifications")}
    res = run_reminders(app, now)
    assert (
        res["new"] == len([a for a in due if a not in queued]) >= 1
        and res["failed"] == 0
    )
    for a in due:
        st, msg, contact = sql(
            "SELECT status, message_text, contact FROM notifications WHERE appointment_id = ?",
            a,
        )[0]
        assert st == "доставлено" and contact
        assert (
            msg.startswith("Напоминание: приём 10.11.2026 в ") and ", кабинет " in msg
        )
    again = run_reminders(app, now)  # повторный запуск: дублей нет, слать нечего
    assert (
        again["new"] == 0
        and again["delivered"] == 0
        and sql("SELECT count(*) FROM notifications WHERE appointment_id = ?", due[0])[
            0
        ][0]
        == 1
    )


def test_reminders_have_no_diagnoses_or_card_content(app, sql):
    run_reminders(app, datetime(2026, 11, 9, 10, 0))
    secrets = [r[0] for r in sql("SELECT name FROM diagnoses")] + [
        r[0]
        for r in sql(
            "SELECT recommendations FROM medical_records WHERE recommendations IS NOT NULL"
        )
    ]
    texts = [r[0] for r in sql("SELECT message_text FROM notifications")] + [
        r[0] for r in sql("SELECT description FROM operation_logs")
    ]
    assert not [t for t in texts for s in secrets if s in t]
    assert all("диагноз" not in t.lower() for t in texts)


def test_only_tomorrow_active_are_queued(app, sql):
    run_reminders(app, datetime(2026, 11, 9, 10, 0))
    rows = sql(
        "SELECT a.status, substr(s.start_at, 1, 10) FROM notifications n JOIN appointments a ON a.id = n.appointment_id "
        "JOIN schedule_slots s ON s.id = a.slot_id WHERE n.scheduled_at = '2026-11-09 10:00:00'"
    )
    assert rows and all(r[0] == "активна" for r in rows)
    appt = make_appt(
        sql, 510, "patient_sidorov"
    )  # интервал на завтра, но запись отменена
    sql("UPDATE appointments SET status = 'отменена' WHERE id = ?", appt)
    run_reminders(app, datetime(2026, 11, 9, 11, 0))
    assert (
        sql("SELECT count(*) FROM notifications WHERE appointment_id = ?", appt)[0][0]
        == 0
    )  # отменённой напоминание не ставится


def test_gateway_down_marks_error_and_keeps_appointments(app, sql):
    app.config["GATEWAY_MODE"] = "down"
    before = sql("SELECT id, status FROM appointments ORDER BY id")
    slots = sql("SELECT id, state FROM schedule_slots ORDER BY id")
    res = run_reminders(app, datetime(2026, 11, 9, 10, 0))
    assert res["failed"] >= 1 and res["delivered"] == 0
    assert sql("SELECT count(*) FROM notifications WHERE status = 'ожидает'")[0][0] == 0
    assert (
        sql(
            "SELECT count(*) FROM notifications WHERE status = 'ошибка' AND status_at = '2026-11-09 10:00:00'"
        )[0][0]
        == res["failed"]
    )
    assert (
        sql(
            "SELECT count(*) FROM operation_logs WHERE event_kind = 'ошибка' AND operation_type = 'отправка'"
        )[0][0]
        >= res["failed"]
    )
    assert (
        sql("SELECT id, status FROM appointments ORDER BY id") == before
        and sql("SELECT id, state FROM schedule_slots ORDER BY id") == slots
    )  # записи не блокируются
    app.config["GATEWAY_MODE"] = "ok"  # шлюз восстановлен: повторная отправка
    retry = run_reminders(app, datetime(2026, 11, 9, 10, 30))
    assert retry["delivered"] == res["failed"] and retry["failed"] == 0
    assert (
        sql(
            "SELECT count(*) FROM notifications WHERE status = 'ошибка' AND appointment_id IN (SELECT id FROM appointments WHERE status = 'активна')"
        )[0][0]
        == 0
    )


def test_send_reminders_command(app, clock):
    clock[0] = datetime(2026, 11, 9, 10, 0)
    app.config["GATEWAY_MODE"] = "down"
    out = app.test_cli_runner().invoke(args=["send-reminders"]).output
    assert text("M49") in out and "доставлено – 0" in out
    app.config["GATEWAY_MODE"] = "ok"
    out = app.test_cli_runner().invoke(args=["send-reminders"]).output
    assert (
        "Рассылка выполнена: доставлено – " in out
        and "доставлено – 0" not in out
        and text("M49") not in out
    )


def test_my_reminder_column_reflects_queue(client, login, sql, app, clock):
    a = make_appt(sql, SLOT)
    login(client, "patient_kuznetsova")
    assert "ожидает" in page(client.get("/my"))
    run_reminders(app, datetime(2026, 11, 9, 10, 0))
    assert (
        sql("SELECT status FROM notifications WHERE appointment_id = ?", a)[0][0]
        == "доставлено"
    )
    assert "доставлено" in page(client.get("/my"))


# ---------- выписка ----------


def test_extract_has_only_own_latest_versions_and_is_logged(client, login, sql, clock):
    login(client, "patient_sidorov")
    assert "000101" not in page(
        client.get("/my/extract")
    )  # без периода выписка не формируется
    body = page(client.get("/my/extract?date_from=01.11.2026&date_to=30.11.2026&go=1"))
    latest = sql(
        "SELECT recommendations, d.name FROM medical_records m JOIN diagnoses d ON d.id = m.diagnosis_id WHERE appointment_id = 1 AND version_no = 2"
    )[0]
    old = sql(
        "SELECT d.name FROM medical_records m JOIN diagnoses d ON d.id = m.diagnosis_id WHERE appointment_id = 1 AND version_no = 1"
    )[0][0]
    assert (
        "Сидоров" in body
        and "000101" in body
        and "14.03.1985" in body
        and latest[0] in body
        and latest[1] in body
    )
    assert (
        old not in body or old in latest[1]
    )  # прежняя версия не попадает в выписку (название может быть частью актуального)
    for other_rec in sql(
        "SELECT recommendations FROM medical_records m JOIN appointments a ON a.id = m.appointment_id WHERE a.patient_id <> 1 AND recommendations IS NOT NULL"
    ):
        assert other_rec[0] not in body
    assert "Кузнецова" not in body and "000102" not in body
    log = sql(
        "SELECT user_id, event_kind, operation_type, object_name, description FROM operation_logs ORDER BY id DESC LIMIT 1"
    )[0]
    assert (
        tuple(log[:4])
        == (uid(sql, "patient_sidorov"), "операция", "выписка", "patients")
        and "000101" in log[4]
        and latest[0] not in log[4]
    )


def test_extract_service_results_and_empty_period(client, login, sql, clock):
    login(client, "patient_kuznetsova")
    body = page(client.get("/my/extract?date_from=2026-11-01&date_to=2026-11-30&go=1"))
    result = sql(
        "SELECT result_text FROM examination_results e JOIN prescriptions p ON p.id = e.prescription_id WHERE p.appointment_id = 3"
    )[0][0]
    assert result in body and "Печать" in body
    empty = page(client.get("/my/extract?date_from=2030-01-01&date_to=2030-01-31&go=1"))
    assert text("M36") in empty and result not in empty


def test_extract_period_error_not_logged(client, login, sql, clock):
    login(client, "patient_sidorov")
    before = sql(
        "SELECT count(*) FROM operation_logs WHERE operation_type = 'выписка'"
    )[0][0]
    assert text("M06") in page(
        client.get("/my/extract?date_from=12.11.2026&date_to=10.11.2026&go=1")
    )
    assert (
        sql("SELECT count(*) FROM operation_logs WHERE operation_type = 'выписка'")[0][
            0
        ]
        == before
    )
