"""7ж: 10 демонстрационных сценариев из scope_mvp.md (раздел 6). «Сегодня» = 2026-11-09 08:00, база из seed.sql.
Сценарии, зависящие от предыдущих, повторяют их шаги вспомогательными функциями, поэтому каждый тест независим.
"""

import re
from datetime import datetime

import pytest

from blueprints import booking
from messages import text
from tests.conftest import page

TODAY = "2026-11-09"
NEW_RE = re.compile(r'href="/booking/new/(\d+)"')
SLOT_RADIO_RE = re.compile(r'name="slot_id" value="(\d+)"')
TICKET_RE = re.compile(r"/booking/(\d+)/ticket")
DOCTORS = {"Иванова": 1, "Петров": 2, "Смирнов": 3, "Лебедева": 6}


@pytest.fixture
def clock(monkeypatch):
    t = [datetime(2026, 11, 9, 8, 0)]
    monkeypatch.setattr(booking, "now_dt", lambda: t[0])
    return t


def msg(code, **kw):
    """Текст сообщения до первой подстановки (для сравнения с началом текста на странице)."""
    return text(code).split("{")[0]


def free_slots(client, doctor, d_from, d_to):
    return [
        int(x)
        for x in NEW_RE.findall(
            page(
                client.get(
                    f"/booking/search?doctor_id={DOCTORS[doctor]}&date_from={d_from}&date_to={d_to}"
                )
            )
        )
    ]


def appt_of(row, patient_id, order="DESC"):
    return row(
        f"SELECT id, status, slot_id FROM appointments WHERE patient_id = {patient_id} ORDER BY id {order}"
    )


def s1_register_booking(client, login, row):
    """Сценарий 1: регистратор записывает Сидорова к Ивановой на самый поздний свободный интервал сегодня."""
    login(client, "registrar")
    assert "Сидоров" in page(client.get("/patients?q=Сидоров"))
    card = row("SELECT card_number FROM patients WHERE last_name = 'Сидоров'")[0]
    slots = free_slots(client, "Иванова", TODAY, TODAY)
    assert slots, "на сегодня нет свободных интервалов"
    resp = client.post(
        f"/booking/new/{slots[-1]}", data={"card_number": card}, follow_redirects=True
    )
    return page(resp), slots[-1]


def s2_self_booking(client, login, row):
    """Сценарий 2: Кузнецова записывается к Петрову на первый свободный интервал завтра..+3 дня."""
    login(client, "patient_kuznetsova")
    slots = free_slots(client, "Петров", "2026-11-10", "2026-11-12")
    assert page(client.get(f"/booking/new/{slots[0]}"))
    resp = client.post(f"/booking/new/{slots[0]}", follow_redirects=True)
    return page(resp), slots[0]


def s3_reschedule(client, login, row):
    """Сценарий 3: перенос записи к Петрову на другой интервал (после s2)."""
    body, first = s2_self_booking(client, login, row)
    old = appt_of(row, 2)["id"]
    move = page(client.get(f"/my/{old}/move"))
    new_slot = [int(x) for x in SLOT_RADIO_RE.findall(move) if int(x) != first][0]
    ask = page(
        client.post(
            f"/booking/{old}/reschedule",
            data={"slot_id": new_slot, "reason": "Изменились планы"},
        )
    )
    done = page(
        client.post(
            f"/booking/{old}/reschedule",
            data={"slot_id": new_slot, "reason": "Изменились планы", "confirm": "yes"},
            follow_redirects=True,
        )
    )
    return old, first, new_slot, ask, done


def s5_noshow(client, login, row):
    """Сценарий 5: регистратор записывает Морозова к Смирнову на сегодня и отмечает неявку."""
    login(client, "registrar")
    card = row("SELECT card_number FROM patients WHERE last_name = 'Морозов'")[0]
    slot = free_slots(client, "Смирнов", TODAY, TODAY)[-1]
    client.post(f"/booking/new/{slot}", data={"card_number": card})
    aid = appt_of(row, 3)["id"]
    day = page(client.get(f"/booking/day?date={TODAY}&doctor_id=3"))
    assert "Морозов" in day and "Не пришёл" in day
    resp = client.post(
        f"/booking/{aid}/attendance", data={"result": "absent"}, follow_redirects=True
    )
    return aid, slot, page(resp)


