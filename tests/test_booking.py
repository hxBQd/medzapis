"""Тесты 6б: поиск времени (S02), запись (S03), двойная запись, талон (S05), интервалы 20 минут."""

import re
from datetime import datetime, timedelta

import pytest

import db as dbmod
from blueprints import booking
from messages import text
from tests.conftest import ROOT, page

SLOT = 505  # врач 1 (Иванова), 2026-11-10 09:00, кабинет 101, свободен
SLOT_ID_RE = re.compile(r'href="/booking/new/(\d+)"')


@pytest.fixture
def clock(monkeypatch):
    t = [datetime(2026, 11, 9, 8, 0)]
    monkeypatch.setattr(booking, "now_dt", lambda: t[0])
    return t


@pytest.fixture
def q(app):
    def run(sql, *args):
        con = dbmod.connect(app.config["DATABASE"])
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    return run


def slot_ids(resp):
    return [int(x) for x in SLOT_ID_RE.findall(page(resp))]


def book_slot(client, slot=SLOT, **form):
    return client.post(f"/booking/new/{slot}", data=form)


def test_search_requires_login(client):
    assert client.get("/booking/search").status_code == 302


def test_search_future_free_sorted_and_limited(client, login, q, clock):
    clock[0] = datetime(2026, 11, 10, 10, 0)
    login(client, "registrar")
    ids = slot_ids(
        client.get(
            "/booking/search?doctor_id=1&date_from=2026-11-10&date_to=2026-11-10"
        )
    )
    starts = [
        r[0]
        for r in (
            q("SELECT start_at FROM schedule_slots WHERE id = ?", i)[0] for i in ids
        )
    ]
    assert starts[0] == "2026-11-10 10:20:00" and starts == sorted(
        starts
    )  # 10:00 уже не позже «сейчас»
    assert all(s.startswith("2026-11-10") for s in starts)
    wide = slot_ids(client.get("/booking/search"))
    assert len(wide) == 50 and len(set(wide)) == 50


def test_search_only_free_slots(client, login, q, clock):
    login(client, "registrar")
    ids = slot_ids(
        client.get(
            "/booking/search?doctor_id=5&date_from=2026-11-09&date_to=2026-11-20"
        )
    )
    assert ids and all(
        q("SELECT state FROM schedule_slots WHERE id = ?", i)[0][0] == "свободен"
        for i in ids
    )
    # занятый интервал ищем у «его» врача и в «его» день, чтобы лимит 50 строк не маскировал фильтр
    busy, doc, day = q(
        "SELECT a.slot_id, s.doctor_id, substr(s.start_at, 1, 10) FROM appointments a "
        "JOIN schedule_slots s ON s.id = a.slot_id WHERE a.status = 'активна' AND s.start_at > '2026-11-09 08:00' "
        "ORDER BY s.start_at LIMIT 1"
    )[0]
    free_same_day = q(
        "SELECT id FROM schedule_slots WHERE doctor_id = ? AND substr(start_at, 1, 10) = ? "
        "AND state = 'свободен'",
        doc,
        day,
    )
    found = slot_ids(
        client.get(f"/booking/search?doctor_id={doc}&date_from={day}&date_to={day}")
    )
    assert free_same_day and set(found) == {r[0] for r in free_same_day}
    assert busy not in found


@pytest.mark.parametrize(
    "param,column,expected",
    [
        ("specialty_id", "d.specialty_id", "Хирург"),
        ("doctor_id", "d.id", None),
        ("department_id", "d.department_id", "Консультативное"),
    ],
)
def test_search_filters(client, login, q, clock, param, column, expected):
    login(client, "registrar")
    if param == "specialty_id":
        value = q("SELECT id FROM specialties WHERE name = ?", expected)[0][0]
    elif param == "department_id":
        value = q("SELECT id FROM departments WHERE name LIKE ?", expected + "%")[0][0]
    else:
        value = 6
    ids = slot_ids(
        client.get(
            f"/booking/search?{param}={value}&date_from=2026-11-09&date_to=2026-11-20"
        )
    )
    assert ids
    for i in ids[:20]:
        row = q(
            f"SELECT {column} FROM schedule_slots s JOIN doctors d ON d.id = s.doctor_id WHERE s.id = ?",
            i,
        )
        assert row[0][0] == value


