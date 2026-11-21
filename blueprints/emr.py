"""S09-S11: список записанных пациентов врача, карта пациента, приём с версиями записи (процессы 2.2-2.4)."""

from datetime import date, datetime

from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from auth import DOCTOR, roles_required
from blueprints import booking
from db import get_db, log_op, transaction
from messages import MESSAGES, flash_msg, text

bp = Blueprint("emr", __name__, url_prefix="/emr")
OPEN = (
    "активна",
    "явился",
    "состоялась",
)  # статусы записи, при которых врач видит карту и ведёт приём
FIO = "p.last_name || ' ' || p.first_name || COALESCE(' ' || p.middle_name, '')"
FIELDS = (
    ("complaints", "жалобы"),
    ("diagnosis_id", "диагноз"),
    ("recommendations", "рекомендации"),
)


def init_app(app):
    """Подключает маршруты назначений и результатов (blueprints/emr_orders.py)."""
    from blueprints import emr_orders

    app.register_blueprint(emr_orders.bp)


def _doctor():
    row = (
        get_db()
        .execute("SELECT id FROM doctors WHERE user_id = ?", (g.user["id"],))
        .fetchone()
    )
    return row or abort(403)


def _error(code, status, log=None, **kw):
    """Страница отказа с текстом сообщения; log - причина для строки «ошибка» в журнале."""
    if log:
        log_op(
            g.user["id"],
            "ошибка",
            "доступ",
            None,
            None,
            f"{log}: {request.method} {request.path}",
        )
    return (
        render_template("error.html", kind=MESSAGES[code][0], message=text(code, **kw)),
        status,
    )


@bp.route("/today")
@roles_required(DOCTOR)
def today():
    """S09 (процесс 2.2): записи врача на дату со статусами «активна» и «явился», по времени."""
    doc, day = _doctor(), request.args.get("date") or booking.now_dt().date().isoformat()
    try:
        date.fromisoformat(day)
    except ValueError:
        flash_msg("M05", поля="Дата")
        day = booking.now_dt().date().isoformat()
    rows = (
        get_db()
        .execute(
            f"SELECT a.id, a.status, substr(s.start_at, 12, 5) AS time, p.id AS pid, p.card_number, {FIO} AS fio"
            " FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id JOIN patients p ON p.id = a.patient_id"
            " WHERE s.doctor_id = ? AND date(s.start_at) = ? AND a.status IN ('активна', 'явился') ORDER BY s.start_at",
            (doc["id"], day),
        )
        .fetchall()
    )
    return render_template("s09_emr_list.html", rows=rows, day=day)


@bp.route("/patient/<int:pid>")
@roles_required(DOCTOR)
def patient_card(pid):
    """S10 (процесс 2.3): карта только пациента, записанного к этому врачу; версии по кнопке."""
    doc, con = _doctor(), get_db()
    own = con.execute(
        "SELECT a.id, a.status FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id WHERE a.patient_id = ?"
        " AND s.doctor_id = ? AND a.status IN ('активна', 'явился', 'состоялась') ORDER BY s.start_at",
        (pid, doc["id"]),
    ).fetchall()
    # «Открыть приём»: ближайшая невыполненная запись, иначе последняя состоявшаяся
    mine = next(
        (r for r in own if r["status"] != "состоялась"), own[-1] if own else None
    )
    if mine is None:
        return _error("M27", 403, "Отказано в доступе к карте")
    pat = con.execute("SELECT * FROM patients WHERE id = ?", (pid,)).fetchone()
    show_all = request.args.get("versions") == "1"
    visits = []
    for a in con.execute(
        "SELECT a.id, a.status, s.start_at, d.last_name || ' ' || substr(d.first_name, 1, 1) || '.' AS doctor"
        " FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id JOIN doctors d ON d.id = s.doctor_id"
        " WHERE a.patient_id = ? AND a.status IN ('активна', 'явился', 'состоялась') ORDER BY s.start_at DESC",
        (pid,),
    ).fetchall():
        recs = con.execute(
            "SELECT m.version_no, m.complaints, m.recommendations, d.code, d.name FROM medical_records m"
            " LEFT JOIN diagnoses d ON d.id = m.diagnosis_id WHERE m.appointment_id = ? ORDER BY m.version_no DESC",
            (a["id"],),
        ).fetchall()
        rx = con.execute(
            "SELECT st.name, pr.status, pr.comment, er.result_text FROM prescriptions pr"
            " JOIN service_types st ON st.id = pr.service_type_id"
            " LEFT JOIN examination_results er ON er.prescription_id = pr.id WHERE pr.appointment_id = ?"
            " ORDER BY pr.id",
            (a["id"],),
        ).fetchall()
        visits.append(
            {"a": a, "recs": recs if show_all else recs[:1], "n": len(recs), "rx": rx}
        )
    if not any(v["n"] for v in visits):
        flash_msg("M36")
    log_op(
        g.user["id"],
        "событие",
        "просмотр карты",
        "patients",
        pid,
        "Открыта карта пациента",
    )
    return render_template(
        "s10_card.html", pat=pat, visits=visits, show_all=show_all, appt_id=mine["id"]
    )


