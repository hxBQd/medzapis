"""S12-S14: расписание и загрузка (3.5, 3.4), формирование (3.2), отсутствие врача (3.3), справочник врачей (3.1)."""

import re
import sqlite3
from datetime import datetime, timedelta

from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from auth import ADMIN, DOCTOR, REGISTRAR, roles_required
from db import get_db, log_op, transaction
from messages import flash_msg

bp = Blueprint("schedule", __name__, url_prefix="/schedule")
BUSY = (
    "активна",
    "явился",
    "состоялась",
)  # записи, учитываемые в загрузке (спецификация 3.4)
HELD = BUSY + ("неявка",)  # записи, занимающие интервал (индекс C1)
ROWS, MAX_DAYS = 300, 366
FIO = "{0}.last_name || ' ' || {0}.first_name || COALESCE(' ' || {0}.middle_name, '')"
DOC_NAME, PAT_NAME = FIO.format("d"), FIO.format("p")


def now_dt():
    """Текущее время (в тестах подменяется)."""
    return datetime.now()


def parse_date(s):
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime((s or "").strip(), fmt).date()
        except ValueError:
            pass
    return None


def parse_hm(s):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", (s or "").strip())
    return (
        int(m[1]) * 60 + int(m[2]) if m and int(m[1]) < 24 and int(m[2]) < 60 else None
    )


def stamp(day, minutes=0):
    return f"{day:%Y-%m-%d} {minutes // 60:02d}:{minutes % 60:02d}:00"


def rudate(text):
    return f"{text[8:10]}.{text[5:7]}.{text[:4]}"


def bounds(d1, d2):
    return f"{d1:%Y-%m-%d} 00:00:00", f"{d2 + timedelta(days=1):%Y-%m-%d} 00:00:00"


def fail(code, status=400, **kw):
    flash_msg(code, **kw)
    return status


def int_or_none(value):
    return int(value) if (value or "").strip().isdigit() else None


def my_doctor():
    """Карточка врача текущего пользователя; врач без карточки получает 403."""
    me = (
        get_db()
        .execute("SELECT id, is_chief FROM doctors WHERE user_id = ?", (g.user["id"],))
        .fetchone()
    )
    if me is None:
        log_op(
            g.user["id"],
            "ошибка",
            "доступ",
            None,
            None,
            "Отказано в доступе: у врача нет карточки в справочнике",
        )
        abort(403)
    return me


def all_doctors():
    return (
        get_db()
        .execute(
            f"SELECT d.id, {DOC_NAME} AS name FROM doctors d ORDER BY d.last_name, d.first_name"
        )
        .fetchall()
    )


# ---------- S12. Расписание и загрузка (процессы 3.4, 3.5) ----------


