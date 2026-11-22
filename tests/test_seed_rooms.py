"""1.4: кабинеты и закрепление врачей в seed.sql.

Модель: `doctors.room_id` - основной кабинет врача, `schedule_slots.room_id` - кабинет интервала (приём в записи проходит в кабинете её
интервала). Правило второго кабинета: интервалы с началом до 13:00 - в основном кабинете, с 13:00 - в следующем по номеру кабинете
того же отделения (по кругу). Расписание по правилу строится в 1.5; здесь проверяются справочник, закрепления, правило и защита от
пересечений кабинетов (проверки пересечений пригодны и для расписания/записей 1.5-1.9).
"""

from tests.test_seed_refs import q

BUSY = "('активна', 'явился', 'неявка', 'состоялась')"  # статусы записей, занимающих интервал (индекс C1)


def room_plan(app):
    """doctor_id -> (кабинет до обеда, кабинет после обеда) по правилу из seed.sql, номера кабинетов."""
    rooms = q(app, "SELECT id, room_number, department_id FROM rooms ORDER BY department_id, room_number")
    by_dept = {}
    for rid, number, dept in rooms:
        by_dept.setdefault(dept, []).append((rid, number))
    nxt = {}
    for items in by_dept.values():
        for i, (rid, _) in enumerate(items):
            nxt[rid] = items[(i + 1) % len(items)][0]
    return {did: (room, nxt[room]) for did, room in q(app, "SELECT id, room_id FROM doctors")}


def test_twenty_active_rooms_unique_numbers(app):
    rows = q(app, "SELECT id, room_number, is_active FROM rooms")
    assert len(rows) == 20 and len({r[1] for r in rows}) == 20
    assert all(r[2] == 1 for r in rows)
    assert "401" not in {r[1] for r in rows}  # номер использует тест справочников (создание нового кабинета)


def test_original_rooms_unchanged(app):
    got = [tuple(r) for r in q(app, "SELECT id, room_number, department_id FROM rooms WHERE id <= 8 ORDER BY id")]
    assert got == [(1, "101", 1), (2, "102", 1), (3, "103", 1), (4, "201", 2), (5, "202", 2), (6, "203", 2), (7, "301", 1), (8, "302", 3)]


def test_every_doctor_has_own_main_room_in_own_department(app):
    rows = q(app, "SELECT d.id, d.room_id, d.department_id, r.department_id FROM doctors d LEFT JOIN rooms r ON r.id = d.room_id")
    assert len(rows) == 20
    assert all(room is not None and dept == rdept for _, room, dept, rdept in rows)
    assert len({r[1] for r in rows}) == 20  # два врача не делят основной кабинет


def test_rooms_per_department_equal_doctors(app):
    """Кабинетов столько же, сколько врачей, и у каждого кабинета есть врач: нет простаивающих кабинетов."""
    rows = q(
        app,
        "SELECT dep.id, (SELECT count(*) FROM rooms r WHERE r.department_id = dep.id),"
        " (SELECT count(*) FROM doctors d WHERE d.department_id = dep.id) FROM departments dep",
    )
    assert len(rows) == 5 and all(rooms == doctors and rooms > 0 for _, rooms, doctors in rows)
    assert q(app, "SELECT count(*) FROM rooms r WHERE NOT EXISTS (SELECT 1 FROM doctors d WHERE d.room_id = r.id)")[0][0] == 0


def test_original_doctors_keep_main_rooms(app):
    got = [tuple(r) for r in q(app, "SELECT id, room_id FROM doctors WHERE id <= 6 ORDER BY id")]
    assert got == [(1, 1), (2, 2), (3, 4), (4, 7), (5, 8), (6, 5)]


def test_two_rooms_per_doctor_in_own_department(app):
    dept = dict(q(app, "SELECT id, department_id FROM rooms"))
    docs = dict(q(app, "SELECT id, department_id FROM doctors"))
    plan = room_plan(app)
    assert len(plan) == 20
    for did, (morning, afternoon) in plan.items():
        assert morning != afternoon  # 2 кабинета на врача, не больше
        assert dept[morning] == dept[afternoon] == docs[did]


def test_room_plan_has_no_overlaps_and_no_idle_half_days(app):
    """По правилу каждый кабинет утром занят ровно одним врачом, после обеда - ровно одним (другим), без пересечений."""
    plan = room_plan(app)
    rooms = {r[0] for r in q(app, "SELECT id FROM rooms")}
    for half in (0, 1):
        used = [pair[half] for pair in plan.values()]
        assert len(used) == len(set(used)) == 20 and set(used) == rooms
    for did, (morning, afternoon) in plan.items():
        users_pm = [d for d, pair in plan.items() if pair[1] == morning]
        assert users_pm != [did]  # после обеда в кабинете врач, принимавший утром, - другой


def test_current_slots_have_no_room_overlap(app):
    """Два интервала разных врачей в одном кабинете не пересекаются (годится и для расписания 1.5)."""
    bad = q(
        app,
        "SELECT a.id, b.id FROM schedule_slots a JOIN schedule_slots b ON a.room_id = b.room_id AND a.id < b.id"
        " AND a.start_at < b.end_at AND b.start_at < a.end_at",
    )
    assert bad == []


def test_current_appointments_have_no_room_overlap(app):
    bad = q(
        app,
        "SELECT a.id, b.id FROM appointments pa JOIN schedule_slots a ON a.id = pa.slot_id"
        " JOIN appointments pb ON pb.id <> pa.id JOIN schedule_slots b ON b.id = pb.slot_id"
        " WHERE a.room_id = b.room_id AND a.id < b.id AND a.start_at < b.end_at AND b.start_at < a.end_at"
        f" AND pa.status IN {BUSY} AND pb.status IN {BUSY}",
    )
    assert bad == []


def test_slots_follow_room_rule(app):
    """Кабинет каждого интервала: начало до 13:00 - основной кабинет врача, с 13:00 - второй по правилу."""
    plan = room_plan(app)
    afternoon = 0
    for did, room, start in q(app, "SELECT doctor_id, room_id, start_at FROM schedule_slots"):
        is_afternoon = start[11:16] >= "13:00"
        afternoon += is_afternoon
        assert room == plan[did][1 if is_afternoon else 0], (did, room, start)
    assert afternoon > 0  # интервалы после обеда есть, и правило на них проверено


def test_slots_do_not_cross_lunch_boundary(app):
    """Интервал не пересекает границу 13:00 (иначе правило «до/после обеда» неоднозначно)."""
    assert q(
        app,
        "SELECT count(*) FROM schedule_slots WHERE substr(start_at, 12, 5) < '13:00' AND substr(end_at, 12, 5) > '13:00'",
    )[0][0] == 0


def test_original_doctors_use_both_rooms_in_slots(app):
    """У врачей 1-6 в интервалах реально используются оба кабинета (основной и второй)."""
    rooms_per_doctor = dict(
        (r[0], r[1])
        for r in q(app, "SELECT doctor_id, count(DISTINCT room_id) FROM schedule_slots GROUP BY doctor_id")
    )
    assert rooms_per_doctor == {1: 2, 2: 2, 3: 2, 4: 2, 5: 2, 6: 2}