def s6_visit(client, login, row):
    """Сценарий 6: Иванова принимает Сидорова: запись карты, назначение, результат."""
    s1_register_booking(client, login, row)
    aid = appt_of(row, 1)["id"]
    client.get("/logout")
    login(client, "dr_ivanova")
    assert "Сидоров" in page(client.get(f"/emr/today?date={TODAY}"))
    assert "Открыть приём" in page(client.get("/emr/patient/1"))
    form = {
        "complaints": "кашель, температура 37,5",
        "diagnosis": "I10",
        "recommendations": "обильное питьё, повторный приём через 7 дней",
    }
    saved = page(
        client.post(f"/emr/appointment/{aid}", data=form, follow_redirects=True)
    )
    added = page(
        client.post(
            f"/emr/appointment/{aid}/rx",
            data={"service_type_id": 1, "comment": "натощак"},
            follow_redirects=True,
        )
    )
    rid = row("SELECT id FROM prescriptions WHERE appointment_id = ?", aid)[0]
    result = page(
        client.post(
            f"/emr/rx/{rid}/result",
            data={"result_date": TODAY, "result_text": "Гемоглобин в норме"},
            follow_redirects=True,
        )
    )
    return aid, saved, added, result


def test_scenario_1_registrar_booking(client, login, clock, row):
    body, slot = s1_register_booking(client, login, row)
    assert (
        msg("M14") in body
        and "Талон на приём" in body
        and "Сидоров" in body
        and "16:40" in body
    )
    assert (
        row("SELECT status FROM appointments WHERE id = ?", appt_of(row, 1)["id"])[0]
        == "активна"
    )
    assert row("SELECT state FROM schedule_slots WHERE id = ?", slot)[0] == "занят"
    day = page(client.get(f"/booking/day?date={TODAY}"))
    assert "Сидоров" in day and "активна" in day


def test_scenario_2_self_booking(client, login, clock, row):
    body, slot = s2_self_booking(client, login, row)
    assert msg("M14") in body and "Талон на приём" in body and "Кузнецова" in body
    my = page(client.get("/my"))
    assert "Петров" in my and "активна" in my and "ожидает" in my


def test_scenario_3_reschedule(client, login, clock, row):
    old, first, new_slot, ask, done = s3_reschedule(client, login, row)
    assert msg("M17") in ask and "Подтвердить перенос" in ask
    assert msg("M18") in done
    assert row("SELECT status FROM appointments WHERE id = ?", old)[0] == "перенесена"
    new = row(
        "SELECT id, status, slot_id FROM appointments WHERE patient_id = 2 AND status = 'активна' ORDER BY id DESC"
    )
    assert new["slot_id"] == new_slot
    assert row("SELECT state FROM schedule_slots WHERE id = ?", first)[0] == "свободен"
    assert (
        row("SELECT change_reason FROM appointments WHERE id = ?", old)[0]
        == "Изменились планы"
    )
    assert "Талон на приём" in page(client.get(f"/booking/{new['id']}/ticket"))


def test_scenario_4_cancel(client, login, clock, row):
    old, first, new_slot, _, _ = s3_reschedule(client, login, row)
    new = row(
        "SELECT id FROM appointments WHERE patient_id = 2 AND status = 'активна' ORDER BY id DESC"
    )[0]
    ask = page(client.post(f"/booking/{new}/cancel"))
    assert msg("M15") in ask and "Нет, оставить" in ask and "Да, отменить запись" in ask
    assert (
        row("SELECT status FROM appointments WHERE id = ?", new)[0] == "активна"
    )  # «Нет, оставить» – ничего не отправляется
    page(client.post(f"/booking/{new}/cancel"))
    done = page(
        client.post(
            f"/booking/{new}/cancel", data={"confirm": "yes"}, follow_redirects=True
        )
    )
    assert (
        text("M16") in done
        and row("SELECT status FROM appointments WHERE id = ?", new)[0] == "отменена"
    )
    assert new_slot in free_slots(
        client, "Петров", TODAY, "2026-11-12"
    )  # интервал снова в списке


def test_scenario_5_noshow(client, login, clock, row):
    aid, slot, body = s5_noshow(client, login, row)
    assert msg("M22") in body
    assert row("SELECT status FROM appointments WHERE id = ?", aid)[0] == "неявка"
    assert row("SELECT state FROM schedule_slots WHERE id = ?", slot)[0] == "занят"


