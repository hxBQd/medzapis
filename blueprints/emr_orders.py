"""S11 (процесс 2.5): назначения обследований, внесение результатов, отмена назначения сменой статуса."""

from datetime import date

from flask import Blueprint, abort, g, redirect, request, url_for

from auth import DOCTOR, roles_required
from blueprints.emr import OPEN, _doctor, _error
from db import get_db, log_op, transaction
from messages import flash_msg

bp = Blueprint("emr_orders", __name__, url_prefix="/emr")


def load_orders(con, aid):
    """Виды услуг для списка и назначения приёма с результатами (для блока назначений на S11)."""
    services = con.execute(
        "SELECT id, name, category FROM service_types ORDER BY category, name"
    ).fetchall()
    rx = con.execute(
        "SELECT pr.id, pr.status, pr.prescribed_at, pr.comment, st.name, er.result_date, er.result_text"
        " FROM prescriptions pr JOIN service_types st ON st.id = pr.service_type_id"
        " LEFT JOIN examination_results er ON er.prescription_id = pr.id WHERE pr.appointment_id = ? ORDER BY pr.id",
        (aid,),
    ).fetchall()
    return services, rx


def _back(aid, code, **kw):
    flash_msg(code, **kw)
    return redirect(url_for("emr.visit", aid=aid))


def _own_appointment(aid):
    """(запись, None), если приём этого врача и по нему можно работать; иначе (None, страница отказа)."""
    doc = _doctor()
    ap = get_db().execute(
        "SELECT a.id, a.status, s.doctor_id FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id"
        " WHERE a.id = ?",
        (aid,),
    ).fetchone() or abort(404)
    if ap["doctor_id"] != doc["id"]:
        return None, _error("M28", 403, "Запись на приём назначена другому врачу")
    if ap["status"] in ("отменена", "перенесена"):
        return None, _error("M29", 409)
    if ap["status"] not in OPEN:
        return None, _error("M19", 409, статус=ap["status"])
    return ap, None


def _prescription(rid):
    """(назначение, None) или (None, страница отказа): назначение должно относиться к приёму этого врача."""
    pr = get_db().execute(
        "SELECT id, appointment_id, status FROM prescriptions WHERE id = ?", (rid,)
    ).fetchone() or abort(404)
    ap, err = _own_appointment(pr["appointment_id"])
    return (pr, None) if ap else (None, err)


@bp.route("/appointment/<int:aid>/rx", methods=["POST"])
@roles_required(DOCTOR)
def add_rx(aid):
    ap, err = _own_appointment(aid)
    if err:
        return err
    sid = request.form.get("service_type_id", "")
    st = (
        get_db()
        .execute("SELECT id, name FROM service_types WHERE id = ?", (sid,))
        .fetchone()
        if sid.isdigit()
        else None
    )
    if st is None:
        return _back(aid, "M05", поля="Вид услуги")
    with transaction() as c:
        rid = c.execute(
            "INSERT INTO prescriptions (appointment_id, service_type_id, prescribed_at, comment, status)"
            " VALUES (?, ?, datetime('now', 'localtime'), ?, 'назначено')",
            (aid, st["id"], request.form.get("comment", "").strip() or None),
        ).lastrowid
        log_op(
            g.user["id"],
            "операция",
            "создание",
            "prescriptions",
            rid,
            f"Создано назначение: {st['name']}",
            c,
        )
    return _back(aid, "M33")


@bp.route("/rx/<int:rid>/result", methods=["POST"])
@roles_required(DOCTOR)
def add_result(rid):
    pr, err = _prescription(rid)
    if err:
        return err
    aid, day, body = (
        pr["appointment_id"],
        request.form.get("result_date", "").strip(),
        request.form.get("result_text", "").strip(),
    )
    if pr["status"] != "назначено":
        return _back(aid, "M35")
    try:
        date.fromisoformat(day)
        day_ok = True
    except ValueError:
        day_ok = False
    bad = [
        n
        for n, ok in (("Дата результата", day_ok), ("Текст результата", bool(body)))
        if not ok
    ]
    if bad:
        return _back(aid, "M05", поля=", ".join(bad))
    with transaction() as c:  # статус меняется условным UPDATE: повторная отправка не создаст второй результат
        done = c.execute(
            "UPDATE prescriptions SET status = 'выполнено' WHERE id = ? AND status = 'назначено'",
            (rid,),
        ).rowcount
        if done:
            eid = c.execute(
                "INSERT INTO examination_results (prescription_id, result_date, result_text) VALUES (?, ?, ?)",
                (rid, day, body),
            ).lastrowid
            log_op(
                g.user["id"],
                "операция",
                "создание",
                "examination_results",
                eid,
                f"Внесён результат по назначению {rid}",
                c,
            )
            log_op(
                g.user["id"],
                "операция",
                "статус",
                "prescriptions",
                rid,
                "Статус назначения: выполнено",
                c,
            )
    return _back(aid, "M34" if done else "M35")


@bp.route("/rx/<int:rid>/cancel", methods=["POST"])
@roles_required(DOCTOR)
def cancel_rx(rid):
    pr, err = _prescription(rid)
    if err:
        return err
    with transaction() as c:  # физического удаления нет: только статус «отменено», и только у «назначено»
        done = c.execute(
            "UPDATE prescriptions SET status = 'отменено' WHERE id = ? AND status = 'назначено'",
            (rid,),
        ).rowcount
        if done:
            log_op(
                g.user["id"],
                "операция",
                "статус",
                "prescriptions",
                rid,
                "Статус назначения: отменено",
                c,
            )
    return (
        _back(pr["appointment_id"], "M42")
        if done
        else _back(pr["appointment_id"], "M19", статус=pr["status"])
    )
