"""S01: вход и выход, сеанс, блокировка, меню по ролям, декораторы доступа, страницы ошибок."""

import sqlite3
import time
from functools import wraps

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.exceptions import HTTPException, NotFound
from werkzeug.security import check_password_hash

from db import get_db, log_op, transaction
from messages import MESSAGES, flash_msg, text

ADMIN, REGISTRAR, DOCTOR, PATIENT = (
    "администратор системы",
    "регистратор",
    "врач",
    "пациент",
)
MAX_ATTEMPTS = 5
PUBLIC = {"auth.login", "auth.logout"}
MAIN = {
    PATIENT: "/my",
    REGISTRAR: "/booking/day",
    DOCTOR: "/emr/today",
    ADMIN: "/admin/log",
}
_SEARCH, _SCHED, _REPORTS = (
    ("Поиск времени", "/booking/search"),
    ("Расписание", "/schedule"),
    ("Отчёты", "/reports/visits"),
)
MENUS = {
    PATIENT: [
        ("Мои записи", "/my"),
        ("Записаться на приём", "/booking/search"),
        ("Выписка из карты", "/my/extract"),
    ],
    REGISTRAR: [
        ("Записи", "/booking/day"),
        ("Пациенты", "/patients"),
        _SEARCH,
        _SCHED,
        _REPORTS,
    ],
    DOCTOR: [("Мои пациенты", "/emr/today"), _SEARCH, _SCHED, _REPORTS],
    ADMIN: [
        ("Журнал и состояние", "/admin/log"),
        _SCHED,
        ("Врачи", "/schedule/doctors"),
        ("Справочники", "/admin/refs/specialties"),
        ("Пользователи", "/admin/users"),
        _REPORTS,
    ],
}
USER_SQL = """SELECT u.id, u.login, u.status, r.name AS role, COALESCE(u.full_name,
    (SELECT last_name || ' ' || first_name || COALESCE(' ' || middle_name, '') FROM doctors WHERE user_id = u.id),
    (SELECT last_name || ' ' || first_name || COALESCE(' ' || middle_name, '') FROM patients WHERE user_id = u.id)) AS name
    FROM users u JOIN roles r ON r.id = u.role_id WHERE """

bp = Blueprint("auth", __name__)


def now():
    """Текущее время в секундах (в тестах подменяется)."""
    return time.time()


def route_exists(path):
    try:
        current_app.url_map.bind("").match(path, method="GET")
    except NotFound:
        return False
    except HTTPException:
        return True
    return True


def main_path(role):
    return MAIN[role] if route_exists(MAIN[role]) else url_for("auth.home")


@bp.before_app_request
def load_user():
    """Определить пользователя по сеансу; завершить сеанс по бездействию (M03) или блокировке (M02)."""
    g.user = None
    if request.endpoint in (None, "static"):
        return None
    uid = session.get("uid")
    if uid is not None:
        if now() - session.get("seen", 0) > current_app.config["SESSION_TIMEOUT"]:
            log_op(
                uid,
                "событие",
                "сеанс",
                "users",
                uid,
                "Сеанс завершён из-за бездействия",
            )
            session.clear()
            flash_msg("M03")
            return redirect(url_for("auth.login"))
        row = get_db().execute(USER_SQL + "u.id = ?", (uid,)).fetchone()
        if row is None or row["status"] != "активна":
            session.clear()
            if row is not None:
                flash_msg("M02")
        else:
            g.user = row
            session["seen"] = now()
    if g.user is None and request.endpoint not in PUBLIC:
        return redirect(url_for("auth.login"))
    return None


@bp.app_context_processor
def inject():
    user = g.get("user")
    menu = (
        [{"label": a, "path": p, "ok": route_exists(p)} for a, p in MENUS[user["role"]]]
        if user
        else []
    )
    return {"user": user, "menu": menu}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        return (
            view(*args, **kwargs) if g.get("user") else redirect(url_for("auth.login"))
        )

    return wrapped


def roles_required(*roles):
    """Допустить только указанные роли; иначе ответ 403 и строка «ошибка» в журнале."""

    def deco(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if g.user["role"] not in roles:
                log_op(
                    g.user["id"],
                    "ошибка",
                    "доступ",
                    None,
                    None,
                    f"Отказано в доступе: {request.method} {request.path} (роль {g.user['role']})",
                )
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return deco


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return (
            redirect(main_path(g.user["role"]))
            if g.user
            else render_template("login.html")
        )
    name, password = request.form.get("login", "").strip(), request.form.get(
        "password", ""
    )
    row = get_db().execute("SELECT * FROM users WHERE login = ?", (name,)).fetchone()
    if row is None:
        log_op(
            None, "событие", "вход", "users", None, "Неудачный вход: неизвестный логин"
        )
        flash_msg("M01")
    elif row["status"] != "активна":
        log_op(
            row["id"],
            "событие",
            "вход",
            "users",
            row["id"],
            "Вход отклонён: учётная запись заблокирована",
        )
        flash_msg("M02")
    elif not check_password_hash(row["password_hash"], password):
        n = row["failed_attempts"] + 1
        locked = n >= MAX_ATTEMPTS
        with transaction() as con:
            con.execute(
                "UPDATE users SET failed_attempts = ?, status = ? WHERE id = ?",
                (n, "заблокирована" if locked else "активна", row["id"]),
            )
            log_op(
                row["id"],
                "операция" if locked else "событие",
                "блокировка" if locked else "вход",
                "users",
                row["id"],
                (
                    "Учётная запись заблокирована после 5 неудачных попыток"
                    if locked
                    else f"Неудачная попытка входа ({n})"
                ),
                con,
            )
        flash_msg("M02" if locked else "M01")
    else:
        with transaction() as con:
            con.execute(
                "UPDATE users SET failed_attempts = 0 WHERE id = ?", (row["id"],)
            )
            log_op(
                row["id"], "событие", "вход", "users", row["id"], "Вход в систему", con
            )
        session.clear()
        session.update(uid=row["id"], seen=now())
        session.permanent = True
        role = (
            get_db()
            .execute("SELECT name FROM roles WHERE id = ?", (row["role_id"],))
            .fetchone()["name"]
        )
        return redirect(main_path(role))
    return render_template("login.html"), 200


@bp.route("/logout")
def logout():
    if g.user:
        log_op(
            g.user["id"], "событие", "выход", "users", g.user["id"], "Выход из системы"
        )
    session.clear()
    flash_msg("M04")
    return redirect(url_for("auth.login"))


@bp.route("/")
@login_required
def home():
    return render_template("home.html")


def _error(code, msg_code):
    return (
        render_template(
            "error.html", kind=MESSAGES[msg_code][0], message=text(msg_code)
        ),
        code,
    )


@bp.app_errorhandler(403)
def forbidden(_e):
    return _error(403, "M07")


@bp.app_errorhandler(404)
def not_found(_e):
    return _error(404, "M08")


@bp.app_errorhandler(sqlite3.Error)
def db_error(_e):
    g.db = None  # соединение могло сломаться: журнал пробуем писать новым
    try:
        log_op(
            g.user["id"] if g.get("user") else None,
            "ошибка",
            "база данных",
            None,
            None,
            "Ошибка базы данных",
            sqlite3.connect(current_app.config["DATABASE"], isolation_level=None),
        )
    except sqlite3.Error:
        pass
    return _error(503, "M09")
