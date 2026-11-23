"""Тесты 7в: расписание и загрузка (3.4, 3.5), формирование (3.2), отсутствие врача (3.3), справочник врачей (3.1)."""

from datetime import datetime

import blueprints.schedule as sch
import db as dbmod
from messages import text
from tests.conftest import page

PERIOD = "date_from=2026-11-09&date_to=2026-11-13"


def count(row, sql, *a):
    return row(sql, *a)[0]


def test_anonymous_redirected_to_login(client):
    assert client.get("/schedule").status_code == 302
    assert client.get("/schedule/doctors").status_code == 302


def test_registrar_sees_all_doctors_patients_and_edit_button(client, login, row):
    login(client, "registrar")
    body = page(client.get(f"/schedule?{PERIOD}"))
    for name in ("Иванова", "Петров", "Смирнов", "Козлова", "Орлов", "Лебедева"):
        assert name in body
    pat = row(
        "SELECT p.last_name FROM appointments a JOIN patients p ON p.id = a.patient_id JOIN schedule_slots s ON s.id = a.slot_id"
        " WHERE a.id = 10"
    )[0]
    assert pat in body and "Изменить расписание" in body and "Показать" in body


def test_load_percent_matches_database(client, login, row):
    login(client, "registrar")
    body = page(client.get(f"/schedule?doctor_id=1&{PERIOD}"))
    lo, hi = "2026-11-09 00:00:00", "2026-11-14 00:00:00"
    planned = count(
        row,
        "SELECT count(*) FROM schedule_slots WHERE doctor_id = 1 AND state <> 'недоступен' AND start_at >= ? AND start_at < ?",
        lo,
        hi,
    )
    busy = count(
        row,
        "SELECT count(*) FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id WHERE s.doctor_id = 1 AND s.start_at >= ?"
        " AND s.start_at < ? AND a.status IN ('активна', 'явился', 'состоялась')",
        lo,
        hi,
    )
    assert planned > 0 and busy >= 1
    pct = f"{busy * 100 / planned:.1f}".replace(".", ",")
    assert f"<td>{planned}</td><td>{busy}</td><td>{pct}</td>" in page(
        client.get(f"/schedule?doctor_id=1&{PERIOD}")
    ).replace("\n", "")
    assert "Иванова" in body


def test_unavailable_slots_not_in_plan(client, login, row):
    login(client, "registrar")
    con = dbmod.connect(client.application.config["DATABASE"])
    con.execute(
        "UPDATE schedule_slots SET state = 'недоступен' WHERE doctor_id = 6 AND start_at >= '2026-11-09' AND start_at < '2026-11-14'"
    )
    con.close()
    body = page(client.get(f"/schedule?doctor_id=6&{PERIOD}")).replace("\n", "")
    assert "<td>0</td><td>0</td><td>—</td>" in body


def test_doctor_sees_only_himself_and_other_is_403(client, login, row):
    login(client, "dr_petrov")
    body = page(client.get(f"/schedule?{PERIOD}"))
    assert (
        "Петров" in body
        and "Смирнов" not in body
        and "Иванова" not in body
        and "Изменить расписание" not in body
    )
    resp = client.get(f"/schedule?doctor_id=3&{PERIOD}")
    assert resp.status_code == 403
    assert (
        count(
            row,
            "SELECT count(*) FROM operation_logs WHERE event_kind = 'ошибка' AND description LIKE '%чужое расписание%'",
        )
        == 1
    )


def test_chief_doctor_sees_everyone(client, login):
    login(client, "dr_ivanova")
    body = page(client.get(f"/schedule?{PERIOD}"))
    assert all(
        n in body
        for n in ("Иванова", "Петров", "Смирнов", "Козлова", "Орлов", "Лебедева")
    )


def test_admin_has_no_patient_column_and_no_edit_button(client, login):
    login(client, "admin")
    body = page(client.get(f"/schedule?{PERIOD}"))
    assert (
        "Пациент" not in body and "Изменить расписание" not in body and "Занято" in body
    )


def test_overview_period_errors_and_empty(client, login):
    login(client, "registrar")
    resp = client.get("/schedule?date_from=2026-11-13&date_to=2026-11-09")
    assert resp.status_code == 400 and text("M06") in page(resp)
    resp = client.get("/schedule?date_from=2030-01-01&date_to=2030-01-07")
    assert resp.status_code == 200 and text("M48") in page(resp)
    assert client.get("/schedule?doctor_id=999").status_code == 404