def test_search_period_and_empty(client, login, clock):
    login(client, "patient_sidorov")
    assert text("M06") in page(
        client.get("/booking/search?date_from=2026-11-12&date_to=2026-11-10")
    )
    assert text("M10") in page(
        client.get("/booking/search?date_from=2030-01-01&date_to=2030-01-02")
    )


def test_slots_are_20_minutes(client, login, q, clock):
    assert all(
        datetime.fromisoformat(e) - datetime.fromisoformat(s) == timedelta(minutes=20)
        for s, e in q("SELECT start_at, end_at FROM schedule_slots")
    )
    login(client, "registrar")
    body = page(
        client.get(
            "/booking/search?doctor_id=1&date_from=2026-11-10&date_to=2026-11-10"
        )
    )
    assert body.index("09:00") < body.index("09:20") < body.index("09:40")


def test_registrar_books_by_card_number(client, login, q, clock):
    login(client, "registrar")
    form = page(client.get(f"/booking/new/{SLOT}"))
    assert (
        "Номер карты пациента" in form
        and "Подтвердить запись" in form
        and "10.11.2026" in form
    )
    resp = book_slot(client, card_number="000104")
    appt = q(
        "SELECT id, patient_id, created_by_user_id, status FROM appointments WHERE slot_id = ? AND status = 'активна'",
        SLOT,
    )
    assert len(appt) == 1 and tuple(appt[0])[1:] == (4, 2, "активна")
    assert resp.status_code == 302 and resp.headers["Location"].endswith(
        f"/booking/{appt[0][0]}/ticket"
    )
    assert q("SELECT state FROM schedule_slots WHERE id = ?", SLOT)[0][0] == "занят"
    log = q(
        "SELECT user_id, event_kind, operation_type, object_name FROM operation_logs ORDER BY id DESC LIMIT 1"
    )[0]
    assert tuple(log) == (2, "операция", "запись", "appointments")
    assert SLOT not in slot_ids(
        client.get(
            "/booking/search?doctor_id=1&date_from=2026-11-10&date_to=2026-11-10"
        )
    )


def test_ticket_after_booking(client, login, q, clock):
    login(client, "registrar")
    resp = client.post(
        f"/booking/new/{SLOT}", data={"card_number": "000104"}, follow_redirects=True
    )
    body = page(resp)
    assert (
        text(
            "M14", дата="10.11.2026", время="09:00", врач="Иванова А. С.", кабинет="101"
        )
        in body
    )
    for part in (
        "Попова",
        "000104",
        "Терапевт",
        "09:00",
        "10.11.2026",
        "активна",
        "Печать",
        'class="ticket"',
    ):
        assert part in body, part
    appt_id = q("SELECT id FROM appointments WHERE slot_id = ?", SLOT)[0][0]
    assert text(
        "M14", дата="10.11.2026", время="09:00", врач="Иванова А. С.", кабинет="101"
    ) not in page(
        client.get(f"/booking/{appt_id}/ticket")
    )  # сообщение показывается один раз
    assert "@media print" in (ROOT / "static" / "style.css").read_text(encoding="utf-8")


def test_double_booking_refused(client, login, q, clock):
    login(client, "registrar")
    book_slot(client, card_number="000104")
    resp = book_slot(client, card_number="000105")
    assert (
        resp.status_code == 200
        and text("M12") in page(resp)
        and "Подтвердить запись" not in page(resp)
    )
    assert q("SELECT count(*) FROM appointments WHERE slot_id = ?", SLOT)[0][0] == 1


