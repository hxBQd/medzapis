"""Процессы 1.3 и 1.4: перенос и отмена записи (с подтверждением), отметка явки или неявки; журнал операций."""

import sqlite3

from flask import Blueprint, abort, g, redirect, render_template, request, url_for

import auth
from auth import DOCTOR, PATIENT, REGISTRAR, roles_required
from blueprints import booking
from blueprints.booking import BUSY, DOC, hhmm, rudate, stamp
from db import get_db, log_op, transaction
from messages import flash_msg, text

bp = Blueprint("changes", __name__, url_prefix="/booking")
REASON_MAX = 200
ATTENDANCE = {"present": "явился", "absent": "неявка"}
APPT_SQL = (
    f"SELECT a.id, a.status, a.patient_id, a.slot_id, s.start_at, s.doctor_id, {DOC} AS doctor, "
    "p.user_id AS patient_user_id, d.user_id AS doctor_user_id "
    "FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id JOIN doctors d ON d.id = s.doctor_id "
    "JOIN patients p ON p.id = a.patient_id WHERE a.id = ?"
)


def load(con, appt_id, attendance=False):
    """Запись с интервалом; чужая запись пациента даёт 404, чужая запись врача при отметке явки - M28."""
    row = con.execute(APPT_SQL, (appt_id,)).fetchone() or abort(404)
    if g.user["role"] == PATIENT and row["patient_user_id"] != g.user["id"]:
        abort(404)
    if (
        g.user["role"] == DOCTOR
        and attendance
        and row["doctor_user_id"] != g.user["id"]
    ):
        return row, "M28"
    return row, None


def free_slot(con, slot_id):
    """Интервал снова свободен (только если он был занят; «недоступен» не трогаем)."""
    con.execute(
        "UPDATE schedule_slots SET state = 'свободен' WHERE id = ? AND state = 'занят'",
        (slot_id,),
    )


def cancel(appt_id):
    """Отмена: статус «отменена», интервал «свободен», журнал - одна транзакция. -> (None, код ошибки) или (True, None)."""
    with transaction() as con:
        appt, problem = load(con, appt_id)
        problem = problem or (
            "M19"
            if appt["status"] != "активна"
            else "M20" if appt["start_at"] <= stamp(booking.now_dt()) else None
        )
        if problem:
            return None, (problem, {"статус": appt["status"]})
        con.execute(
            "UPDATE appointments SET status = 'отменена' WHERE id = ?", (appt_id,)
        )
        free_slot(con, appt["slot_id"])
        log_op(
            g.user["id"],
            "операция",
            "отмена",
            "appointments",
            appt_id,
            f"Запись отменена (интервал {appt['slot_id']} освобождён)",
            con,
        )
    return True, None


def reschedule(appt_id, new_slot_id, reason):
    """Перенос: новый интервал занят, прежний свободен, прежняя запись «перенесена», новая «активна», причина в журнале.
    -> (id новой записи, None) или (None, (код, подстановки))."""
    try:
        with transaction() as con:
            appt, problem = load(con, appt_id)
            new = con.execute(
                "SELECT id, start_at, state FROM schedule_slots WHERE id = ?",
                (new_slot_id,),
            ).fetchone() or abort(404)
            now = stamp(booking.now_dt())
            if problem is None and appt["status"] != "активна":
                problem = "M19"
            elif problem is None and appt["start_at"] <= now:
                problem = "M20"
            elif problem is None and new["start_at"] <= now:
                problem = "M11"
            elif problem is None and booking.beyond_horizon(new["start_at"]):
                problem = "M51"
            elif problem is None and (
                new["id"] == appt["slot_id"]
                or new["state"] != "свободен"
                or con.execute(
                    "SELECT 1 FROM appointments WHERE slot_id = ? AND status IN (?, ?, ?, ?)",
                    (new["id"], *BUSY),
                ).fetchone()
            ):
                problem = "M12"
            if problem:
                last = rudate(booking.horizon_last(booking.now_dt().date()).isoformat())
                return None, (problem, {"статус": appt["status"], "дата": last})
            con.execute(
                "UPDATE appointments SET status = 'перенесена', change_reason = ? WHERE id = ?",
                (reason or None, appt_id),
            )
            free_slot(con, appt["slot_id"])
            new_id = con.execute(
                "INSERT INTO appointments (patient_id, slot_id, created_by_user_id, created_at, status) VALUES (?, ?, ?, ?, 'активна')",
                (appt["patient_id"], new["id"], g.user["id"], now),
            ).lastrowid
            con.execute(
                "UPDATE schedule_slots SET state = 'занят' WHERE id = ?", (new["id"],)
            )
            log_op(
                g.user["id"],
                "операция",
                "перенос",
                "appointments",
                new_id,
                f"Запись {appt_id} перенесена: интервал {appt['slot_id']} -> {new['id']}, новая запись {new_id}"
                + (f". Причина: {reason}" if reason else ""),
                con,
            )
            return new_id, None
    except (
        sqlite3.IntegrityError
    ):  # параллельная запись заняла интервал (частичный уникальный индекс)
        return None, ("M12", {})