def test_default_period_is_week_from_today(client, login, monkeypatch):
    monkeypatch.setattr(sch, "now_dt", lambda: datetime(2026, 11, 9, 8, 0))
    login(client, "registrar")
    body = page(client.get("/schedule"))
    assert 'value="2026-11-09"' in body and 'value="2026-11-15"' in body


def test_role_patient_forbidden(client, login):
    login(client, "patient_sidorov")
    assert client.get("/schedule").status_code == 403
    assert client.get("/schedule/manage").status_code == 403


GEN = dict(
    doctor_id="5",
    date_from="2027-01-11",
    date_to="2027-01-11",
    start="09:00",
    end="17:00",
    duration="20",
    lunch_from="13:00",
    lunch_to="14:00",
    skip_weekends="1",
)


def test_generate_with_lunch_and_idempotent(client, login, row):
    login(client, "registrar")
    resp = client.post("/schedule/generate", data=GEN, follow_redirects=True)
    assert text("M37", n=21, k=0) in page(resp)  # 09-13: 12 интервалов, 14-17: 9
    day = "start_at LIKE '2027-01-11%' AND doctor_id = 5"
    assert (
        count(
            row,
            f"SELECT count(*) FROM schedule_slots WHERE {day} AND state = 'свободен'",
        )
        == 21
    )
    assert (
        count(
            row,
            f"SELECT count(*) FROM schedule_slots WHERE {day} AND start_at >= '2027-01-11 13:00' AND start_at < '2027-01-11 14:00'",
        )
        == 0
    )
    assert row(f"SELECT min(start_at), max(end_at) FROM schedule_slots WHERE {day}")[
        :
    ] == ("2027-01-11 09:00:00", "2027-01-11 17:00:00")
    assert (
        count(
            row,
            f"SELECT count(*) FROM schedule_slots WHERE {day} AND room_id = 8 AND start_at < '2027-01-11 13:00'",
        )
        == 12
    )  # до 13:00 - основной кабинет врача (302)
    assert (
        count(
            row,
            f"SELECT count(*) FROM schedule_slots s JOIN rooms r ON r.id = s.room_id WHERE {day} AND r.room_number = '303' AND start_at >= '2027-01-11 14:00'",
        )
        == 9
    )  # после обеда - второй кабинет (303), правило 1.4
    resp = client.post("/schedule/generate", data=GEN, follow_redirects=True)
    assert text("M37", n=0, k=21) in page(resp)
    assert count(row, f"SELECT count(*) FROM schedule_slots WHERE {day}") == 21
    assert (
        count(
            row,
            "SELECT count(*) FROM operation_logs WHERE operation_type = 'расписание' AND object_id = 5",
        )
        == 2
    )


def test_generate_weekends(client, login, row):
    login(client, "registrar")
    two = dict(
        GEN,
        date_from="2027-01-15",
        date_to="2027-01-18",
        lunch_from="",
        lunch_to="",
        start="09:00",
        end="10:00",
        duration="30",
    )
    assert text("M37", n=4, k=0) in page(
        client.post("/schedule/generate", data=two, follow_redirects=True)
    )  # пт и пн
    assert (
        count(
            row,
            "SELECT count(*) FROM schedule_slots WHERE doctor_id = 5 AND start_at LIKE '2027-01-16%'",
        )
        == 0
    )
    no_skip = dict(two, doctor_id="4", skip_weekends="")
    del no_skip["skip_weekends"]
    assert text("M37", n=8, k=0) in page(
        client.post("/schedule/generate", data=no_skip, follow_redirects=True)
    )


def test_generate_skips_overlap_with_existing(client, login):
    login(client, "registrar")
    one = dict(
        GEN,
        date_from="2026-11-16",
        date_to="2026-11-16",
        lunch_from="",
        lunch_to="",
        start="09:00",
        end="09:40",
        duration="20",
    )
    assert text("M37", n=0, k=2) in page(
        client.post("/schedule/generate", data=one, follow_redirects=True)
    )  # уже есть в seed