def test_double_booking_blocked_even_if_slot_state_stale(client, login, q, app, clock):
    login(client, "registrar")
    book_slot(client, card_number="000104")
    con = dbmod.connect(app.config["DATABASE"])
    con.execute(
        "UPDATE schedule_slots SET state = 'свободен' WHERE id = ?", (SLOT,)
    )  # рассогласование состояния
    con.close()
    assert text("M12") in page(book_slot(client, card_number="000105"))
    assert q("SELECT count(*) FROM appointments WHERE slot_id = ?", SLOT)[0][0] == 1


def test_booking_again_after_cancel(client, login, q, app, clock):
    login(client, "registrar")
    book_slot(client, card_number="000104")
    con = dbmod.connect(app.config["DATABASE"])
    con.execute(
        "UPDATE appointments SET status = 'отменена' WHERE slot_id = ?", (SLOT,)
    )
    con.execute("UPDATE schedule_slots SET state = 'свободен' WHERE id = ?", (SLOT,))
    con.close()
    assert book_slot(client, card_number="000105").status_code == 302
    assert sorted(
        r[0] for r in q("SELECT status FROM appointments WHERE slot_id = ?", SLOT)
    ) == ["активна", "отменена"]


def test_booking_input_errors(client, login, q, clock):
    login(client, "registrar")
    assert text("M05", поля="Номер карты пациента") in page(
        book_slot(client, card_number=" ")
    )
    assert text("M13", номер="999999") in page(book_slot(client, card_number="999999"))
    assert client.get("/booking/new/99999").status_code == 404
    clock[0] = datetime(2026, 11, 10, 12, 0)  # время приёма уже прошло
    assert text("M11") in page(client.get(f"/booking/new/{SLOT}"))
    assert text("M11") in page(book_slot(client, card_number="000104"))
    assert q("SELECT count(*) FROM appointments WHERE slot_id = ?", SLOT)[0][0] == 0
    assert q("SELECT state FROM schedule_slots WHERE id = ?", SLOT)[0][0] == "свободен"


def test_unavailable_slot_not_bookable(client, login, q, clock):
    login(client, "registrar")
    off = q(
        "SELECT id FROM schedule_slots WHERE state = 'недоступен' AND start_at > '2026-11-09' LIMIT 1"
    )[0][0]
    assert text("M12") in page(book_slot(client, off, card_number="000104"))
    assert q("SELECT count(*) FROM appointments WHERE slot_id = ?", off)[0][0] == 0


def test_patient_books_only_himself(client, login, q, clock):
    login(client, "patient_sidorov")
    form = page(client.get(f"/booking/new/{SLOT}"))
    assert "Сидоров Алексей Иванович" in form and 'name="card_number"' not in form
    book_slot(client, card_number="000104")  # чужой номер карты игнорируется
    row = q(
        "SELECT patient_id, created_by_user_id FROM appointments WHERE slot_id = ?",
        SLOT,
    )[0]
    assert tuple(row) == (1, 9)


def test_roles_and_ticket_access(client, login, q, clock):
    login(client, "dr_ivanova")
    assert client.get("/booking/search").status_code == 200
    assert "/booking/new/" not in page(
        client.get("/booking/search")
    )  # у врача кнопки «Записаться» нет
    assert client.get(f"/booking/new/{SLOT}").status_code == 403
    assert client.get("/booking/1/ticket").status_code == 403
    client.get("/logout")
    login(client, "patient_sidorov")
    assert (
        client.get("/booking/1/ticket").status_code == 200
    )  # своя запись (карта 000101)
    client.get("/logout")
    login(client, "patient_kuznetsova")
    assert client.get("/booking/1/ticket").status_code == 404  # чужая запись
    client.get("/logout")
    login(client, "registrar")
    assert client.get("/booking/1/ticket").status_code == 200
    assert client.get("/booking/99999/ticket").status_code == 404
    assert 'href="/booking/search"' in page(client.get("/"))  # пункт меню включился
