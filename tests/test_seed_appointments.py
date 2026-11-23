"""1.8: записи пациентов, которые создаёт seed_appointments.py сразу после seed.sql.

Проверяется готовая база, собранная `db.init_db` при разных опорных датах (`today`) и моментах сборки (`now`):
нормы по четырём группам пациентов, равноудалённость дат «регулярных», отсутствие конфликтов (пациент, врач, кабинет),
статусы прошлого и будущего, отсутствие дублей, согласованность состояния интервала «занят» и записей.
Нормы групп заданы здесь же (а не импортируются из генератора), чтобы тест был независимой проверкой.
"""

import sqlite3
from datetime import date, datetime, time

import pytest

import db as dbmod
from blueprints.booking import horizon_last

FMT = "%Y-%m-%d %H:%M:%S"
BUSY = "('активна', 'явился', 'неявка', 'состоялась')"  # статусы записей, занимающих интервал (индекс C1)
FIRST_GENERATED_ID = 20  # id 1-19 - прежние записи seed.sql, с 20 - созданные генератором

# (группа, остатки id % 20, записей за горизонт от, до) - правило 1.7
GROUPS = (
    ("редко", range(0, 5), 0, 3),
    ("регулярно", range(5, 14), 4, 10),
    ("часто", range(14, 18), 15, 25),
    ("очень часто", range(18, 20), 30, 45),
)

# (опорная дата, момент сборки или None = 08:00 опорной даты)
SCENARIOS = [
    ("2026-11-09", None),  # понедельник, начало дня: всё в будущем
    ("2026-11-21", None),  # суббота: первый рабочий день горизонта - понедельник 23.11
    ("2027-01-31", None),  # воскресенье, конец января: короткий горизонт (до 28.02)
    ("2026-11-09", "2026-11-12 12:10:00"),  # сборка «через три дня»: много прошедших интервалов и идущие приёмы
]
SCENARIO_IDS = ["09.11 08:00", "21.11 (сб)", "31.01.2027 (вс)", "09.11 + сборка 12.11 12:10"]

# Моменты сборки для проверки статусов прошлого и будущего (опорная дата везде 2026-11-09, кроме последнего).
NOW_SCENARIOS = [
    ("2026-11-09", None),
    ("2026-11-09", "2026-11-09 12:10:00"),  # середина дня
    ("2026-11-09", "2026-11-09 17:30:00"),  # конец дня: все интервалы опорного дня прошли
    ("2026-11-09", "2026-11-12 09:10:00"),  # идёт приём 09:00-09:20 на 12.11
    ("2026-11-09", "2026-11-12 12:10:00"),
    ("2026-11-21", None),
]
NOW_IDS = ["09.11 08:00", "09.11 12:10", "09.11 17:30", "12.11 09:10", "12.11 12:10", "21.11 (сб)"]


@pytest.fixture(scope="module")
def build(tmp_path_factory):
    """Собрать базу при (today, now) один раз на модуль: сборка ~1 с, а сценариев несколько."""
    cache = {}

    def do(today, now=None):
        key = (today, now)
        if key not in cache:
            path = tmp_path_factory.mktemp("appt") / "test.db"
            dbmod.init_db(path, today=today, now=now)
            cache[key] = path
        return cache[key]

    return do


def q(path, sql, *args):
    con = sqlite3.connect(str(path))
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def effective_now(today, now):
    """Момент сборки: явный now либо 08:00 опорной даты (правило db.init_db)."""
    if now is not None:
        return datetime.strptime(now, FMT)
    return datetime.combine(date.fromisoformat(today), time(8, 0))


def busy_rows(path):
    """Занимающие интервал записи: (id, пациент, врач, кабинет, интервал, начало, конец)."""
    return q(
        path,
        "SELECT a.id, a.patient_id, s.doctor_id, s.room_id, s.id, s.start_at, s.end_at FROM appointments a"
        f" JOIN schedule_slots s ON s.id = a.slot_id WHERE a.status IN {BUSY} ORDER BY s.start_at, a.id",
    )


def horizon_days(path, today):
    """Рабочие дни горизонта (дни с интервалами от опорной даты) по порядку."""
    return [r[0] for r in q(path, "SELECT DISTINCT substr(start_at, 1, 10) d FROM schedule_slots WHERE d >= ? ORDER BY d", today)]


def visits_per_patient(path, today):
    """patient_id -> число записей за горизонт (занимающие интервал, начало не раньше начала опорного дня)."""
    counts = {pid: 0 for (pid,) in q(path, "SELECT id FROM patients")}
    for pid, n in q(
        path,
        "SELECT a.patient_id, count(*) FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id"
        f" WHERE a.status IN {BUSY} AND s.start_at >= ? GROUP BY a.patient_id",
        today,
    ):
        counts[pid] = n
    return counts


