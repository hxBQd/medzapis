"""S18: журнал операций, событий и ошибок; состояние системы (БД, шлюз уведомлений, очередь). Рассылку напоминаний (M50) ведёт модуль напоминаний."""

import os
import sqlite3
from datetime import date, timedelta

from flask import Blueprint, current_app, g, redirect, render_template, request, url_for

from auth import ADMIN, roles_required
from db import get_db, log_op, transaction
from messages import flash_msg

bp = Blueprint("system", __name__)
KINDS = ("операция", "событие", "ошибка")
LIMIT = 500


def parse_date(value):
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


@bp.route("/admin/log")
@roles_required(ADMIN)
def log():
    con, bad = get_db(), []
    q = {
        k: request.args.get(k, "").strip()
        for k in ("date_from", "date_to", "kind", "user")
    }
    d_from, d_to = parse_date(q["date_from"]), parse_date(q["date_to"])
    where, args = [], []
    for key, label, d in (
        ("date_from", "Дата с", d_from),
        ("date_to", "Дата по", d_to),
    ):
        if q[key] and d is None:
            bad.append(label)
    if q["kind"] and q["kind"] not in KINDS:
        bad.append("Вид")
    if q["user"] and not q["user"].isdigit():
        bad.append("Пользователь")
    if bad:
        flash_msg("M05", поля=", ".join(bad))
    elif d_from and d_to and d_to < d_from:
        flash_msg("M06")
    else:
        if d_from:
            where.append("l.logged_at >= ?"), args.append(
                f"{d_from.isoformat()} 00:00:00"
            )
        if d_to:
            where.append("l.logged_at < ?"), args.append(
                f"{(d_to + timedelta(days=1)).isoformat()} 00:00:00"
            )
        if q["kind"]:
            where.append("l.event_kind = ?"), args.append(q["kind"])
        if q["user"]:
            where.append("l.user_id = ?"), args.append(int(q["user"]))
    cond = (" WHERE " + " AND ".join(where)) if where else ""
    total = con.execute(
        "SELECT count(*) FROM operation_logs l" + cond, args
    ).fetchone()[0]
    rows = con.execute(
        "SELECT l.*, u.login FROM operation_logs l LEFT JOIN users u ON u.id = l.user_id"
        + cond
        + " ORDER BY l.logged_at DESC, l.id DESC LIMIT ?",
        [*args, LIMIT],
    ).fetchall()
    users = con.execute("SELECT id, login FROM users ORDER BY login").fetchall()
    return render_template(
        "s18_log.html",
        rows=rows,
        total=total,
        shown=len(rows),
        q=q,
        kinds=KINDS,
        users=users,
    )


def gateway_up():
    """Имитация шлюза (N1): режим из config GATEWAY_MODE или переменной окружения MEDZAPIS_GATEWAY; «down» - шлюз недоступен."""
    mode = current_app.config.get("GATEWAY_MODE") or os.environ.get(
        "MEDZAPIS_GATEWAY", "ok"
    )
    return mode != "down"


def check_db(con):
    """(доступна ли база, пояснение): простой запрос и PRAGMA quick_check."""
    try:
        con.execute("SELECT 1").fetchone()
        result = con.execute("PRAGMA quick_check").fetchone()[0]
        return (
            (True, "доступна")
            if result == "ok"
            else (False, "повреждена: " + str(result))
        )
    except sqlite3.Error as exc:
        return False, f"недоступна ({exc})"


def collect():
    """Состояние системы одним словарём; сбой отдельной проверки не роняет страницу."""
    con = get_db()
    ok, detail = check_db(con)
    queue, errors = None, []
    if ok:
        try:
            queue = dict(
                con.execute(
                    "SELECT status, count(*) FROM notifications GROUP BY status"
                ).fetchall()
            )
            errors = con.execute(
                "SELECT l.*, u.login FROM operation_logs l LEFT JOIN users u ON u.id = l.user_id"
                " WHERE l.event_kind = 'ошибка' ORDER BY l.logged_at DESC, l.id DESC LIMIT 10"
            ).fetchall()
        except sqlite3.Error as exc:
            ok, detail = False, f"недоступна ({exc})"
    try:
        size = os.path.getsize(current_app.config["DATABASE"])
    except OSError:
        size = None
    return {
        "db_ok": ok,
        "db_detail": detail,
        "gateway_ok": gateway_up(),
        "queue": queue,
        "errors": errors,
        "size_kb": None if size is None else round(size / 1024, 1),
    }


@bp.route("/admin/state")
@roles_required(ADMIN)
def state():
    st = collect()
    if not st["db_ok"]:
        flash_msg("M09")
    if not st["gateway_ok"]:
        flash_msg("M49")
    return render_template("s18_state.html", st=st)


@bp.route("/admin/state/check", methods=["POST"])
@roles_required(ADMIN)
def state_check():
    """«Проверить состояние»: повторная проверка с записью в журнал (событие; при сбое шлюза - ещё и ошибка)."""
    st = collect()
    with transaction() as con:
        log_op(
            g.user["id"],
            "событие",
            "проверка состояния",
            None,
            None,
            f"Проверка состояния: база {st['db_detail']}, шлюз {'доступен' if st['gateway_ok'] else 'недоступен'}",
            con,
        )
        if not st["gateway_ok"]:
            log_op(
                g.user["id"],
                "ошибка",
                "шлюз",
                "notifications",
                None,
                "Шлюз уведомлений недоступен",
                con,
            )
    return redirect(url_for("system.state"))