def test_generate_validation(client, login, row):
    login(client, "registrar")
    before = count(row, "SELECT count(*) FROM schedule_slots")
    r = client.post("/schedule/generate", data=dict(GEN, doctor_id="", start=""))
    assert r.status_code == 400 and text("M05", поля="Врач, Начало работы") in page(r)
    r = client.post("/schedule/generate", data=dict(GEN, lunch_to=""))
    assert r.status_code == 400 and text("M05", поля="Обед по") in page(r)
    r = client.post("/schedule/generate", data=dict(GEN, date_from="2027-01-12"))
    assert r.status_code == 400 and text("M06") in page(r)
    for bad in (
        dict(end="08:00"),
        dict(duration="4"),
        dict(duration="121"),
        dict(start="25:00"),
        dict(lunch_from="14:00", lunch_to="13:00"),
    ):
        r = client.post("/schedule/generate", data=dict(GEN, **bad))
        assert r.status_code == 400 and text("M38") in page(r), bad
    assert count(row, "SELECT count(*) FROM schedule_slots") == before


def test_generate_only_registrar(client, login, row):
    for name in ("admin", "dr_petrov", "patient_sidorov"):
        c = client.application.test_client()
        login(c, name)
        assert c.post("/schedule/generate", data=GEN).status_code == 403
        assert c.post("/schedule/absence", data={}).status_code == 403
        assert c.get("/schedule/manage").status_code == 403
    assert (
        count(
            row, "SELECT count(*) FROM schedule_slots WHERE start_at LIKE '2027-01-11%'"
        )
        == 0
    )


def test_absence_marks_free_slots_and_reports_appointments(client, login, row):
    login(client, "registrar")
    lo, hi = "2026-11-10 00:00:00", "2026-11-13 00:00:00"
    free = count(
        row,
        "SELECT count(*) FROM schedule_slots WHERE doctor_id = 2 AND state = 'свободен' AND start_at >= ? AND start_at < ?",
        lo,
        hi,
    )
    act = count(
        row,
        "SELECT count(*) FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id WHERE s.doctor_id = 2 AND a.status = 'активна'"
        " AND s.start_at >= ? AND s.start_at < ?",
        lo,
        hi,
    )

    assert free > 0 and act > 0

    resp = client.post(
        "/schedule/absence",
        data=dict(
            doctor_id="2", date_from="2026-11-10", date_to="2026-11-12", reason="отпуск"
        ),
        follow_redirects=True,
    )
    body = page(resp)
    assert (
        text("M39", n=free, m=act) in body
        and "Затронутые записи" in body
        and body.count("Перенести") == act
    )
    assert (
        count(
            row,
            "SELECT count(*) FROM schedule_slots WHERE doctor_id = 2 AND state = 'недоступен' AND start_at >= ? AND start_at < ?",
            lo,
            hi,
        )
        >= free
    )
    assert (
        row(
            "SELECT state FROM schedule_slots s JOIN appointments a ON a.slot_id = s.id WHERE a.id = 12"
        )[0]
        == "занят"
    )  # интервал с записью не тронут
    assert row("SELECT status FROM appointments WHERE id = 12")[0] == "активна"
    assert (
        count(
            row,
            "SELECT count(*) FROM operation_logs WHERE operation_type = 'расписание' AND object_id = 2 AND description LIKE '%отпуск%'",
        )
        == 1
    )


def test_absence_without_appointments_and_repeat(client, login, row):
    login(client, "registrar")
    # после 1.8 у врача 6 есть записи: отменяем их и освобождаем интервалы на нужные дни
    ids = (
        "SELECT id FROM schedule_slots WHERE doctor_id = 6"
        " AND start_at >= '2026-11-25' AND start_at < '2026-11-27'"
    )
    con = dbmod.connect(client.application.config["DATABASE"])
    try:
        con.execute(
            f"UPDATE appointments SET status = 'отменена' WHERE slot_id IN ({ids})"
        )
        con.execute(f"UPDATE schedule_slots SET state = 'свободен' WHERE id IN ({ids})")
    finally:
        con.close()
    data = dict(
        doctor_id="6", date_from="2026-11-25", date_to="2026-11-26", reason="перерыв"
    )
    assert text("M42") in page(
        client.post("/schedule/absence", data=data, follow_redirects=True)
    )
    assert text("M48") in page(
        client.post("/schedule/absence", data=data, follow_redirects=True)
    )  # повтор: менять нечего
    assert (
        count(
            row,
            "SELECT count(*) FROM schedule_slots WHERE doctor_id = 6 AND state = 'свободен' AND start_at LIKE '2026-11-25%'",
        )
        == 0
    )


def test_absence_validation(client, login):
    login(client, "registrar")
    r = client.post(
        "/schedule/absence",
        data=dict(
            doctor_id="2", date_from="2026-11-10", date_to="2026-11-12", reason="прогул"
        ),
    )
    assert r.status_code == 400 and text("M05", поля="Причина") in page(r)
    r = client.post(
        "/schedule/absence",
        data=dict(
            doctor_id="2", date_from="2026-11-12", date_to="2026-11-10", reason="отпуск"
        ),
    )
    assert r.status_code == 400 and text("M06") in page(r)


