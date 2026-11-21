"""S16: три отчёта (процесс 4): приёмы, заболеваемость по МКБ-10, неявки; вывод на экран, CSV, печатная форма."""

import csv
import io
import re
from datetime import datetime, timedelta

from flask import (
    Blueprint,
    Response,
    abort,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from auth import ADMIN, DOCTOR, REGISTRAR, roles_required
from db import get_db, log_op
from messages import flash_msg

bp = Blueprint("reports", __name__, url_prefix="/reports")
TITLES = {
    "visits": "Приёмы по врачам и отделениям",
    "morbidity": "Заболеваемость по группам диагнозов",
    "noshow": "Неявки пациентов",
}
FIO = "{0}.last_name || ' ' || {0}.first_name || COALESCE(' ' || {0}.middle_name, '')"
DOC_NAME, PAT_NAME = FIO.format("d"), FIO.format("p")
# слот приёма, врач и отделение; период и отбор добавляются условиями ниже
FROM = (
    " FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id JOIN doctors d ON d.id = s.doctor_id"
    " JOIN departments dp ON dp.id = d.department_id"
)
PERIOD = " AND s.start_at >= ? AND s.start_at < ?"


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


def int_or_none(value):
    return int(value) if re.fullmatch(r"\d{1,9}", (value or "").strip()) else None


def pct(part, whole):
    return f"{part * 100 / whole:.1f}".replace(".", ",") if whole else "—"


def visibility():
    """(id врача, которым ограничены данные; None - все, можно ли выгружать CSV).
    Врач видит только свои приёмы, главный врач - всех; регистратор и администратор - всех; CSV - администратор и главный врач.
    """
    if g.user["role"] != DOCTOR:
        return None, g.user["role"] == ADMIN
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
    return (None if me["is_chief"] else me["id"]), bool(me["is_chief"])


def visits(con, lo, hi, flt, args, p):
    by_dept = p["group"] == "dept"
    rows = con.execute(
        f"SELECT dp.name AS dept, {'' if by_dept else DOC_NAME + ' AS doctor,'} COUNT(*) AS n"
        + FROM
        + f" WHERE a.status = 'состоялась'{PERIOD}{flt} GROUP BY {'dp.id' if by_dept else 'd.id'} ORDER BY dp.name, d.last_name, d.id",
        (lo, hi, *args),
    ).fetchall()
    total = sum(r["n"] for r in rows)
    head = ["Отделение", "Приёмов"] if by_dept else ["Врач", "Отделение", "Приёмов"]
    body = [
        [r["dept"], r["n"]] if by_dept else [r["doctor"], r["dept"], r["n"]]
        for r in rows
    ]
    return head, body, (["Всего", total] if by_dept else ["Всего", "", total])


def morbidity(con, lo, hi, flt, args, p):
    level = "блок" if p["level"] == "block" else "класс"
    # актуальная версия записи карты (наибольший version_no); диагноз-код поднимается по parent_id до класса или блока
    rows = con.execute(
        "WITH last AS (SELECT m.appointment_id, m.diagnosis_id FROM medical_records m WHERE m.diagnosis_id IS NOT NULL"
        " AND m.version_no = (SELECT MAX(version_no) FROM medical_records WHERE appointment_id = m.appointment_id)),"
        " anc(code_id, id, level, parent_id) AS (SELECT id, id, level, parent_id FROM diagnoses"
        " UNION ALL SELECT anc.code_id, x.id, x.level, x.parent_id FROM anc JOIN diagnoses x ON x.id = anc.parent_id)"
        " SELECT g.code, g.name, COUNT(*) AS n FROM last l JOIN anc ON anc.code_id = l.diagnosis_id AND anc.level = ?"
        " JOIN diagnoses g ON g.id = anc.id JOIN appointments a ON a.id = l.appointment_id JOIN schedule_slots s ON s.id = a.slot_id"
        " JOIN doctors d ON d.id = s.doctor_id JOIN departments dp ON dp.id = d.department_id"
        f" WHERE a.status NOT IN ('отменена', 'перенесена'){PERIOD}{flt} GROUP BY g.id ORDER BY n DESC, g.code",
        (level, lo, hi, *args),
    ).fetchall()
    total = sum(r["n"] for r in rows)
    return (
        ["Код", "Наименование", "Случаев", "Доля, %"],
        [[r["code"], r["name"], r["n"], pct(r["n"], total)] for r in rows],
        ["Всего", "", total, "100,0" if total else "—"],
    )


def noshow(con, lo, hi, flt, args, p):
    rows = con.execute(
        f"SELECT {DOC_NAME} AS doctor, {PAT_NAME} AS patient, p.card_number, SUM(a.status = 'неявка') AS ns,"
        " SUM(a.status = 'отменена') AS cx, COUNT(*) AS n"
        + FROM
        + " JOIN patients p ON p.id = a.patient_id"
        f" WHERE a.status IN ('неявка', 'отменена'){PERIOD}{flt} GROUP BY d.id, p.id HAVING COUNT(*) >= ?"
        " ORDER BY n DESC, ns DESC, d.last_name, p.last_name, p.id",
        (lo, hi, *args, p["threshold"]),
    ).fetchall()
    return (
        ["Врач", "Пациент", "Номер карты", "Неявок", "Отмен", "Всего"],
        [
            [r["doctor"], r["patient"], r["card_number"], r["ns"], r["cx"], r["n"]]
            for r in rows
        ],
        [
            "Всего",
            "",
            "",
            sum(r["ns"] for r in rows),
            sum(r["cx"] for r in rows),
            sum(r["n"] for r in rows),
        ],
    )


BUILDERS = {"visits": visits, "morbidity": morbidity, "noshow": noshow}


@bp.route("")
@roles_required(REGISTRAR, DOCTOR, ADMIN)
def index():
    """Выбор отчёта на экране: перенаправление на маршрут выбранного отчёта с теми же параметрами."""
    kind = (
        request.args.get("report") if request.args.get("report") in TITLES else "visits"
    )
    args = {k: v for k, v in request.args.items() if k != "report" and v}
    return redirect(url_for(f"reports.{kind}_report", **args))


def build(kind):
    con, role = get_db(), g.user["role"]
    own, can_csv = visibility()
    q = request.args
    today = now_dt().date()
    d1 = parse_date(q.get("date_from")) or today.replace(day=1)
    d2 = parse_date(q.get("date_to")) or (
        today.replace(day=28) + timedelta(days=4)
    ).replace(day=1) - timedelta(days=1)
    doctors = (
        con.execute(
            f"SELECT d.id, {DOC_NAME} AS name FROM doctors d ORDER BY d.last_name, d.id"
        ).fetchall()
        if own is None
        else []
    )
    departments = (
        con.execute("SELECT id, name FROM departments ORDER BY name").fetchall()
        if own is None
        else []
    )
    doc = own or int_or_none(q.get("doctor_id"))
    dept = None if own else int_or_none(q.get("department_id"))
    params = dict(
        group="dept" if q.get("group") == "dept" else "doctor",
        level="block" if q.get("level") == "block" else "class",
        threshold=max(1, int_or_none(q.get("threshold")) or 1),
        doctor_id=doc,
        department_id=dept,
    )
    ctx = dict(
        kind=kind,
        title=TITLES[kind],
        d1=f"{d1:%Y-%m-%d}",
        d2=f"{d2:%Y-%m-%d}",
        p=params,
        doctors=doctors,
        departments=departments,
        can_csv=can_csv,
        head=None,
        rows=[],
        total=None,
        made=now_dt().strftime("%d.%m.%Y %H:%M"),
        titles=TITLES,
        role=role,
    )
    if d2 < d1:
        status = flash_msg("M06") or 400  # сообщение ставится до отрисовки страницы
        return render_template("s16_reports.html", **ctx), status
    flt, args = "", []
    for col, val in (("d.id", doc), ("dp.id", dept)):
        if val:
            flt, args = flt + f" AND {col} = ?", args + [val]
    lo, hi = f"{d1:%Y-%m-%d} 00:00:00", f"{d2 + timedelta(days=1):%Y-%m-%d} 00:00:00"
    head, rows, total = BUILDERS[kind](con, lo, hi, flt, args, params)
    if q.get("format") == "csv":
        if not can_csv:
            log_op(
                g.user["id"],
                "ошибка",
                "доступ",
                None,
                None,
                f"Отказано в доступе: выгрузка CSV (роль {role})",
            )
            abort(403)
        log_op(
            g.user["id"],
            "операция",
            "выгрузка",
            "reports",
            None,
            f"Отчёт «{TITLES[kind]}» в CSV за {d1:%Y-%m-%d} - {d2:%Y-%m-%d}",
        )
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        w.writerow([TITLES[kind], f"{d1:%d.%m.%Y} - {d2:%d.%m.%Y}"])
        w.writerow(head)
        w.writerows(rows)
        if rows:
            w.writerow(total)
        return Response(
            "\ufeff" + buf.getvalue(),
            mimetype="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename=report_{kind}_{d1:%Y%m%d}_{d2:%Y%m%d}.csv"
            },
        )
    if not rows:
        flash_msg("M48")
    ctx.update(head=head, rows=rows, total=total if rows else None)
    return render_template("s16_reports.html", **ctx)


@bp.route("/visits")
@roles_required(REGISTRAR, DOCTOR, ADMIN)
def visits_report():
    return build("visits")


@bp.route("/morbidity")
@roles_required(REGISTRAR, DOCTOR, ADMIN)
def morbidity_report():
    return build("morbidity")


@bp.route("/noshow")
@roles_required(REGISTRAR, DOCTOR, ADMIN)
def noshow_report():
    return build("noshow")