@bp.route("")
@roles_required(REGISTRAR, DOCTOR, ADMIN)
def overview():
    con, role = get_db(), g.user["role"]
    me = my_doctor() if role == DOCTOR else None
    broad = (
        me is None or me["is_chief"]
    )  # врач видит себя, главный врач, регистратор и администратор - всех
    doctors = (
        all_doctors() if broad else [d for d in all_doctors() if d["id"] == me["id"]]
    )
    sel = int_or_none(request.args.get("doctor_id"))
    if sel is not None and sel not in {d["id"] for d in doctors}:
        if role == DOCTOR:
            log_op(
                g.user["id"],
                "ошибка",
                "доступ",
                "doctors",
                sel,
                f"Отказано в доступе: {request.method} {request.path} (чужое расписание)",
            )
            abort(403)
        abort(404)
    if not broad:
        sel = me["id"]
    today = now_dt().date()
    d1 = parse_date(request.args.get("date_from")) or today
    d2 = parse_date(request.args.get("date_to")) or today + timedelta(days=6)
    ctx = dict(
        doctors=doctors,
        broad=broad,
        sel=sel,
        d1=f"{d1:%Y-%m-%d}",
        d2=f"{d2:%Y-%m-%d}",
        slots=None,
        load=None,
        more=False,
        show_patient=role != ADMIN,
    )
    if d2 < d1:
        status = fail(
            "M06"
        )  # сообщение ставится до отрисовки, иначе полоса появится на следующей странице
        return render_template("s12_schedule.html", **ctx), status
    lo, hi = bounds(d1, d2)
    ids = [sel] if sel else [d["id"] for d in doctors]
    marks = ",".join("?" * len(ids))
    slots = con.execute(
        f"SELECT s.start_at, s.end_at, r.room_number, s.state, d.id AS doctor_id, {DOC_NAME} AS doctor,"
        f" (SELECT {PAT_NAME} FROM appointments a JOIN patients p ON p.id = a.patient_id"
        f"  WHERE a.slot_id = s.id AND a.status IN ({','.join('?' * len(HELD))})) AS patient"
        f" FROM schedule_slots s JOIN doctors d ON d.id = s.doctor_id JOIN rooms r ON r.id = s.room_id"
        f" WHERE s.doctor_id IN ({marks}) AND s.start_at >= ? AND s.start_at < ? ORDER BY s.start_at, d.last_name, d.id LIMIT {ROWS + 1}",
        (*HELD, *ids, lo, hi),
    ).fetchall()
    load = con.execute(
        f"SELECT d.id, {DOC_NAME} AS name, COUNT(s.id) AS planned,"
        f" COALESCE(SUM(EXISTS(SELECT 1 FROM appointments a WHERE a.slot_id = s.id AND a.status IN ({','.join('?' * len(BUSY))}))), 0) AS busy"
        f" FROM doctors d LEFT JOIN schedule_slots s ON s.doctor_id = d.id AND s.state <> 'недоступен'"
        f" AND s.start_at >= ? AND s.start_at < ? WHERE d.id IN ({marks}) GROUP BY d.id ORDER BY d.last_name, d.id",
        (*BUSY, lo, hi, *ids),
    ).fetchall()
    ctx["more"] = len(slots) > ROWS
    ctx["slots"] = [
        dict(
            date=rudate(s["start_at"]),
            time=f"{s['start_at'][11:16]}–{s['end_at'][11:16]}",
            room=s["room_number"],
            state=s["state"],
            doctor=s["doctor"],
            patient=(
                s["patient"]
                if s["patient"]
                and (role == REGISTRAR or s["doctor_id"] == (me and me["id"]))
                else ""
            ),
        )
        for s in slots[:ROWS]
    ]
    ctx["load"] = [
        dict(
            name=r["name"],
            planned=r["planned"],
            busy=r["busy"],
            pct=(
                f"{r['busy'] * 100 / r['planned']:.1f}".replace(".", ",")
                if r["planned"]
                else "—"
            ),
        )
        for r in load
    ]
    if not slots:
        flash_msg("M48")
    return render_template("s12_schedule.html", **ctx)


# ---------- S13. Формирование и корректировка расписания (процессы 3.2, 3.3) ----------

DEFAULTS = dict(
    start="09:00",
    end="17:00",
    duration="20",
    lunch_from="13:00",
    lunch_to="14:00",
    skip_weekends="1",
)


LUNCH_LINE = 13 * 60  # граница правила второго кабинета: начало интервала до 13:00 - основной кабинет, с 13:00 - второй


class RoomClash(Exception):
    """Кабинет интервала в это время занят интервалом другого врача (защита от пересечений, C11)."""

    def __init__(self, room, start_at, doctor):
        super().__init__(room, start_at, doctor)
        self.room, self.start_at, self.doctor = room, start_at, doctor


def room_pair(con, doctor_id):
    """(основной кабинет, второй кабинет) врача по правилу второго кабинета: второй - следующий по номеру кабинет того же отделения
    по кругу (у последнего - первый); как в seed.sql (LEAD/FIRST_VALUE). None - у врача не указан кабинет."""
    main = con.execute("SELECT room_id FROM doctors WHERE id = ?", (doctor_id,)).fetchone()["room_id"]
    if main is None:
        return None
    ids = [
        r["id"]
        for r in con.execute(
            "SELECT id FROM rooms WHERE department_id = (SELECT department_id FROM rooms WHERE id = ?) ORDER BY room_number",
            (main,),
        )
    ]
    return main, ids[(ids.index(main) + 1) % len(ids)]


def split_parts(parts, line=LUNCH_LINE):
    """Разбить рабочие отрезки (минуты) по границе 13:00: интервал не должен её пересекать."""
    out = []
    for a, b in parts:
        out += [(a, line), (line, b)] if a < line < b else [(a, b)]
    return [(a, b) for a, b in out if b > a]


def affected_appointments(doctor_id, d1, d2):
    lo, hi = bounds(d1, d2)
    return (
        get_db()
        .execute(
            f"SELECT a.id, s.start_at, {PAT_NAME} AS patient FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id"
            " JOIN patients p ON p.id = a.patient_id WHERE s.doctor_id = ? AND a.status = 'активна' AND s.start_at >= ? AND s.start_at < ?"
            " ORDER BY s.start_at",
            (doctor_id, lo, hi),
        )
        .fetchall()
    )


