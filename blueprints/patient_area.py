"""S06-S08: регистрация пациента (регистратор), личный кабинет пациента, перенос своих записей, выписка из карты; команда send-reminders."""

from datetime import date, timedelta

import click
from flask import Blueprint, abort, g, redirect, render_template, request, url_for

import auth
import reminders
from auth import PATIENT, REGISTRAR, roles_required
from blueprints import booking
from blueprints.booking import DOC, SLOT_SQL, parse_date, stamp
from db import get_db, log_op, transaction
from messages import flash_msg, text

bp = Blueprint("patient_area", __name__)
MOVE_DAYS, MOVE_LIMIT = 14, 50


def init_app(app):
    @app.cli.command("send-reminders")
    def send_reminders_command():
        """Рассылка напоминаний о приёме на завтра (для cron)."""
        r = reminders.run(booking.now_dt())
        click.echo(text("M50", n=r["delivered"], k=r["queued"], e=r["failed"]))
        if r["failed"]:
            click.echo(text("M49"))


def own_patient():
    """Карточка текущего пациента: все данные кабинета берутся только по patients.user_id; нет карточки - 404."""
    return get_db().execute(
        "SELECT * FROM patients WHERE user_id = ?", (g.user["id"],)
    ).fetchone() or abort(404)


def norm(value):
    return " ".join((value or "").split()).casefold().replace("ё", "е")


# ---------- S06: пациенты ----------


def next_card(con):
    last = (
        con.execute(
            "SELECT max(CAST(card_number AS INTEGER)) FROM patients"
        ).fetchone()[0]
        or 0
    )
    return f"{last + 1:06d}"


def register(form):
    """Процесс 2.1 в одной транзакции. -> (карта, None, создана ли) или (None, (код, подстановки), False).
    Совпадение ФИО (без учёта регистра и ё/е) и даты рождения даёт номер существующей карты, новая не создаётся (M24).
    """
    f = {
        k: " ".join(form.get(k, "").split())
        for k in (
            "last_name",
            "first_name",
            "middle_name",
            "birth_date",
            "phone",
            "email",
            "policy_number",
        )
    }
    missing = [
        t
        for k, t in (
            ("last_name", "Фамилия"),
            ("first_name", "Имя"),
            ("birth_date", "Дата рождения"),
        )
        if not f[k]
    ]
    if missing:
        return None, ("M05", {"поля": ", ".join(missing)}), False
    born = parse_date(f["birth_date"])
    if born is None or born > booking.now_dt().date() or born < date(1900, 1, 1):
        return None, ("M26", {}), False
    with transaction() as con:
        for p in con.execute(
            "SELECT card_number, last_name, first_name, middle_name FROM patients WHERE birth_date = ?",
            (born.isoformat(),),
        ):
            if [norm(p[k]) for k in ("last_name", "first_name", "middle_name")] == [
                norm(f[k]) for k in ("last_name", "first_name", "middle_name")
            ]:
                return p["card_number"], ("M24", {"номер": p["card_number"]}), False
        if (
            f["policy_number"]
            and con.execute(
                "SELECT 1 FROM patients WHERE policy_number = ?", (f["policy_number"],)
            ).fetchone()
        ):
            return None, ("M25", {}), False
        card = next_card(con)
        pid = con.execute(
            "INSERT INTO patients (card_number, last_name, first_name, middle_name, birth_date, phone, email, policy_number, registered_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                card,
                f["last_name"],
                f["first_name"],
                f["middle_name"] or None,
                born.isoformat(),
                f["phone"] or None,
                f["email"] or None,
                f["policy_number"] or None,
                stamp(booking.now_dt()),
            ),
        ).lastrowid
        log_op(
            g.user["id"],
            "операция",
            "регистрация",
            "patients",
            pid,
            f"Зарегистрирован пациент, карта {card}",
            con,
        )
    return card, ("M23", {"номер": card}), True


@bp.route("/patients")
@roles_required(REGISTRAR)
def patients():
    """S06: поиск по номеру карты, фамилии (начало) или полису."""
    q = request.args.get("q", "").strip()
    found = []
    if q:
        found = (
            get_db()
            .execute(
                "SELECT card_number, last_name, first_name, middle_name, birth_date FROM patients "
                "WHERE card_number = ? OR policy_number = ? ORDER BY last_name, first_name",
                (q, q),
            )
            .fetchall()
        )
        found += [
            r
            for r in get_db().execute(
                "SELECT card_number, last_name, first_name, middle_name, birth_date FROM patients "
                "ORDER BY last_name, first_name"
            )
            if norm(r["last_name"]).startswith(norm(q)) and r not in found
        ]
    return render_template("s06_patients.html", q=q, found=found, f={})


@bp.route("/patients/new", methods=["GET", "POST"])
@roles_required(REGISTRAR)
def patients_new():
    if request.method == "GET":
        return render_template("s06_patients.html", q="", found=[], f={})
    card, (code, kw), created = register(request.form)
    flash_msg(code, **kw)
    if card:
        return redirect(url_for("patient_area.patients", q=card))
    return render_template("s06_patients.html", q="", found=[], f=request.form)


# ---------- S07: личный кабинет ----------