def mark(appt_id, present):
    """Явка или неявка в день приёма: «явился» / «неявка»; интервал остаётся занятым."""
    status = ATTENDANCE["present" if present else "absent"]
    with transaction() as con:
        appt, problem = load(con, appt_id, attendance=True)
        problem = problem or (
            "M19"
            if appt["status"] != "активна"
            else (
                "M21" if appt["start_at"][:10] != stamp(booking.now_dt())[:10] else None
            )
        )
        if problem:
            return None, (problem, {"статус": appt["status"]})
        con.execute(
            "UPDATE appointments SET status = ?, attendance_marked_at = ? WHERE id = ?",
            (status, stamp(booking.now_dt()), appt_id),
        )
        log_op(
            g.user["id"],
            "операция",
            "явка",
            "appointments",
            appt_id,
            f"Отметка по записи {appt_id}: {status}",
            con,
        )
    return status, None


def back():
    return redirect(auth.main_path(g.user["role"]))


def fail(error):
    code, kw = error
    flash_msg(code, **kw)
    return back()


@bp.route("/<int:appt_id>/cancel", methods=["POST"])
@roles_required(REGISTRAR, PATIENT)
def cancel_view(appt_id):
    """Без confirm=yes - блок подтверждения (M15), с confirm=yes - отмена (M16)."""
    appt, _ = load(get_db(), appt_id)
    if request.form.get("confirm") != "yes":
        if appt["status"] != "активна":
            return fail(("M19", {"статус": appt["status"]}))
        flash_msg(
            "M15",
            дата=rudate(appt["start_at"]),
            время=hhmm(appt["start_at"]),
            врач=appt["doctor"],
        )
        return render_template(
            "change_confirm.html",
            action=url_for("changes.cancel_view", appt_id=appt_id),
            yes="Да, отменить запись",
            fields={},
        )
    done, error = cancel(appt_id)
    if error:
        return fail(error)
    flash_msg("M16")
    return back()


@bp.route("/<int:appt_id>/reschedule", methods=["POST"])
@roles_required(REGISTRAR, PATIENT)
def reschedule_view(appt_id):
    """Поля: slot_id (новый интервал), reason (необязательно), confirm=yes. Без confirm - вопрос M17, с ним - перенос (M18)."""
    slot_id = request.form.get("slot_id", "")
    new = (
        get_db()
        .execute("SELECT start_at FROM schedule_slots WHERE id = ?", (slot_id,))
        .fetchone()
        if slot_id.isdigit()
        else None
    )
    appt, _ = load(get_db(), appt_id)
    if new is None:
        flash_msg("M05", поля="Новый интервал")
        return back()
    reason = request.form.get("reason", "").strip()[:REASON_MAX]
    if request.form.get("confirm") != "yes":
        if appt["status"] != "активна":
            return fail(("M19", {"статус": appt["status"]}))
        flash_msg(
            "M17",
            **{
                "старое время": f"{rudate(appt['start_at'])} {hhmm(appt['start_at'])}",
                "новое время": f"{rudate(new['start_at'])} {hhmm(new['start_at'])}",
            },
        )
        return render_template(
            "change_confirm.html",
            action=url_for("changes.reschedule_view", appt_id=appt_id),
            yes="Подтвердить перенос",
            fields={"slot_id": slot_id, "reason": reason},
        )
    new_id, error = reschedule(appt_id, int(slot_id), reason)
    if error:
        return fail(error)
    flash_msg("M18", дата=rudate(new["start_at"]), время=hhmm(new["start_at"]))
    return back()


@bp.route("/<int:appt_id>/attendance", methods=["POST"])
@roles_required(REGISTRAR, DOCTOR)
def attendance(appt_id):
    """Поле result: present (пришёл) или absent (не пришёл). Подтверждение не требуется (S04: кнопки в строке)."""
    if request.form.get("result") not in ATTENDANCE:
        flash_msg("M05", поля="Явка")
        return back()
    status, error = mark(appt_id, request.form["result"] == "present")
    if error:
        return fail(error)
    flash_msg("M22", статус=status)
    return back()
