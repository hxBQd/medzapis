"""1.8: записи пациентов на месячный горизонт. Вызывается из db.init_db сразу после seed.sql.

Почему Python, а не SQL в seed.sql: набор записей зависит от фактических интервалов (будни, горизонт «сегодня .. +месяц»,
отпуск врача) и от текущего времени, а seed.sql при каждой сборке сдвигает даты. Модуль читает уже созданные интервалы и
считает по ним, поэтому нормы выдерживаются при любой опорной дате.

Что делает (в одной транзакции):
1. Приводит к модели явки/неявки записи, интервалы которых уже начались на момент сборки («активна» в прошлом, «явился» после
   конца приёма): `состоялась` или `неявка`; приём, который идёт прямо сейчас, - `явился`. Затрагиваются и прежние записи 1-19.
2. Для каждого пациента выбирает число записей за горизонт в диапазоне его группы (id % 20, см. комментарий к пациентам в seed.sql),
   раскладывает даты примерно равноудалённо по рабочим дням горизонта и на каждую дату берёт случайный свободный интервал
   любого из 20 врачей (специальности равноправны, распределение по врачам равномерное; точную загрузку задаёт 1.9).
3. Создаёт записи (appointments с id 20 и выше) и переводит их интервалы в «занят». Кабинет записи - кабинет её интервала.

Гарантии: нет двух записей пациента на один момент (в т. ч. к разным врачам); один интервал - одна запись (интервал
выбирается из свободных, плюс индекс C1); кабинет и врач не пересекаются, потому что запись стоит ровно на одном интервале, а интервалы
кабинета не пересекаются (триггеры C11). Результат детерминирован: при одной опорной дате и времени сборки - одни и те же записи.

Норма пациента «записей за горизонт» = записи со статусами активна/явился/неявка/состоялась (занимающие интервал), чьи интервалы
лежат от начала опорного дня до последнего интервала горизонта (включая сегодняшние уже прошедшие). Отменённые и перенесённые не считаются.
"""

import random
from datetime import datetime, time, timedelta

# Статусы, занимающие интервал (как индекс ux_appointments_busy_slot и booking.BUSY).
BUSY = ("активна", "явился", "неявка", "состоялась")

# Группы пациентов 1.7 по id % 20: (название, id % 20 от, до включительно, записей от, до).
GROUPS = (
    ("редко", 0, 4, 0, 3),
    ("регулярно", 5, 13, 4, 10),
    ("часто", 14, 17, 15, 25),
    ("очень часто", 18, 19, 30, 45),
)

SLOT_MINUTES = 20
NO_SHOW_SHARE = 0.10  # доля неявок среди закрытых прошедших записей
REGISTRAR_USER_ID = 2  # users.id регистратора; остальные записи пациент «оформил сам» под своим аккаунтом
SELF_BOOKED_SHARE = 0.4
FIRST_NEW_ID = 20  # id 1-19 заняты прежними записями seed.sql
RNG_SEED = 18  # фиксированное зерно: данные детерминированы

FMT = "%Y-%m-%d %H:%M:%S"


def group_of(patient_id):
    """(название, минимум, максимум) записей за горизонт по правилу 1.7."""
    r = patient_id % 20
    for name, lo_id, hi_id, lo, hi in GROUPS:
        if lo_id <= r <= hi_id:
            return name, lo, hi
    raise ValueError(patient_id)


def _parse(text):
    return datetime.strptime(text, FMT)


def _closed_status(rng, was_present):
    """Статус закрытой прошедшей записи: пришедший - состоялась; не отмеченный - иногда неявка (NO_SHOW_SHARE)."""
    if was_present:
        return "состоялась"
    return "неявка" if rng.random() < NO_SHOW_SHARE else "состоялась"


def _attendance(status, start):
    """Время отметки явки: как в прежних записях seed (состоялась - к началу, неявка - через 20 минут, явился - за 5 минут)."""
    if status == "состоялась":
        return start
    if status == "неявка":
        return start + timedelta(minutes=SLOT_MINUTES)
    if status == "явился":
        return start - timedelta(minutes=5)
    return None