def history(con, patient_id, d_from=None, d_to=None):
    """Актуальные (максимальный version_no) записи карты пациента по обращениям за период, с назначениями и результатами."""
    sql = (
        f"SELECT a.id, s.start_at, {DOC} AS doctor, mr.complaints, dg.code AS dcode, dg.name AS dname, mr.recommendations "
        "FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id JOIN doctors d ON d.id = s.doctor_id "
        "JOIN medical_records mr ON mr.appointment_id = a.id "
        "AND mr.version_no = (SELECT MAX(version_no) FROM medical_records WHERE appointment_id = a.id) "
        "LEFT JOIN diagnoses dg ON dg.id = mr.diagnosis_id WHERE a.patient_id = ?"
    )
    args = [patient_id]
    if d_from:
        sql, args = sql + " AND s.start_at >= ?", args + [d_from.isoformat()]
    if d_to:
        sql, args = sql + " AND s.start_at < ?", args + [
            (d_to + timedelta(days=1)).isoformat()
        ]
    visits = [
        dict(r) for r in con.execute(sql + " ORDER BY s.start_at DESC", args).fetchall()
    ]
    for v in visits:
        v["services"] = [
            f"{p['name']} ({p['status']})"
            + (f": {p['result_text']}" if p["result_text"] else "")
            for p in con.execute(
                "SELECT st.name, p.status, er.result_text FROM prescriptions p JOIN service_types st ON st.id = p.service_type_id "
                "LEFT JOIN examination_results er ON er.prescription_id = p.id WHERE p.appointment_id = ? ORDER BY p.id",
                (v["id"],),
            )
        ]
    return visits


@bp.route("/my")
@roles_required(PATIENT)
def my():
    """S07: мои данные, мои записи (статус, напоминание), история обращений. Только свои данные."""
    con, patient, now = get_db(), own_patient(), booking.now_dt()
    rows = con.execute(
        f"SELECT a.id, a.status, s.start_at, {DOC} AS doctor, r.room_number AS room, "
        "(SELECT n.status FROM notifications n WHERE n.appointment_id = a.id ORDER BY n.id DESC LIMIT 1) AS reminder "
        "FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id JOIN doctors d ON d.id = s.doctor_id JOIN rooms r ON r.id = s.room_id "
        "WHERE a.patient_id = ? ORDER BY s.start_at DESC, a.id DESC",
        (patient["id"],),
    ).fetchall()
    appts = [
        dict(
            r,
            reminder=reminders.label(r["reminder"], r["status"], r["start_at"], now),
            can_change=r["status"] == "активна" and r["start_at"] > stamp(now),
        )
        for r in rows
    ]
    return render_template(
        "s07_my.html",
        p=patient,
        appts=appts,
        visits=history(con, patient["id"]),
        no_history=text("M36"),
    )


@bp.route("/my/<int:appt_id>/move")
@roles_required(PATIENT)
def move(appt_id):
    """Выбор нового интервала для переноса своей записи (тот же врач, ближайшие 14 дней); перенос выполняет changes.reschedule_view."""
    con, patient, now = get_db(), own_patient(), booking.now_dt()
    appt = con.execute(
        "SELECT a.id, a.status, a.patient_id, s.start_at, s.doctor_id FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id "
        "WHERE a.id = ? AND a.patient_id = ?",
        (appt_id, patient["id"]),
    ).fetchone() or abort(404)
    if appt["status"] != "активна":
        flash_msg("M19", статус=appt["status"])
        return redirect(auth.main_path(PATIENT))
    if appt["start_at"] <= stamp(now):
        flash_msg("M20")
        return redirect(auth.main_path(PATIENT))
    slots = con.execute(
        SLOT_SQL
        + "WHERE s.state = 'свободен' AND s.doctor_id = ? AND s.start_at > ? AND s.start_at < ? ORDER BY s.start_at LIMIT ?",
        (
            appt["doctor_id"],
            stamp(now),
            min(
                stamp(now + timedelta(days=MOVE_DAYS)),
                f"{booking.horizon_last(now.date()) + timedelta(days=1):%Y-%m-%d} 00:00:00",
            ),  # не дальше границы горизонта записи (месяц от сегодня)
            MOVE_LIMIT,
        ),
    ).fetchall()
    if not slots:
        flash_msg("M10")
    return render_template("s07_move.html", appt=appt, slots=slots)


# ---------- S08: выписка из карты ----------


@bp.route("/my/extract")
@roles_required(PATIENT)
def extract():
    """S08: выписка за период только с данными текущего пациента; факт выдачи пишется в журнал (процесс 2.6)."""
    con, patient = get_db(), own_patient()
    d_from, d_to = parse_date(request.args.get("date_from")), parse_date(
        request.args.get("date_to")
    )
    form = {
        "date_from": request.args.get("date_from", ""),
        "date_to": request.args.get("date_to", ""),
    }
    visits, done = [], "go" in request.args or any(form.values())
    if done and d_from and d_to and d_to < d_from:
        flash_msg("M06")
        done = False
    elif done:
        visits = history(con, patient["id"], d_from, d_to)
        log_op(
            g.user["id"],
            "операция",
            "выписка",
            "patients",
            patient["id"],
            f"Выдана выписка из карты {patient['card_number']} за период {d_from or 'начало'} - {d_to or 'конец'}, обращений: {len(visits)}",
            con,
        )
        if not visits:
            flash_msg("M36")
    return render_template(
        "s08_extract.html", p=patient, visits=visits, done=done, f=form
    )
