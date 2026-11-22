"""S02, S03, S05: поиск свободного времени, оформление записи, талон на приём."""

import calendar
import sqlite3
from datetime import date, datetime, timedelta

from flask import Blueprint, abort, g, redirect, render_template, request, url_for

import auth
from auth import DOCTOR, PATIENT, REGISTRAR, roles_required
from db import get_db, log_op, transaction
from messages import flash_msg

bp = Blueprint("booking", __name__, url_prefix="/booking")
BUSY = (
    "активна",
    "явился",
    "неявка",
    "состоялась",
)  # статусы, занимающие интервал (ux_appointments_busy_slot)
DOC = "d.last_name || ' ' || substr(d.first_name, 1, 1) || '.' || COALESCE(' ' || substr(d.middle_name, 1, 1) || '.', '')"
JOINS = (
    "JOIN doctors d ON d.id = s.doctor_id JOIN specialties sp ON sp.id = d.specialty_id "
    "JOIN rooms r ON r.id = s.room_id "
)
SLOT_SQL = (
    f"SELECT s.id, s.start_at, s.state, {DOC} AS doctor, sp.name AS specialty, r.room_number AS room FROM schedule_slots s "
    + JOINS
)
PAGE = 50


def now_dt():
    """Текущее время (в тестах подменяется)."""
    return datetime.now()


def stamp(moment):
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def horizon_last(day):
    """Последний день, на который можно записаться, если сегодня `day`: та же дата через календарный месяц
    (если в следующем месяце такого числа нет - его последний день: 31.01 -> 28.02). Сегодняшний день входит в горизонт,
    следующий за последним днём уже недоступен. Единая граница для поиска, записи и переноса; seed.sql считает её так же
    (блок «1.5» - seed_wd), совпадение закреплено тестом tests/test_horizon.py."""
    year, month = day.year + day.month // 12, day.month % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def beyond_horizon(start_at, now=None):
    """True, если интервал начинается позже последнего разрешённого дня горизонта записи."""
    return start_at[:10] > horizon_last((now or now_dt()).date()).isoformat()


def parse_date(value):
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime((value or "").strip(), fmt).date()
        except ValueError:
            pass
    return None


def int_arg(name):
    value = request.args.get(name, "")
    return int(value) if value.isdigit() else None


@bp.app_template_filter("rudate")
def rudate(value):
    return f"{value[8:10]}.{value[5:7]}.{value[:4]}"


@bp.app_template_filter("hhmm")
def hhmm(value):
    return value[11:16]


@bp.route("/search")
@roles_required(REGISTRAR, DOCTOR, PATIENT)
def search():
    """S02: свободные интервалы по специальности, врачу, отделению и периоду (до 50, по возрастанию)."""
    db, today = get_db(), now_dt().date()
    last = horizon_last(today)
    d_from = parse_date(request.args.get("date_from")) or today
    d_to = parse_date(request.args.get("date_to")) or last  # по умолчанию - до конца горизонта записи
    slots = []
    if d_to < d_from:
        flash_msg("M06")
    elif d_from > last:
        flash_msg("M51", дата=rudate(last.isoformat()))
    else:
        if d_to > last:  # запись дальше границы горизонта невозможна: период обрезается по ней
            d_to = last
            flash_msg("M51", дата=rudate(last.isoformat()))
        sql = (
            SLOT_SQL
            + "WHERE s.state = 'свободен' AND s.start_at > ? AND s.start_at >= ? AND s.start_at < ?"
        )
        args = [
            stamp(now_dt()),
            d_from.isoformat(),
            (d_to + timedelta(days=1)).isoformat(),
        ]
        for column, name in (
            ("d.specialty_id", "specialty_id"),
            ("d.id", "doctor_id"),
            ("d.department_id", "department_id"),
        ):
            if int_arg(name) is not None:
                sql, args = sql + f" AND {column} = ?", args + [int_arg(name)]
        slots = db.execute(
            sql + " ORDER BY s.start_at, d.last_name LIMIT ?", args + [PAGE]
        ).fetchall()
        if not slots:
            flash_msg("M10")
    form = {
        k: request.args.get(k, "")
        for k in ("specialty_id", "doctor_id", "department_id")
    }
    form.update(date_from=d_from.isoformat(), date_to=d_to.isoformat())
    return render_template(
        "s02_search.html",
        slots=slots,
        f=form,
        can_book=g.user["role"] != DOCTOR,
        specialties=db.execute(
            "SELECT id, name FROM specialties ORDER BY name"
        ).fetchall(),
        departments=db.execute(
            "SELECT id, name FROM departments ORDER BY name"
        ).fetchall(),
        doctors=db.execute(
            f"SELECT d.id, {DOC} AS name FROM doctors d ORDER BY d.last_name"
        ).fetchall(),
    )