def render_manage(form, status=200):
    q = request.args
    aff = []
    a_doc, a1, a2 = (
        int_or_none(q.get("abs_doctor")),
        parse_date(q.get("abs_from")),
        parse_date(q.get("abs_to")),
    )
    if a_doc and a1 and a2:
        aff = [
            dict(
                id=r["id"],
                date=rudate(r["start_at"]),
                time=r["start_at"][11:16],
                patient=r["patient"],
            )
            for r in affected_appointments(a_doc, a1, a2)
        ]
    return (
        render_template("s13_manage.html", doctors=all_doctors(), f=form, affected=aff),
        status,
    )


@bp.route("/manage")
@roles_required(REGISTRAR)
def manage():
    return render_manage({**DEFAULTS, **{k: v for k, v in request.args.items() if v}})


def read_period(form, names):
    """(doctor_id, d1, d2, отсутствующие поля); врач должен существовать, даты разбираться."""
    doc, d1, d2 = (
        int_or_none(form.get("doctor_id")),
        parse_date(form.get("date_from")),
        parse_date(form.get("date_to")),
    )
    if (
        doc
        and get_db().execute("SELECT 1 FROM doctors WHERE id = ?", (doc,)).fetchone()
        is None
    ):
        doc = None
    missing = [n for n, v in zip(names, (doc, d1, d2)) if not v]
    return doc, d1, d2, missing


@bp.route("/generate", methods=["POST"])
@roles_required(REGISTRAR)
def generate():
    f = request.form
    form = {
        **DEFAULTS,
        **{k: v for k, v in f.items()},
        "skip_weekends": f.get("skip_weekends", ""),
    }
    doc, d1, d2, missing = read_period(f, ("Врач", "Дата с", "Дата по"))
    missing += [
        n
        for n, k in (
            ("Начало работы", "start"),
            ("Конец работы", "end"),
            ("Длительность приёма", "duration"),
        )
        if not f.get(k, "").strip()
    ]
    lunch = [f.get("lunch_from", "").strip(), f.get("lunch_to", "").strip()]
    if bool(lunch[0]) != bool(lunch[1]):
        missing.append("Обед по" if lunch[0] else "Обед с")
    if missing:
        return render_manage(form, fail("M05", поля=", ".join(missing)))
    if d2 < d1 or (d2 - d1).days >= MAX_DAYS:
        return render_manage(form, fail("M06"))
    start, end, dur = (
        parse_hm(f["start"]),
        parse_hm(f["end"]),
        int_or_none(f["duration"]),
    )
    l1, l2 = (parse_hm(lunch[0]), parse_hm(lunch[1])) if lunch[0] else (0, 0)
    if (
        None in (start, end, l1, l2)
        or dur is None
        or end <= start
        or not 5 <= dur <= 120
        or (lunch[0] and l2 <= l1)
    ):
        return render_manage(form, fail("M38"))
    rooms = room_pair(get_db(), doc)
    if rooms is None:
        return render_manage(
            form, fail("M05", поля="Кабинет врача (укажите его в справочнике врачей)")
        )
    parts = split_parts(
        [(start, min(end, l1)), (max(start, l2), end)] if lunch[0] else [(start, end)]
    )
    n = k = 0
    try:
        with transaction() as con:
            n, k = create_slots(con, doc, rooms, parts, d1, d2, dur, bool(f.get("skip_weekends")))
            log_op(
                g.user["id"],
                "операция",
                "расписание",
                "doctors",
                doc,
                f"Формирование расписания {d1:%Y-%m-%d} - {d2:%Y-%m-%d}: создано интервалов {n}, уже существовало {k}",
                con,
            )
    except RoomClash as clash:
        return render_manage(
            form,
            fail(
                "M52",
                409,
                кабинет=clash.room,
                дата=rudate(clash.start_at),
                время=clash.start_at[11:16],
                врач=clash.doctor,
            ),
        )
    flash_msg("M37", n=n, k=k)
    return redirect(
        url_for(
            "schedule.manage",
            doctor_id=doc,
            date_from=f"{d1:%Y-%m-%d}",
            date_to=f"{d2:%Y-%m-%d}",
        )
    )