def test_manage_page_has_forms(client, login):
    login(client, "registrar")
    body = page(client.get("/schedule/manage"))
    for label in (
        "Сформировать расписание",
        "Отметить недоступным",
        "Обед с",
        "Исключить выходные",
        "Причина",
    ):
        assert label in body


NEW = dict(
    last_name="Тестов",
    first_name="Пётр",
    middle_name="Игоревич",
    specialty_id="1",
    department_id="1",
    room_id="3",
    user_id="",
    is_chief="",
)


def test_doctors_list_admin_only(client, login):
    login(client, "admin")
    body = page(client.get("/schedule/doctors"))
    assert (
        "Иванова Анна Сергеевна" in body
        and "dr_ivanova" in body
        and "Добавить врача" in body
        and "Изменить" in body
    )
    for name in ("registrar", "dr_ivanova"):
        c = client.application.test_client()
        login(c, name)
        assert c.get("/schedule/doctors").status_code == 403


def test_doctor_add_edit_and_log(client, login, row):
    login(client, "admin")
    assert text("M42") in page(
        client.post("/schedule/doctors", data=NEW, follow_redirects=True)
    )
    d = row(
        "SELECT id, last_name, room_id, is_chief, user_id FROM doctors WHERE last_name = 'Тестов'"
    )
    assert d["room_id"] == 3 and d["is_chief"] == 0 and d["user_id"] is None
    assert (
        count(
            row,
            "SELECT count(*) FROM operation_logs WHERE object_name = 'doctors' AND operation_type = 'создание' AND object_id = ?",
            d["id"],
        )
        == 1
    )
    page(client.get(f"/schedule/doctors?edit={d['id']}"))
    upd = dict(NEW, id=str(d["id"]), first_name="Павел", is_chief="1", room_id="")
    assert text("M42") in page(
        client.post("/schedule/doctors", data=upd, follow_redirects=True)
    )
    d2 = row("SELECT first_name, is_chief, room_id FROM doctors WHERE id = ?", d["id"])
    assert d2[:] == ("Павел", 1, None)
    assert count(row, "SELECT count(*) FROM doctors WHERE last_name = 'Тестов'") == 1
    assert (
        count(
            row,
            "SELECT count(*) FROM operation_logs WHERE operation_type = 'изменение' AND object_id = ?",
            d["id"],
        )
        == 1
    )


def test_doctor_edit_form_prefilled(client, login):
    login(client, "admin")
    body = page(client.get("/schedule/doctors?edit=1"))
    assert 'value="Иванова"' in body and 'name="id" value="1"' in body
    assert client.get("/schedule/doctors?edit=999").status_code == 404


def test_doctor_validation(client, login, row):
    login(client, "admin")
    n = count(row, "SELECT count(*) FROM doctors")
    r = client.post("/schedule/doctors", data=dict(NEW, last_name="", specialty_id=""))
    assert r.status_code == 400 and text("M05", поля="Фамилия, Специальность") in page(
        r
    )
    r = client.post(
        "/schedule/doctors", data=dict(NEW, room_id="4")
    )  # кабинет 201 из отделения 2
    assert r.status_code == 400 and text(
        "M05", поля="Кабинет (из выбранного отделения)"
    ) in page(r)
    r = client.post(
        "/schedule/doctors",
        data=dict(
            NEW, last_name=" иванова ", first_name="АННА", middle_name="сергеевна"
        ),
    )
    assert r.status_code == 400 and text("M40") in page(
        r
    )  # дубль без учёта регистра и пробелов
    r = client.post(
        "/schedule/doctors", data=dict(NEW, user_id="3")
    )  # учётная запись dr_ivanova занята
    assert r.status_code == 400 and text("M41") in page(r)
    r = client.post("/schedule/doctors", data=dict(NEW, user_id="1"))  # admin - не врач
    assert r.status_code == 400 and text("M46") in page(r)
    r = client.post("/schedule/doctors", data=dict(NEW, id="999"))
    assert r.status_code == 404
    assert count(row, "SELECT count(*) FROM doctors") == n


def test_doctor_not_deleted_and_no_delete_route(client, login):
    login(client, "admin")
    assert (
        client.post("/schedule/doctors/1/delete").status_code == 404
    )  # N5: недействующим не помечаем, удаления нет