def _status_by_time(rng, start, now):
    """Состояние записи на момент сборки по времени её интервала."""
    end = start + timedelta(minutes=SLOT_MINUTES)
    if start > now:
        return "активна"
    if end > now:
        return "явился"  # приём идёт прямо сейчас
    return _closed_status(rng, False)


def normalize_past(con, rng, now):
    """Шаг 1: прежние записи, чьё время уже наступило, приводятся к модели явки/неявки (ни «активна», ни «явился» в прошлом)."""
    rows = con.execute(
        "SELECT a.id, a.status, s.start_at FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id"
        " WHERE a.status IN ('активна', 'явился') AND s.start_at <= ? ORDER BY a.id",
        (now.strftime(FMT),),
    ).fetchall()
    for appt_id, status, start_at in rows:
        start = _parse(start_at)
        end = start + timedelta(minutes=SLOT_MINUTES)
        if status == "явился":
            if end > now:
                continue  # приём ещё идёт
            new = "состоялась"
        else:
            new = _status_by_time(rng, start, now)
            if new == "активна":
                continue
        marked = _attendance(new, start)
        con.execute(
            "UPDATE appointments SET status = ?, attendance_marked_at = COALESCE(attendance_marked_at, ?) WHERE id = ?",
            (new, marked.strftime(FMT), appt_id),
        )
    return len(rows)


def _targets(patient_ids, existing, rng):
    """Целевое число записей за горизонт каждого пациента: значения диапазона группы по кругу (среднее = середина диапазона), перемешаны."""
    by_group = {}
    for pid in patient_ids:
        by_group.setdefault(group_of(pid)[0], []).append(pid)
    result = {}
    for name, members in by_group.items():
        _, lo, hi = group_of(members[0])
        values = [lo + j % (hi - lo + 1) for j in range(len(members))]
        rng.shuffle(values)
        for pid, value in zip(members, values):
            # прежние записи в горизонте уже входят в норму; в диапазон группы они укладываются (проверяется тестом)
            result[pid] = max(value, existing.get(pid, 0))
    return result


def _ideal_days(total, existing_days, workdays, rng):
    """Дни (индексы рабочих дней) для новых записей: total (норма пациента) позиций, равноудалённых по горизонту со случайной фазой;
    по одной ближайшей позиции на каждую уже существующую запись исключается, чтобы вместе с ними даты оставались равномерными."""
    if total <= 0:
        return []
    phase = rng.random()
    positions = [min(int((j + phase) * workdays / total), workdays - 1) for j in range(total)]
    for day in existing_days:
        if not positions:
            break
        nearest = min(range(len(positions)), key=lambda k: abs(positions[k] - day))
        positions.pop(nearest)
    return positions


