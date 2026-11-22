"""1.1: единая динамическая опорная дата seed.sql. Все даты событий считаются от одного «сегодня»; дата рождения не сдвигается."""

import re
import sqlite3
from datetime import date, datetime, timedelta

import db as dbmod
from tests.conftest import SEED_TODAY

DATE_COLUMNS = {
    "schedule_slots": ("start_at", "end_at"),
    "appointments": ("created_at", "attendance_marked_at"),
    "medical_records": ("created_at",),
    "prescriptions": ("prescribed_at",),
    "examination_results": ("result_date",),
    "notifications": ("scheduled_at", "status_at"),
    "operation_logs": ("logged_at",),
    "patients": ("registered_at",),
}


def build(tmp_path, today=None, name="seed.db"):
    path = tmp_path / name
    dbmod.init_db(path, today=today)
    return path


def q(path, sql, *args):
    con = sqlite3.connect(path)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def parse(value):
    return (
        date.fromisoformat(value)
        if len(value) == 10
        else datetime.fromisoformat(value)
    )


def test_notification_text_matches_appointment_date(tmp_path):
    for today in (SEED_TODAY, "2026-11-22"):
        path = build(tmp_path, today, f"{today}.db")
        rows = q(
            path,
            "SELECT n.message_text, s.start_at FROM notifications n JOIN appointments a ON a.id = n.appointment_id JOIN schedule_slots s ON s.id = a.slot_id",
        )
        assert rows
        for text, start in rows:
            m = re.search(r"приём (\d\d)\.(\d\d)\.(\d{4}) в (\d\d:\d\d)", text)
            assert m, text
            assert f"{m[3]}-{m[2]}-{m[1]} {m[4]}:00" == start, (text, start)


def test_birth_dates_do_not_shift(tmp_path):
    a = q(build(tmp_path, SEED_TODAY, "a.db"), "SELECT id, birth_date FROM patients ORDER BY id")
    b = q(build(tmp_path, "2027-06-15", "b.db"), "SELECT id, birth_date FROM patients ORDER BY id")
    assert a == b and a


def test_invalid_reference_date_is_rejected(tmp_path):
    import pytest

    with pytest.raises(ValueError):
        dbmod.init_db(tmp_path / "bad.db", today="09.11.2026")


def test_slots_on_workdays_and_appointments_tied_to_slots(tmp_path):
    """1.5: интервалы только в будни (на выходную опорную дату первый рабочий день - понедельник); записи, карты и уведомления
    привязаны к дате интервала."""
    for today in ("2026-11-09", "2026-11-21", "2026-11-22"):
        path = build(tmp_path, today, f"wd{today}.db")
        days = [r[0] for r in q(path, "SELECT DISTINCT substr(start_at, 1, 10) FROM schedule_slots")]
        assert days and all(date.fromisoformat(d).weekday() < 5 for d in days)
        first = min(d for d in days if d >= today)
        assert first >= today and date.fromisoformat(first).weekday() < 5
        assert q(path, "SELECT start_at FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id WHERE a.id = 10")[0][0] == f"{first} 09:00:00"
        # запись не раньше интервала создана, карта приёма - после начала интервала
        assert not q(path, "SELECT 1 FROM medical_records m JOIN appointments a ON a.id = m.appointment_id JOIN schedule_slots s ON s.id = a.slot_id WHERE m.created_at < s.start_at")

