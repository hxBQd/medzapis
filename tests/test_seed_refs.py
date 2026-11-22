"""1.2: справочники отделений и специальностей в seed.sql и согласованность связей врачей и кабинетов."""

import db as dbmod

# отделение -> допустимые специальности (перечень 1.2)
STRUCTURE = {
    "Неврологическое отделение": [
        "Невролог",
        "Врач физической и реабилитационной медицины",
        "Физиотерапевт",
    ],
    "Терапевтическое отделение": [
        "Терапевт",
        "Кардиолог",
        "Гастроэнтеролог",
        "Пульмонолог",
        "Эндокринолог",
    ],
    "Хирургическое отделение": [
        "Хирург",
        "Травматолог-ортопед",
        "Уролог",
        "Сердечно-сосудистый хирург",
    ],
    "Психиатрическое отделение": ["Психиатр", "Врач-психотерапевт"],
    "Кожно-венерологическое отделение": ["Дерматовенеролог", "Врач-косметолог"],
}


def q(app, sql, *args):
    con = dbmod.connect(app.config["DATABASE"])
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def test_five_departments(app):
    names = [r[0] for r in q(app, "SELECT name FROM departments ORDER BY id")]
    assert sorted(names) == sorted(STRUCTURE) and len(names) == 5
    assert q(app, "SELECT count(*) FROM departments WHERE is_active = 0")[0][0] == 0


def test_sixteen_specialties(app):
    names = [r[0] for r in q(app, "SELECT name FROM specialties ORDER BY id")]
    expected = [s for specs in STRUCTURE.values() for s in specs]
    assert sorted(names) == sorted(expected) and len(names) == 16
    assert len(set(names)) == 16  # без дублей
    assert q(app, "SELECT count(*) FROM specialties WHERE is_active = 0")[0][0] == 0


def test_stable_ids_used_by_existing_data(app):
    ids = dict(q(app, "SELECT name, id FROM specialties"))
    assert (ids["Терапевт"], ids["Хирург"], ids["Кардиолог"], ids["Невролог"]) == (1, 2, 3, 4)
    dep = dict(q(app, "SELECT name, id FROM departments"))
    assert (dep["Терапевтическое отделение"], dep["Хирургическое отделение"], dep["Неврологическое отделение"]) == (1, 2, 3)


def test_doctor_specialty_belongs_to_doctor_department(app):
    rows = q(
        app,
        "SELECT d.last_name, dp.name, sp.name FROM doctors d"
        " JOIN departments dp ON dp.id = d.department_id JOIN specialties sp ON sp.id = d.specialty_id",
    )
    assert rows
    for last_name, dept, spec in rows:
        assert spec in STRUCTURE[dept], (last_name, dept, spec)


def test_doctor_room_belongs_to_doctor_department(app):
    rows = q(
        app,
        "SELECT d.last_name FROM doctors d JOIN rooms r ON r.id = d.room_id WHERE r.department_id <> d.department_id",
    )
    assert rows == []


def test_slot_rooms_follow_room_rule_and_fk_ok(app):
    """Кабинет интервала: до 13:00 - основной кабинет врача, с 13:00 - второй (правило 1.4, см. tests/test_seed_rooms.py)."""
    assert q(
        app,
        "SELECT count(*) FROM schedule_slots s JOIN doctors d ON d.id = s.doctor_id"
        " WHERE substr(s.start_at, 12, 5) < '13:00' AND s.room_id IS NOT d.room_id",
    )[0][0] == 0
    assert q(app, "PRAGMA foreign_key_check") == []
