"""S04: записи на приём за день (регистратор) и запуск рассылки напоминаний на S18 (F06)."""

from flask import Blueprint, redirect, render_template, request, url_for

import reminders
from auth import ADMIN, REGISTRAR, roles_required
from blueprints import booking
from blueprints.booking import DOC, parse_date
from db import get_db
from messages import flash_msg

bp = Blueprint("day", __name__)
STATUSES = ("активна", "перенесена", "отменена", "явился", "неявка", "состоялась")
SQL = (
    f"SELECT a.id, a.status, substr(s.start_at, 12, 5) AS time, p.card_number, "
    "p.last_name || ' ' || p.first_name || COALESCE(' ' || p.middle_name, '') AS patient, "
    f"{DOC} AS doctor, r.room_number AS room, "
    "(SELECT n.status FROM notifications n WHERE n.appointment_id = a.id ORDER BY n.id DESC LIMIT 1) AS reminder "
    "FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id JOIN doctors d ON d.id = s.doctor_id "
    "JOIN rooms r ON r.id = s.room_id JOIN patients p ON p.id = a.patient_id WHERE substr(s.start_at, 1, 10) = ?"
)


@bp.route("/booking/day")
@roles_required(REGISTRAR)
def day():
    con = get_db()
    d = parse_date(request.args.get("date")) or booking.now_dt().date()
    sql, args = SQL, [d.isoformat()]
    doc, status = request.args.get("doctor_id", ""), request.args.get("status", "")
    if doc.isdigit():
        sql, args = sql + " AND d.id = ?", args + [int(doc)]
    if status in STATUSES:
        sql, args = sql + " AND a.status = ?", args + [status]
    rows = con.execute(sql + " ORDER BY s.start_at, d.last_name", args).fetchall()
    doctors = con.execute(
        f"SELECT d.id, {DOC} AS name FROM doctors d ORDER BY d.last_name"
    ).fetchall()
    return render_template(
        "s04_appointments.html",
        rows=rows,
        doctors=doctors,
        statuses=STATUSES,
        f={"date": d.isoformat(), "doctor_id": doc, "status": status},
    )


@bp.route("/admin/reminders", methods=["POST"])
@roles_required(ADMIN)
def send_reminders():
    r = reminders.run(booking.now_dt())
    flash_msg("M50", n=r["delivered"], k=r["queued"], e=r["failed"])
    if r["failed"]:
        flash_msg("M49")
    return redirect(url_for("system.state"))