def book(slot_id, patient):
    """Одна транзакция: повторная проверка занятости, запись «активна», интервал «занят», журнал.
    Возвращает (id записи, None) или (None, код сообщения)."""
    try:
        with transaction() as con:
            slot = con.execute(
                "SELECT start_at, state FROM schedule_slots WHERE id = ?", (slot_id,)
            ).fetchone()
            if slot["start_at"] <= stamp(now_dt()):
                return None, "M11"
            if beyond_horizon(slot["start_at"]):
                return None, "M51"
            busy = con.execute(
                "SELECT 1 FROM appointments WHERE slot_id = ? AND status IN (?, ?, ?, ?)",
                (slot_id, *BUSY),
            ).fetchone()
            if slot["state"] != "свободен" or busy:
                return None, "M12"
            appt_id = con.execute(
                "INSERT INTO appointments (patient_id, slot_id, created_by_user_id, created_at, status) VALUES (?, ?, ?, ?, 'активна')",
                (patient["id"], slot_id, g.user["id"], stamp(now_dt())),
            ).lastrowid
            con.execute(
                "UPDATE schedule_slots SET state = 'занят' WHERE id = ?", (slot_id,)
            )
            log_op(
                g.user["id"],
                "операция",
                "запись",
                "appointments",
                appt_id,
                f"Оформлена запись на приём (интервал {slot_id}, карта {patient['card_number']})",
                con,
            )
            return appt_id, None
    except (
        sqlite3.IntegrityError
    ):  # частичный уникальный индекс: интервал уже занят параллельной записью
        return None, "M12"


@bp.route("/new/<int:slot_id>", methods=["GET", "POST"])
@roles_required(REGISTRAR, PATIENT)
def new(slot_id):
    """S03: подтверждение записи. Регистратор вводит номер карты, пациент записывает только себя."""
    db = get_db()
    slot = db.execute(SLOT_SQL + "WHERE s.id = ?", (slot_id,)).fetchone() or abort(404)
    own = g.user["role"] == PATIENT
    patient = (
        db.execute(
            "SELECT * FROM patients WHERE user_id = ?", (g.user["id"],)
        ).fetchone()
        if own
        else None
    )
    if own and patient is None:
        abort(404)
    problem = (
        "M11"
        if slot["start_at"] <= stamp(now_dt())
        else (
            "M51"
            if beyond_horizon(slot["start_at"])
            else "M12" if slot["state"] != "свободен" else None
        )
    )
    last = rudate(horizon_last(now_dt().date()).isoformat())
    if problem:
        flash_msg(problem, дата=last)
    elif request.method == "POST":
        card = request.form.get("card_number", "").strip()
        if not own:
            patient = (
                db.execute(
                    "SELECT * FROM patients WHERE card_number = ?", (card,)
                ).fetchone()
                if card
                else None
            )
            if not card:
                flash_msg("M05", поля="Номер карты пациента")
            elif patient is None:
                flash_msg("M13", номер=card)
        if patient is not None:
            appt_id, problem = book(slot_id, patient)
            if appt_id:
                flash_msg(
                    "M14",
                    дата=rudate(slot["start_at"]),
                    время=hhmm(slot["start_at"]),
                    врач=slot["doctor"],
                    кабинет=slot["room"],
                )
                return redirect(url_for("booking.ticket", appt_id=appt_id))
            flash_msg(problem, дата=last)
    return render_template(
        "s03_confirm.html",
        slot=slot,
        patient=patient,
        own=own,
        problem=problem,
        card=request.form.get("card_number", ""),
    )


@bp.route("/<int:appt_id>/ticket")
@roles_required(REGISTRAR, PATIENT)
def ticket(appt_id):
    """S05: талон на приём (печать); пациент видит только свои записи, чужая даёт 404."""
    sql = (
        f"SELECT a.id, a.status, p.card_number, p.last_name || ' ' || p.first_name || COALESCE(' ' || p.middle_name, '') AS patient, "
        f"s.start_at, {DOC} AS doctor, sp.name AS specialty, r.room_number AS room "
        "FROM appointments a JOIN patients p ON p.id = a.patient_id JOIN schedule_slots s ON s.id = a.slot_id "
        + JOINS
        + "WHERE a.id = ?"
    )
    args = [appt_id]
    if g.user["role"] == PATIENT:
        sql, args = sql + " AND p.user_id = ?", args + [g.user["id"]]
    row = get_db().execute(sql, args).fetchone() or abort(404)
    return render_template(
        "s05_ticket.html", t=row, back=auth.main_path(g.user["role"])
    )