def group_members(name):
    rem = next(r for g, r, _, _ in GROUPS if g == name)
    return [pid for pid in range(1, 601) if pid % 20 in rem]


# ---------------------------------------------------------------------------------------------------------------------
# Нормы по группам
# ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("today,now", SCENARIOS, ids=SCENARIO_IDS)
def test_norms_by_group(build, today, now):
    """У каждого из 600 пациентов число записей за горизонт укладывается в диапазон его группы."""
    counts = visits_per_patient(build(today, now), today)
    assert len(counts) == 600
    for name, rem, lo, hi in GROUPS:
        bad = {pid: n for pid, n in counts.items() if pid % 20 in rem and not lo <= n <= hi}
        assert not bad, f"{name}: вне диапазона {lo}-{hi}: {dict(list(bad.items())[:5])}"


def test_norms_use_whole_range_of_each_group(build):
    """Значения не слиплись у границ: в каждой группе есть и минимум, и максимум диапазона, а среднее - близко к середине."""
    counts = visits_per_patient(build("2026-11-09"), "2026-11-09")
    for name, _, lo, hi in GROUPS:
        values = [counts[pid] for pid in group_members(name)]
        assert min(values) == lo and max(values) == hi
        assert abs(sum(values) / len(values) - (lo + hi) / 2) <= 1.0, name


def test_appointments_stay_inside_horizon(build):
    """Ни одной записи за последним днём месячного горизонта и ни одной раньше начала опорного дня (кроме прежней истории 1-19)."""
    path = build("2026-11-09")
    last = horizon_last(date(2026, 11, 9)).isoformat()
    rows = q(
        path,
        "SELECT a.id, s.start_at FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id WHERE a.id >= ?",
        FIRST_GENERATED_ID,
    )
    assert rows
    assert all("2026-11-09" <= start[:10] <= last for _, start in rows)