def create_slots(con, doc, rooms, parts, d1, d2, dur, skip_weekends):
    """Создать интервалы врача по отрезкам рабочего времени. Кабинет - по правилу второго кабинета (начало до 13:00 - основной,
    с 13:00 - второй). Уже существующие интервалы врача пропускаются. Если кабинет в это время занят интервалом другого врача
    (кроме «недоступен»), вся операция отменяется (RoomClash). -> (создано, уже существовало)."""
    main, second = rooms
    n = k = 0
    lo, hi = bounds(d1, d2)
    old = con.execute(
        "SELECT start_at, end_at FROM schedule_slots WHERE doctor_id = ? AND start_at >= ? AND start_at < ?",
        (doc, lo, hi),
    ).fetchall()
    for i in range((d2 - d1).days + 1):
        day = d1 + timedelta(days=i)
        if skip_weekends and day.weekday() >= 5:
            continue
        for a, b in parts:
            for t in range(a, b - dur + 1, dur):
                s, e = stamp(day, t), stamp(day, t + dur)
                if any(o["start_at"] < e and o["end_at"] > s for o in old):
                    k += 1
                    continue
                room = main if t < LUNCH_LINE else second
                clash = con.execute(
                    "SELECT o.start_at, r.room_number, d.last_name || ' ' || substr(d.first_name, 1, 1) || '.' AS doctor"
                    " FROM schedule_slots o JOIN doctors d ON d.id = o.doctor_id JOIN rooms r ON r.id = o.room_id"
                    " WHERE o.room_id = ? AND o.state <> 'недоступен' AND o.start_at < ? AND o.end_at > ?"
                    " ORDER BY o.start_at LIMIT 1",
                    (room, e, s),
                ).fetchone()
                if clash:
                    raise RoomClash(clash["room_number"], s, clash["doctor"])
                con.execute(
                    "INSERT INTO schedule_slots (doctor_id, room_id, start_at, end_at, state)"
                    " VALUES (?, ?, ?, ?, 'свободен')",
                    (doc, room, s, e),
                )
                n += 1
    return n, k


@bp.route("/absence", methods=["POST"])
@roles_required(REGISTRAR)
def absence():
    f = request.form
    doc, d1, d2, missing = read_period(f, ("Врач", "Дата с", "Дата по"))
    reason = f.get("reason", "")
    if reason not in ("отпуск", "перерыв"):
        missing.append("Причина")
    form = {**DEFAULTS, **f}
    if missing:
        return render_manage(form, fail("M05", поля=", ".join(missing)))
    if d2 < d1 or (d2 - d1).days >= MAX_DAYS:
        return render_manage(form, fail("M06"))
    lo, hi = bounds(d1, d2)
    with transaction() as con:
        n = con.execute(
            "UPDATE schedule_slots SET state = 'недоступен' WHERE doctor_id = ? AND state = 'свободен' AND start_at >= ? AND start_at < ?"
            f" AND NOT EXISTS (SELECT 1 FROM appointments a WHERE a.slot_id = schedule_slots.id AND a.status IN ({','.join('?' * len(HELD))}))",
            (doc, lo, hi, *HELD),
        ).rowcount
        m = len(affected_appointments(doc, d1, d2))
        log_op(
            g.user["id"],
            "операция",
            "расписание",
            "doctors",
            doc,
            f"Интервалы недоступны ({reason}) {d1:%Y-%m-%d} - {d2:%Y-%m-%d}: отмечено {n}, записей для переноса {m}",
            con,
        )
    flash_msg("M39", n=n, m=m) if m else flash_msg("M42" if n else "M48")
    return redirect(
        url_for(
            "schedule.manage",
            doctor_id=doc,
            date_from=f"{d1:%Y-%m-%d}",
            date_to=f"{d2:%Y-%m-%d}",
            abs_doctor=doc,
            abs_from=f"{d1:%Y-%m-%d}",
            abs_to=f"{d2:%Y-%m-%d}",
        )
    )


# ---------- S14. Справочник врачей (процесс 3.1) ----------


def norm(s):
    return " ".join((s or "").lower().replace("ё", "е").split())


def render_doctors(form, status=200):
    con = get_db()
    rows = con.execute(
        f"SELECT d.id, {DOC_NAME} AS name, sp.name AS specialty, dp.name AS department, r.room_number, d.is_chief, u.login"
        " FROM doctors d JOIN specialties sp ON sp.id = d.specialty_id JOIN departments dp ON dp.id = d.department_id"
        " LEFT JOIN rooms r ON r.id = d.room_id LEFT JOIN users u ON u.id = d.user_id ORDER BY d.last_name, d.first_name"
    ).fetchall()
    return (
        render_template(
            "s14_doctors.html",
            rows=rows,
            f=form,
            specialties=con.execute(
                "SELECT id, name FROM specialties ORDER BY name"
            ).fetchall(),
            departments=con.execute(
                "SELECT id, name FROM departments ORDER BY name"
            ).fetchall(),
            rooms=con.execute(
                "SELECT id, room_number, department_id FROM rooms ORDER BY room_number"
            ).fetchall(),
            users=con.execute(
                "SELECT u.id, u.login FROM users u JOIN roles r ON r.id = u.role_id WHERE r.name = 'врач' ORDER BY u.login"
            ).fetchall(),
        ),
        status,
    )