def generate(con, today, now):
    """Создать записи пациентов на горизонт [today .. последний день расписания]. today - 'ГГГГ-ММ-ДД', now - datetime сборки."""
    rng = random.Random(RNG_SEED)
    now_s = now.strftime(FMT)

    con.execute("BEGIN IMMEDIATE")
    try:
        normalize_past(con, rng, now)

        # Рабочие дни горизонта и свободные интервалы по дням (состояние «свободен»: ни записи, ни отпуска).
        slots = con.execute(
            "SELECT id, doctor_id, start_at FROM schedule_slots WHERE state = 'свободен' AND substr(start_at, 1, 10) >= ?"
            " ORDER BY start_at, id",
            (today,),
        ).fetchall()
        days = sorted({s[2][:10] for s in slots})
        if not days:
            con.execute("COMMIT")
            return {"created": 0}
        day_index = {d: i for i, d in enumerate(days)}
        free = {d: [] for d in days}
        for slot_id, doctor_id, start_at in slots:
            free[start_at[:10]].append((slot_id, doctor_id, start_at))
        for d in days:
            rng.shuffle(free[d])

        # Прежние записи пациентов: занятые моменты (любая дата) и число записей в горизонте с их днями.
        times = {}
        existing_days = {}
        for pid, start_at, status in con.execute(
            "SELECT a.patient_id, s.start_at, a.status FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id"
            " WHERE a.status IN ('активна', 'явился', 'неявка', 'состоялась')"
        ):
            times.setdefault(pid, set()).add(start_at)
            if start_at[:10] >= today and start_at[:10] in day_index:
                existing_days.setdefault(pid, []).append(day_index[start_at[:10]])
        existing = {pid: len(v) for pid, v in existing_days.items()}

        patient_ids = [r[0] for r in con.execute("SELECT id FROM patients ORDER BY id")]
        user_of = dict(con.execute("SELECT id, user_id FROM patients"))
        targets = _targets(patient_ids, existing, rng)

        # Задачи (пациент, желаемый день); порядок перемешан, чтобы ни одна группа не занимала лучшие интервалы первой.
        tasks = []
        for pid in patient_ids:
            for d in _ideal_days(targets[pid], existing_days.get(pid, []), len(days), rng):
                tasks.append((pid, d))
        rng.shuffle(tasks)
        if len(tasks) > sum(len(v) for v in free.values()):
            raise RuntimeError("seed_appointments: записей больше, чем свободных интервалов в горизонте")

        doctor_days = {}  # пациент -> {(врач, день)}: стараемся не записывать к одному врачу дважды в день

        def pick(pid, day_idx):
            """Свободный интервал на день без пересечения по времени с записями пациента; вне пределов дня - None."""
            lst = free[days[day_idx]]
            busy_times = times.setdefault(pid, set())
            used = doctor_days.setdefault(pid, set())
            for strict in (True, False):
                for k in range(len(lst) - 1, -1, -1):
                    slot_id, doctor_id, start_at = lst[k]
                    if start_at in busy_times:
                        continue
                    if strict and (doctor_id, day_idx) in used:
                        continue
                    lst[k] = lst[-1]
                    lst.pop()
                    return slot_id, doctor_id, start_at
            return None

        chosen = []
        for pid, wanted in tasks:
            got = None
            for shift in range(len(days)):  # ближайший к желаемому дню день с подходящим интервалом
                for day_idx in {wanted - shift, wanted + shift}:
                    if 0 <= day_idx < len(days):
                        got = pick(pid, day_idx)
                        if got:
                            break
                if got:
                    break
            if got is None:
                raise RuntimeError(f"seed_appointments: нет свободного интервала для пациента {pid}")
            slot_id, doctor_id, start_at = got
            times[pid].add(start_at)
            doctor_days[pid].add((doctor_id, day_index[start_at[:10]]))
            chosen.append((pid, slot_id, start_at))

        # Строки записей в хронологическом порядке (id растут вместе со временем приёма).
        chosen.sort(key=lambda c: (c[2], c[1]))
        yesterday_end = datetime.combine(now.date() - timedelta(days=1), time(17, 0))
        rows = []
        for n, (pid, slot_id, start_at) in enumerate(chosen):
            start = _parse(start_at)
            status = _status_by_time(rng, start, now)
            created = datetime.combine(start.date() - timedelta(days=rng.randint(1, 14)), time(rng.randint(9, 16), rng.randint(0, 59)))
            created = min(created, yesterday_end - timedelta(minutes=rng.randint(0, 480)))  # запись оформлена до сегодняшнего дня
            self_booked = user_of.get(pid) is not None and rng.random() < SELF_BOOKED_SHARE
            marked = _attendance(status, start)
            rows.append(
                (
                    FIRST_NEW_ID + n,
                    pid,
                    slot_id,
                    user_of[pid] if self_booked else REGISTRAR_USER_ID,
                    created.strftime(FMT),
                    status,
                    marked.strftime(FMT) if marked else None,
                )
            )
        con.executemany(
            "INSERT INTO appointments (id, patient_id, slot_id, created_by_user_id, created_at, status, change_reason, attendance_marked_at)"
            " VALUES (?, ?, ?, ?, ?, ?, NULL, ?)",
            [(r[0], r[1], r[2], r[3], r[4], r[5], r[6]) for r in rows],
        )
        con.executemany("UPDATE schedule_slots SET state = 'занят' WHERE id = ?", [(r[2],) for r in rows])
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return {"created": len(rows), "workdays": len(days), "now": now_s}