@bp.route("/appointment/<int:aid>", methods=["GET", "POST"])
@roles_required(DOCTOR)
def visit(aid):
    """S11 (процесс 2.4): запись по итогам приёма; повторное сохранение - новая версия."""
    doc, con = _doctor(), get_db()
    ap = con.execute(
        f"SELECT a.id, a.status, s.doctor_id, s.start_at, p.card_number, {FIO} AS fio FROM appointments a"
        " JOIN schedule_slots s ON s.id = a.slot_id JOIN patients p ON p.id = a.patient_id WHERE a.id = ?",
        (aid,),
    ).fetchone() or abort(404)
    if ap["doctor_id"] != doc["id"]:
        return _error("M28", 403, "Запись на приём назначена другому врачу")
    if ap["status"] in ("отменена", "перенесена"):
        return _error("M29", 409)
    if ap["status"] not in OPEN:
        return _error("M19", 409, статус=ap["status"])
    cur = con.execute(
        "SELECT m.*, d.code, d.name FROM medical_records m LEFT JOIN diagnoses d ON d.id = m.diagnosis_id"
        " WHERE m.appointment_id = ? ORDER BY m.version_no DESC LIMIT 1",
        (aid,),
    ).fetchone()
    form = (
        {
            "complaints": cur["complaints"] or "",
            "diagnosis": cur["code"] or "",
            "recommendations": cur["recommendations"] or "",
        }
        if cur
        else dict.fromkeys(("complaints", "diagnosis", "recommendations"), "")
    )

    def render(status=200, confirm=False):
        dxs = con.execute(
            "SELECT code, name, level FROM diagnoses ORDER BY code"
        ).fetchall()
        when = datetime.fromisoformat(ap["start_at"]).strftime("%d.%m.%Y %H:%M")
        from blueprints.emr_orders import (
            load_orders,
        )  # здесь, чтобы модули не импортировали друг друга при загрузке

        services, rx = load_orders(con, aid)
        return (
            render_template(
                "s11_visit.html",
                ap=ap,
                when=when,
                version=cur["version_no"] if cur else None,
                form=form,
                dxs=dxs,
                confirm=confirm,
                services=services,
                rx=rx,
                today=booking.now_dt().date().isoformat(),
            ),
            status,
        )

    if request.method == "GET":
        return render()
    form = {k: request.form.get(k, "").strip() for k in form}
    missing = [
        n
        for k, n in (("complaints", "Жалобы"), ("diagnosis", "Диагноз"))
        if not form[k]
    ]
    if missing:
        flash_msg("M05", поля=", ".join(missing))
        return render(400)
    dx = con.execute(
        "SELECT * FROM diagnoses WHERE code = ? COLLATE NOCASE OR name = ?",
        (form["diagnosis"], form["diagnosis"]),
    ).fetchone()
    if dx is None or dx["level"] != "код":
        flash_msg("M30")
        return render(400)
    old = (
        (cur["complaints"] or "", cur["diagnosis_id"], cur["recommendations"] or "")
        if cur
        else None
    )
    new = (form["complaints"], dx["id"], form["recommendations"])
    if old == new:  # ничего не изменилось: версия не создаётся
        flash_msg("M32", номер=cur["version_no"])
        return redirect(url_for("emr.visit", aid=aid))
    if (
        cur
        and cur["diagnosis_id"] not in (None, dx["id"])
        and request.form.get("confirm") != "1"
    ):
        flash_msg(
            "M31",
            прежний=f"{cur['code']} {cur['name']}",
            новый=f"{dx['code']} {dx['name']}",
        )
        return render(confirm=True)
    uid = g.user["id"]
    with transaction() as c:
        n = (
            c.execute(
                "SELECT max(version_no) FROM medical_records WHERE appointment_id = ?",
                (aid,),
            ).fetchone()[0]
            or 0
        ) + 1
        rid = c.execute(
            "INSERT INTO medical_records (appointment_id, version_no, complaints, diagnosis_id, recommendations,"
            " author_user_id, created_at) VALUES (?, ?, ?, ?, ?, ?, datetime('now', 'localtime'))",
            (aid, n, new[0], new[1], new[2] or None, uid),
        ).lastrowid
        changed = ", ".join(
            lbl for (_, lbl), o, v in zip(FIELDS, old or (None,) * 3, new) if o != v
        )
        log_op(
            uid,
            "операция",
            "создание" if n == 1 else "исправление",
            "medical_records",
            rid,
            (
                "Создана запись медицинской карты"
                if n == 1
                else f"Исправление записи: создана версия {n}, изменено: {changed}"
            ),
            c,
        )
        if ap["status"] != "состоялась":
            c.execute(
                "UPDATE appointments SET status = 'состоялась',"
                " attendance_marked_at = COALESCE(attendance_marked_at, datetime('now', 'localtime')) WHERE id = ?",
                (aid,),
            )
            log_op(
                uid,
                "операция",
                "статус",
                "appointments",
                aid,
                "Статус записи: состоялась",
                c,
            )
    flash_msg("M32", номер=n)
    return redirect(url_for("emr.visit", aid=aid))