def test_scenario_6_visit(client, login, clock, row):
    aid, saved, added, result = s6_visit(client, login, row)
    assert msg("M32") in saved and "версия 1" in saved
    assert row("SELECT status FROM appointments WHERE id = ?", aid)[0] == "состоялась"
    assert text("M33") in added and text("M34") in result
    assert (
        row("SELECT status FROM prescriptions WHERE appointment_id = ?", aid)[0]
        == "выполнено"
    )
    assert (
        row(
            "SELECT result_text FROM examination_results WHERE prescription_id = (SELECT id FROM prescriptions WHERE appointment_id = ?)",
            aid,
        )[0]
        == "Гемоглобин в норме"
    )


def test_scenario_7_new_version(client, login, clock, row):
    aid, *_ = s6_visit(client, login, row)
    form = {
        "complaints": "кашель, температура 37,5",
        "recommendations": "обильное питьё, повторный приём через 7 дней",
    }
    assert msg("M30") in page(
        client.post(f"/emr/appointment/{aid}", data=dict(form, diagnosis="IX"))
    )  # класс – не сохраняется
    assert (
        row("SELECT count(*) FROM medical_records WHERE appointment_id = ?", aid)[0]
        == 1
    )
    ask = page(client.post(f"/emr/appointment/{aid}", data=dict(form, diagnosis="I11")))
    assert msg("M31") in ask and "Да, изменить диагноз" in ask
    done = page(
        client.post(
            f"/emr/appointment/{aid}",
            data=dict(form, diagnosis="I11", confirm="1"),
            follow_redirects=True,
        )
    )
    assert msg("M32") in done and "версия 2" in done
    assert (
        row("SELECT count(*) FROM medical_records WHERE appointment_id = ?", aid)[0]
        == 2
    )
    card = page(client.get("/emr/patient/1?versions=1"))
    assert "I10" in card and "I11" in card


def test_scenario_8_noshow_report(client, login, clock, row):
    s5_noshow(client, login, row)
    client.get("/logout")
    login(client, "admin")
    url = "/reports/noshow?date_from=2026-11-01&date_to=2026-11-30"
    body = page(client.get(url))
    assert "Морозов" in body
    csv = client.get(url + "&format=csv")
    assert (
        csv.status_code == 200
        and "text/csv" in csv.content_type
        and "Морозов" in csv.get_data(as_text=True)
    )
    assert msg("M06") in page(
        client.get("/reports/noshow?date_from=2026-11-30&date_to=2026-11-01")
    )
    assert text("M48") in page(
        client.get("/reports/noshow?date_from=2026-12-01&date_to=2026-12-31")
    )


def test_scenario_9_lockout(client, login, clock, row, app):
    for i in range(1, 5):
        assert text("M01") in page(
            login(client, "patient_morozov", f"wrong-{i}", follow=True)
        )
    assert text("M02") in page(login(client, "patient_morozov", "wrong-5", follow=True))
    good = page(
        login(client, "patient_morozov", follow=True)
    )  # пароль верный, но учётная запись заблокирована
    assert text("M02") in good and "Личный кабинет" not in good
    admin = app.test_client()
    login(admin, "admin")
    users = page(admin.get("/admin/users"))
    assert "заблокирована" in users
    uid = row("SELECT id FROM users WHERE login = 'patient_morozov'")[0]
    assert row("SELECT failed_attempts FROM users WHERE id = ?", uid)[0] == 5
    assert text("M42") in page(
        admin.post(f"/admin/users/{uid}/unblock", follow_redirects=True)
    )
    assert "Личный кабинет" in page(login(client, "patient_morozov", follow=True))
    assert row("SELECT failed_attempts FROM users WHERE id = ?", uid)[0] == 0
    log = page(admin.get("/admin/log"))
    assert "разблокирована" in log


def test_scenario_10_double_booking(client, login, clock, row, app):
    a, b = client, app.test_client()
    login(a, "patient_sidorov")
    login(b, "patient_kuznetsova")
    slot = free_slots(a, "Лебедева", TODAY, "2026-11-11")[0]
    assert page(a.get(f"/booking/new/{slot}"))
    assert slot in free_slots(b, "Лебедева", TODAY, "2026-11-11")
    assert page(b.get(f"/booking/new/{slot}"))
    done = page(b.post(f"/booking/new/{slot}", follow_redirects=True))
    assert msg("M14") in done and "Талон на приём" in done
    late = page(a.post(f"/booking/new/{slot}"))
    assert msg("M12") in late
    assert (
        row(
            "SELECT count(*) FROM appointments WHERE slot_id = ? AND status = 'активна'",
            slot,
        )[0]
        == 1
    )
    assert slot not in free_slots(a, "Лебедева", TODAY, "2026-11-11")
