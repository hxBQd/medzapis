"""1.5: горизонт записи - сегодня плюс один календарный месяц; границы совпадают в приложении и seed.sql."""

import re
import sqlite3
from datetime import date, datetime, timedelta

import pytest

import db as dbmod
from blueprints import booking
from messages import text
from tests.conftest import page

LAST = "2026-12-09"  # последний разрешённый день при «сегодня» = 2026-11-09
ID_RE = re.compile(r'href="/booking/new/(\d+)"')


@pytest.fixture
def clock(monkeypatch):
    t = [datetime(2026, 11, 9, 8, 0)]
    monkeypatch.setattr(booking, "now_dt", lambda: t[0])
    return t


def ids(resp):
    return [int(x) for x in ID_RE.findall(page(resp))]


def search(client, d1, d2):
    return client.get(f"/booking/search?doctor_id=1&date_from={d1}&date_to={d2}")


def test_horizon_last_dates():
    cases = {
        "2026-11-09": "2026-12-09",
        "2026-11-30": "2026-12-30",
        "2026-12-31": "2027-01-31",
        "2026-01-31": "2026-02-28",
        "2028-01-31": "2028-02-29",
    }
    for today, last in cases.items():
        assert booking.horizon_last(date.fromisoformat(today)).isoformat() == last


def test_search_first_today_last_and_next_day(client, login, clock):
    login(client, "registrar")
    assert ids(search(client, "2026-11-09", "2026-11-09"))  # сегодня входит в горизонт
    body = page(search(client, LAST, LAST))
    assert (
        ID_RE.findall(body) and text("M51", дата="09.12.2026") not in body
    )  # последний день доступен
    body = page(search(client, "2026-12-10", "2026-12-10"))  # следующий день недоступен
    assert not ID_RE.findall(body) and text("M51", дата="09.12.2026") in body


def test_search_period_is_cut_by_horizon(client, login, clock, row):
    login(client, "registrar")
    resp = search(client, LAST, "2026-12-11")
    found = ids(resp)
    assert found and text("M51", дата="09.12.2026") in page(resp)
    for sid in found:
        assert row("SELECT start_at FROM schedule_slots WHERE id = ?", sid)[
            0
        ].startswith(LAST)


def test_booking_after_horizon_is_refused(app, client, login, clock, row):
    login(client, "registrar")
    # seed кончается на границе горизонта, поэтому интервал за границей (10.12) создаём вручную
    con = dbmod.connect(app.config["DATABASE"])
    con.execute(
        "INSERT INTO schedule_slots (doctor_id, room_id, start_at, end_at, state)"
        " SELECT doctor_id, room_id, '2026-12-10 09:00:00', '2026-12-10 09:20:00', 'свободен'"
        f" FROM schedule_slots WHERE doctor_id = 1 AND start_at = '{LAST} 09:00:00'"
    )
    con.commit()
    con.close()
    late = row(
        "SELECT id FROM schedule_slots WHERE doctor_id = 1 AND start_at = '2026-12-10 09:00:00'"
    )[0]

    ok = row(
        "SELECT id FROM schedule_slots WHERE doctor_id = 1 AND state = 'свободен'"
        f" AND start_at LIKE '{LAST}%' ORDER BY start_at LIMIT 1"
    )[0]

    resp = client.post(
        f"/booking/new/{late}", data={"card_number": "000104"}, follow_redirects=True
    )
    assert text("M51", дата="09.12.2026") in page(resp)
    assert row("SELECT count(*) FROM appointments WHERE slot_id = ?", late)[0] == 0
    assert (
        client.post(f"/booking/new/{ok}", data={"card_number": "000104"}).status_code
        == 302
    )
    assert row("SELECT count(*) FROM appointments WHERE slot_id = ?", ok)[0] == 1


@pytest.mark.parametrize(
    "today", ["2026-11-09", "2026-11-21", "2026-01-31", "2027-01-31", "2028-01-31"]
)
def test_seed_horizon_matches_app(tmp_path, today):
    """Последний день интервалов в seed - последний рабочий день не позже границы приложения; следующего дня нет."""
    path = tmp_path / "h.db"
    dbmod.init_db(path, today=today)
    con = sqlite3.connect(path)
    try:
        last = max(
            r[0][:10] for r in con.execute("SELECT start_at FROM schedule_slots")
        )
    finally:
        con.close()
    border = booking.horizon_last(date.fromisoformat(today))
    expected = border
    while expected.weekday() >= 5:
        expected -= timedelta(days=1)
    assert last == expected.isoformat()