# ---------------------------------------------------------------------------------------------------------------------
# Равномерность по месяцу
# ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("today,now", SCENARIOS, ids=SCENARIO_IDS)
def test_regular_patients_visits_are_evenly_spaced(build, today, now):
    """«Регулярные» (4-10 записей): даты примерно равноудалены по рабочим дням горизонта.

    Идеальный шаг = число рабочих дней / число записей. Допуск: ни один промежуток между соседними записями и ни один
    край (от начала горизонта до первой, от последней до конца) не больше двух идеальных шагов; в любых трёх
    подряд рабочих днях не больше чем на одну запись выше равномерной доли (нет «скопления в соседних днях»).
    """
    path = build(today, now)
    days = horizon_days(path, today)
    index = {d: i for i, d in enumerate(days)}
    workdays = len(days)
    by_patient = {}
    for _, pid, _, _, _, start, _ in busy_rows(path):
        if start[:10] in index:
            by_patient.setdefault(pid, []).append(index[start[:10]])
    for pid in group_members("регулярно"):
        positions = sorted(by_patient[pid])
        n = len(positions)
        ideal = workdays / n
        inner = max(b - a for a, b in zip(positions, positions[1:]))
        edge = max(positions[0] + 1, workdays - positions[-1])
        assert inner <= 2 * ideal, f"пациент {pid}: промежуток {inner} дн. при идеальном {ideal:.1f}"
        assert edge <= 2 * ideal, f"пациент {pid}: край {edge} дн. при идеальном {ideal:.1f}"
        densest = max(sum(1 for x in positions if s <= x <= s + 2) for s in range(workdays - 2))
        assert densest <= -(-3 * n // workdays) + 1, f"пациент {pid}: скопление {densest} записей в 3 днях"


@pytest.mark.parametrize("today,now", SCENARIOS, ids=SCENARIO_IDS)
def test_frequent_patients_visits_cover_the_whole_month(build, today, now):
    """«Частые» и «очень частые» распределены по всему месяцу, а не сосредоточены в начале или конце горизонта:
    в каждой четверти рабочих дней у каждого есть запись."""
    path = build(today, now)
    days = horizon_days(path, today)
    index = {d: i for i, d in enumerate(days)}
    workdays = len(days)
    by_patient = {}
    for _, pid, _, _, _, start, _ in busy_rows(path):
        if start[:10] in index:
            by_patient.setdefault(pid, set()).add(index[start[:10]] * 4 // workdays)
    for name in ("часто", "очень часто"):
        for pid in group_members(name):
            assert by_patient[pid] == {0, 1, 2, 3}, f"{name}: пациент {pid} не покрыл четверти месяца: {sorted(by_patient[pid])}"


# ---------------------------------------------------------------------------------------------------------------------
# Конфликты
# ---------------------------------------------------------------------------------------------------------------------


def overlaps(rows, key):
    """Пары записей с одинаковым key, интервалы которых пересекаются (rows отсортированы по началу)."""
    last = {}
    found = []
    for row in rows:
        k = key(row)
        prev = last.get(k)
        if prev is not None and row[5] < prev[6]:  # начало следующего раньше конца предыдущего
            found.append((prev[0], row[0]))
        if prev is None or row[6] > prev[6]:
            last[k] = row
    return found


@pytest.mark.parametrize("today,now", SCENARIOS, ids=SCENARIO_IDS)
def test_no_conflicts_for_patient_doctor_room(build, today, now):
    """Нет пересечений по времени у одного пациента (даже у разных врачей), у одного врача и в одном кабинете."""
    rows = busy_rows(build(today, now))
    assert len(rows) > 6000
    assert overlaps(rows, key=lambda r: r[1]) == [], "пересечение записей одного пациента"
    assert overlaps(rows, key=lambda r: r[2]) == [], "пересечение записей одного врача"
    assert overlaps(rows, key=lambda r: r[3]) == [], "пересечение записей в одном кабинете"


def test_generated_appointment_room_and_doctor_come_from_slot(build):
    """Врач и кабинет записи - врач и кабинет её интервала; кабинет интервала - основной кабинет врача или второй по правилу 1.4
    (до 13:00 основной, с 13:00 следующий по номеру кабинет отделения): запись не может стоять в чужом кабинете."""
    path = build("2026-11-09")
    by_dept = {}
    for rid, dept in q(path, "SELECT id, department_id FROM rooms ORDER BY department_id, room_number"):
        by_dept.setdefault(dept, []).append(rid)
    following = {}
    for items in by_dept.values():
        for i, rid in enumerate(items):
            following[rid] = items[(i + 1) % len(items)]
    plan = {did: (room, following[room]) for did, room in q(path, "SELECT id, room_id FROM doctors")}
    rows = q(
        path,
        "SELECT s.doctor_id, s.room_id, substr(s.start_at, 12, 5) FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id"
        " WHERE a.id >= ?",
        FIRST_GENERATED_ID,
    )
    assert rows
    for doctor, room, hhmm in rows:
        assert room == plan[doctor][0 if hhmm < "13:00" else 1], (doctor, room, hhmm)


# ---------------------------------------------------------------------------------------------------------------------
# Статусы прошлого и будущего
# ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("today,now", NOW_SCENARIOS, ids=NOW_IDS)
def test_statuses_follow_slot_time(build, today, now):
    """По времени сборки: интервал в будущем - «активна»; приём идёт сейчас - «явился»; уже закончился - «состоялась» или «неявка».
    «Активной» в прошлом и «явился» после конца приёма не остаётся (в т. ч. у прежних записей 1-19)."""
    path = build(today, now)
    moment = effective_now(today, now)
    rows = q(
        path,
        "SELECT a.id, a.status, s.start_at, s.end_at, a.attendance_marked_at FROM appointments a"
        f" JOIN schedule_slots s ON s.id = a.slot_id WHERE a.status IN {BUSY}",
    )
    for aid, status, start_at, end_at, marked in rows:
        start, end = datetime.strptime(start_at, FMT), datetime.strptime(end_at, FMT)
        if start > moment:
            assert status == "активна", (aid, status, start_at)
            if aid >= FIRST_GENERATED_ID:
                assert marked is None, (aid, "у будущей записи нет отметки явки")
        elif end > moment:
            assert status == "явился", (aid, status, start_at)
            assert marked is not None
        else:
            assert status in ("состоялась", "неявка"), (aid, status, start_at)
            assert marked is not None


@pytest.mark.parametrize("today,now", NOW_SCENARIOS, ids=NOW_IDS)
def test_generator_creates_only_slot_holding_statuses(build, today, now):
    """Генератор не создаёт отменённых и перенесённых записей; три прежние отменённая/перенесённая остаются как были."""
    path = build(today, now)
    assert q(path, f"SELECT count(*) FROM appointments WHERE id >= ? AND status NOT IN {BUSY}", FIRST_GENERATED_ID)[0][0] == 0
    assert dict(q(path, "SELECT status, count(*) FROM appointments WHERE id < ? AND status IN ('отменена', 'перенесена') GROUP BY status", FIRST_GENERATED_ID)) == {"отменена": 2, "перенесена": 1}


def test_in_progress_visit_and_past_mix_when_built_midweek(build):
    """При сборке 12.11 12:10 есть приёмы «идёт сейчас» (явился), закрытые (состоялась) и неявки около 10% закрытых."""
    path = build("2026-11-09", "2026-11-12 12:10:00")
    by_status = dict(q(path, "SELECT status, count(*) FROM appointments WHERE id >= ? GROUP BY status", FIRST_GENERATED_ID))
    assert by_status.get("явился", 0) > 0 and by_status.get("состоялась", 0) > 0 and by_status.get("активна", 0) > 0
    closed = by_status["состоялась"] + by_status.get("неявка", 0)
    assert 0.05 <= by_status.get("неявка", 0) / closed <= 0.15


def test_nothing_is_closed_when_built_at_start_of_day(build):
    """Сборка в 08:00 опорного дня: у созданных записей нет прошедших - все «активна» (приём ещё не начался)."""
    path = build("2026-11-09")
    assert q(path, "SELECT DISTINCT status FROM appointments WHERE id >= ?", FIRST_GENERATED_ID) == [("активна",)]


# ---------------------------------------------------------------------------------------------------------------------
# Дубли
# ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("today,now", SCENARIOS, ids=SCENARIO_IDS)
def test_no_duplicates(build, today, now):
    path = build(today, now)
    ids = [r[0] for r in q(path, "SELECT id FROM appointments ORDER BY id")]
    assert len(ids) == len(set(ids))
    generated = [i for i in ids if i >= FIRST_GENERATED_ID]
    assert generated == list(range(FIRST_GENERATED_ID, FIRST_GENERATED_ID + len(generated)))  # без пропусков и повторов
    assert ids[: len(ids) - len(generated)] == list(range(1, FIRST_GENERATED_ID))  # прежние 1-19 на месте
    # одна и та же пара «пациент - интервал» и один и тот же «пациент - момент» не повторяются
    assert q(path, "SELECT patient_id, slot_id FROM appointments GROUP BY 1, 2 HAVING count(*) > 1") == []
    assert q(
        path,
        "SELECT a.patient_id, s.start_at FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id"
        f" WHERE a.status IN {BUSY} GROUP BY 1, 2 HAVING count(*) > 1",
    ) == []
    # на интервале не больше одной занимающей записи (то же, что индекс C1, но проверено по данным)
    assert q(path, f"SELECT slot_id FROM appointments WHERE status IN {BUSY} GROUP BY slot_id HAVING count(*) > 1") == []
    # связанные записи прежних приёмов не размножены генератором
    assert q(path, "SELECT appointment_id, scheduled_at, message_text FROM notifications GROUP BY 1, 2, 3 HAVING count(*) > 1") == []
    assert q(path, "SELECT appointment_id, service_type_id, prescribed_at FROM prescriptions GROUP BY 1, 2, 3 HAVING count(*) > 1") == []
    assert q(path, "SELECT appointment_id, version_no FROM medical_records GROUP BY 1, 2 HAVING count(*) > 1") == []


# ---------------------------------------------------------------------------------------------------------------------
# Согласованность «занят» и записей
# ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("today,now", SCENARIOS, ids=SCENARIO_IDS)
def test_slot_state_busy_matches_appointments(build, today, now):
    """Интервал «занят» тогда и только тогда, когда на нём есть занимающая запись; на «свободен» и «недоступен» записей нет."""
    path = build(today, now)
    assert q(
        path,
        "SELECT id FROM schedule_slots s WHERE s.state = 'занят'"
        f" AND NOT EXISTS (SELECT 1 FROM appointments a WHERE a.slot_id = s.id AND a.status IN {BUSY})",
    ) == [], "«занят» без записи"
    assert q(
        path,
        "SELECT s.id FROM schedule_slots s JOIN appointments a ON a.slot_id = s.id"
        f" WHERE a.status IN {BUSY} AND s.state <> 'занят'",
    ) == [], "запись на интервале не в состоянии «занят»"
    assert q(path, f"SELECT count(*) FROM appointments WHERE status IN {BUSY}")[0][0] == q(
        path, "SELECT count(*) FROM schedule_slots WHERE state = 'занят'"
    )[0][0]


@pytest.mark.parametrize("today,now", SCENARIOS, ids=SCENARIO_IDS)
def test_generated_appointments_authorship_and_creation_time(build, today, now):
    """Автор записи - регистратор или сам пациент (его аккаунт); запись оформлена раньше приёма и до дня сборки."""
    path = build(today, now)
    moment = effective_now(today, now)
    rows = q(
        path,
        "SELECT a.id, a.created_by_user_id, a.created_at, s.start_at, p.user_id FROM appointments a"
        " JOIN schedule_slots s ON s.id = a.slot_id JOIN patients p ON p.id = a.patient_id WHERE a.id >= ?",
        FIRST_GENERATED_ID,
    )
    assert rows
    registrar = q(path, "SELECT id FROM users WHERE login = 'registrar'")[0][0]
    self_booked = 0
    for aid, author, created, start, patient_user in rows:
        assert author in (registrar, patient_user), aid
        self_booked += author == patient_user
        assert created < start, aid
        assert created[:10] < moment.date().isoformat(), aid
    assert 0 < self_booked < len(rows)  # есть и оформленные пациентом, и оформленные регистратором
