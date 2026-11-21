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


def test_default_today_is_dbms_current_day(tmp_path):
    path = build(tmp_path)
    today = q(path, "SELECT date('now', 'localtime')")[0][0]
    start = q(
        path,
        "SELECT s.start_at FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id WHERE a.id = 10",
    )[0][0]
    assert start == f"{today} 09:00:00"
    assert date.today().isoformat() == today  # тот же локальный день, что и в приложении
    assert q(path, "SELECT name FROM sqlite_temp_master") == []  # seed_ctx убрана


def test_fixed_today_is_not_tied_to_old_literal(tmp_path):
    for today, nxt in (("2026-11-21", "2026-11-22"), ("2026-11-22", "2026-11-23")):
        path = build(tmp_path, today, f"{today}.db")
        rows = dict(
            q(
                path,
                "SELECT a.id, s.start_at FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id WHERE a.id IN (10, 12)",
            )
        )
        assert rows[10] == f"{today} 09:00:00"  # назначена на текущий день в 09:00
        assert rows[12] == f"{nxt} 09:00:00"  # была на следующий день - сдвинулась на день


def test_all_event_dates_shift_with_reference_date(tmp_path):
    base = build(tmp_path, SEED_TODAY, "base.db")
    for today in ("2026-11-21", "2027-02-28"):
        shift = (date.fromisoformat(today) - date.fromisoformat(SEED_TODAY)).days
        path = build(tmp_path, today, f"{today}.db")
        for table, columns in DATE_COLUMNS.items():
            for column in columns:
                old = q(base, f"SELECT id, {column} FROM {table} ORDER BY id")
                new = q(path, f"SELECT id, {column} FROM {table} ORDER BY id")
                assert len(old) == len(new)
                for (i, a), (j, b) in zip(old, new):
                    assert i == j
                    if a is None:
                        assert b is None
                    else:
                        assert parse(b) == parse(a) + timedelta(days=shift), (table, column, i)


def test_related_records_keep_relative_intervals(tmp_path):
    """Интервалы между связанными событиями (запись - слот - назначение - результат - уведомление) не зависят от опорной даты."""

    def intervals(path):
        con = sqlite3.connect(path)
        try:
            return {
                "slot_vs_created": con.execute(
                    "SELECT a.id, julianday(s.start_at) - julianday(a.created_at) FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id ORDER BY a.id"
                ).fetchall(),
                "rx_vs_slot": con.execute(
                    "SELECT p.id, julianday(p.prescribed_at) - julianday(s.start_at) FROM prescriptions p JOIN appointments a ON a.id = p.appointment_id JOIN schedule_slots s ON s.id = a.slot_id ORDER BY p.id"
                ).fetchall(),
                "result_vs_rx": con.execute(
                    "SELECT r.id, julianday(r.result_date) - julianday(date(p.prescribed_at)) FROM examination_results r JOIN prescriptions p ON p.id = r.prescription_id ORDER BY r.id"
                ).fetchall(),
                "notify_vs_slot": con.execute(
                    "SELECT n.id, julianday(s.start_at) - julianday(n.scheduled_at) FROM notifications n JOIN appointments a ON a.id = n.appointment_id JOIN schedule_slots s ON s.id = a.slot_id ORDER BY n.id"
                ).fetchall(),
                "mark_vs_slot": con.execute(
                    "SELECT a.id, julianday(a.attendance_marked_at) - julianday(s.start_at) FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id WHERE a.attendance_marked_at IS NOT NULL ORDER BY a.id"
                ).fetchall(),
            }
        finally:
            con.close()

    base = intervals(build(tmp_path, SEED_TODAY, "a.db"))
    other = intervals(build(tmp_path, "2026-12-31", "b.db"))
    for key, rows in base.items():
        assert rows, key
        assert [(i, round(v, 6)) for i, v in rows] == [(i, round(v, 6)) for i, v in other[key]], key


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


def test_statuses_and_volumes_do_not_depend_on_today(tmp_path):
    a = build(tmp_path, SEED_TODAY, "a.db")
    b = build(tmp_path, "2026-11-22", "b.db")
    for sql in (
        "SELECT status, count(*) FROM appointments GROUP BY status ORDER BY status",
        "SELECT state, count(*) FROM schedule_slots GROUP BY state ORDER BY state",
        "SELECT status, count(*) FROM notifications GROUP BY status ORDER BY status",
        "SELECT count(*) FROM schedule_slots",
    ):
        assert q(a, sql) == q(b, sql)
    assert q(b, "PRAGMA foreign_key_check") == []


def test_invalid_reference_date_is_rejected(tmp_path):
    import pytest

    with pytest.raises(ValueError):
        dbmod.init_db(tmp_path / "bad.db", today="09.11.2026")