@bp.route("/doctors", methods=["GET", "POST"])
@roles_required(ADMIN)
def doctors():
    con = get_db()
    if request.method == "GET":
        edit = int_or_none(request.args.get("edit"))
        form = {}
        if edit:
            row = con.execute(
                "SELECT * FROM doctors WHERE id = ?", (edit,)
            ).fetchone() or abort(404)
            form = dict(row)
        return render_doctors(form)
    f = request.form
    form = {
        k: f.get(k, "").strip()
        for k in (
            "id",
            "last_name",
            "first_name",
            "middle_name",
            "specialty_id",
            "department_id",
            "room_id",
            "user_id",
        )
    }
    form["is_chief"] = 1 if f.get("is_chief") else 0
    did = int_or_none(form["id"])
    if form["id"] and (
        did is None
        or con.execute("SELECT 1 FROM doctors WHERE id = ?", (did,)).fetchone() is None
    ):
        abort(404)
    spec, dept = int_or_none(form["specialty_id"]), int_or_none(form["department_id"])
    room, uid = int_or_none(form["room_id"]), int_or_none(form["user_id"])
    ok = (
        lambda table, key: key is not None
        and con.execute(f"SELECT 1 FROM {table} WHERE id = ?", (key,)).fetchone()
        is not None
    )  # noqa: E731
    missing = [
        n
        for n, v in (
            ("Фамилия", form["last_name"]),
            ("Имя", form["first_name"]),
            ("Специальность", ok("specialties", spec)),
            ("Отделение", ok("departments", dept)),
        )
        if not v
    ]
    if form["room_id"] and not (
        room
        and con.execute(
            "SELECT 1 FROM rooms WHERE id = ? AND department_id = ?", (room, dept)
        ).fetchone()
    ):
        missing.append("Кабинет (из выбранного отделения)")
    if form["user_id"] and not ok("users", uid):
        missing.append("Учётная запись")
    if missing:
        return render_doctors(form, fail("M05", поля=", ".join(missing)))
    key = (
        norm(form["last_name"]),
        norm(form["first_name"]),
        norm(form["middle_name"]),
        spec,
    )
    for d in con.execute(
        "SELECT id, last_name, first_name, middle_name, specialty_id FROM doctors"
    ).fetchall():
        if d["id"] != did and key == (
            norm(d["last_name"]),
            norm(d["first_name"]),
            norm(d["middle_name"]),
            d["specialty_id"],
        ):
            return render_doctors(form, fail("M40"))
    if uid:
        if (
            con.execute(
                "SELECT 1 FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = ? AND r.name = 'врач'",
                (uid,),
            ).fetchone()
            is None
        ):
            return render_doctors(form, fail("M46"))
        if con.execute(
            "SELECT 1 FROM doctors WHERE user_id = ? AND id IS NOT ?", (uid, did)
        ).fetchone():
            return render_doctors(form, fail("M41"))
    values = (
        form["last_name"],
        form["first_name"],
        form["middle_name"] or None,
        spec,
        dept,
        room,
        form["is_chief"],
        uid,
    )
    try:
        with transaction() as c:
            if did:
                c.execute(
                    "UPDATE doctors SET last_name = ?, first_name = ?, middle_name = ?, specialty_id = ?, department_id = ?,"
                    " room_id = ?, is_chief = ?, user_id = ? WHERE id = ?",
                    (*values, did),
                )
            else:
                did = c.execute(
                    "INSERT INTO doctors (last_name, first_name, middle_name, specialty_id, department_id, room_id,"
                    " is_chief, user_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    values,
                ).lastrowid
            log_op(
                g.user["id"],
                "операция",
                "изменение" if form["id"] else "создание",
                "doctors",
                did,
                f"Справочник врачей: {form['last_name']} {form['first_name'][0]}.",
                c,
            )
    except sqlite3.IntegrityError:
        return render_doctors(form, fail("M41"))
    flash_msg("M42")
    return redirect(url_for("schedule.doctors"))
