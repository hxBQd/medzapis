"""Процесс 5: S15 справочники, S17 учётные записи, роли и права. Журнал и состояние (S18) здесь не реализуются."""

import hashlib
import sqlite3

from flask import Blueprint, abort, redirect, render_template, request, url_for, g
from werkzeug.security import gen_salt

from auth import ADMIN, roles_required
from db import get_db, log_op, transaction
from messages import flash_msg

bp = Blueprint("admin", __name__)
ITERATIONS, MIN_PASSWORD = 1_000_000, 8
CATEGORIES = ("анализ", "процедура", "исследование")
LABELS = {
    "name": "Название",
    "room_number": "Номер кабинета",
    "department_id": "Отделение",
    "category": "Категория",
}
REFS = {  # таблица и поля задаются здесь, а не пользователем: в SQL подставляются только эти имена
    "specialties": {
        "title": "Специальности",
        "fields": ["name"],
        "unique": "name",
        "order": "name",
    },
    "departments": {
        "title": "Отделения",
        "fields": ["name"],
        "unique": "name",
        "order": "name",
    },
    "rooms": {
        "title": "Кабинеты",
        "fields": ["room_number", "department_id"],
        "unique": "room_number",
        "order": "room_number",
    },
    "service_types": {
        "title": "Виды услуг",
        "fields": ["name", "category"],
        "unique": "name",
        "order": "name",
    },
}


def hash_password(password):
    """pbkdf2:sha256 в формате werkzeug (check_password_hash его проверяет); соль дублируется в password_salt."""
    salt = gen_salt(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), salt.encode(), ITERATIONS
    ).hex()
    return f"pbkdf2:sha256:{ITERATIONS}${salt}${digest}", salt


def back(endpoint, **kw):
    return redirect(url_for(endpoint, **kw))


# ---------- S15: справочники ----------


@bp.route("/admin/refs/<name>", methods=["GET", "POST"])
@roles_required(ADMIN)
def refs(name):
    con = get_db()
    if name == "diagnoses":  # классификатор МКБ-10: только просмотр и поиск
        if request.method == "POST":
            abort(405)
        q = request.args.get("q", "").strip().casefold()
        rows = [
            r
            for r in con.execute(
                "SELECT code, name, level FROM diagnoses ORDER BY code"
            )
            if q in (r["code"] + " " + r["name"]).casefold()
        ]
        return render_template(
            "s15_refs.html",
            name=name,
            refs=REFS,
            rows=rows,
            q=request.args.get("q", ""),
        )
    cfg = REFS.get(name) or abort(404)
    if request.method == "POST":
        return _ref_save(name, cfg, None)
    table = (
        "rooms r JOIN departments d ON d.id = r.department_id"
        if name == "rooms"
        else name
    )
    cols = "r.*, d.name AS department" if name == "rooms" else "*"
    rows = con.execute(
        f"SELECT {cols} FROM {table} ORDER BY {'r.' if name == 'rooms' else ''}is_active DESC, {cfg['order']}"
    ).fetchall()
    return render_template(
        "s15_refs.html",
        name=name,
        cfg=cfg,
        refs=REFS,
        rows=rows,
        labels=LABELS,
        categories=CATEGORIES,
        departments=con.execute("SELECT * FROM departments ORDER BY name").fetchall(),
        q="",
    )


@bp.route("/admin/refs/<name>/<int:rid>", methods=["POST"])
@roles_required(ADMIN)
def ref_edit(name, rid):
    return _ref_save(name, REFS.get(name) or abort(404), rid)


def _ref_save(name, cfg, rid):
    con, vals = get_db(), {f: request.form.get(f, "").strip() for f in cfg["fields"]}
    if (
        rid is not None
        and con.execute(f"SELECT 1 FROM {name} WHERE id = ?", (rid,)).fetchone() is None
    ):
        abort(404)
    bad = [LABELS[f] for f, v in vals.items() if not v]
    if "category" in vals and vals["category"] and vals["category"] not in CATEGORIES:
        bad.append(LABELS["category"])
    if (
        "department_id" in vals
        and vals["department_id"]
        and not con.execute(
            "SELECT 1 FROM departments WHERE id = ?", (vals["department_id"],)
        ).fetchone()
    ):
        bad.append(LABELS["department_id"])
    if bad:
        flash_msg("M05", поля=", ".join(dict.fromkeys(bad)))
        return back("admin.refs", name=name)
    u = cfg["unique"]
    if any(
        r[0].casefold() == vals[u].casefold()
        for r in con.execute(f"SELECT {u} FROM {name} WHERE id IS NOT ?", (rid,))
    ):
        flash_msg("M40")
        return back("admin.refs", name=name)
    try:
        with transaction() as c:
            if rid is None:
                cur = c.execute(
                    f"INSERT INTO {name} ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})",
                    list(vals.values()),
                )
                rid, what = cur.lastrowid, "Добавлено"
            else:
                c.execute(
                    f"UPDATE {name} SET {', '.join(f + ' = ?' for f in vals)} WHERE id = ?",
                    [*vals.values(), rid],
                )
                what = "Изменено"
            log_op(
                g.user["id"],
                "операция",
                "справочник",
                name,
                rid,
                f"{what}: {cfg['title']}, {'; '.join(vals.values())}",
                c,
            )
    except sqlite3.IntegrityError:
        flash_msg("M40")
        return back("admin.refs", name=name)
    flash_msg("M42")
    return back("admin.refs", name=name)


@bp.route("/admin/refs/<name>/<int:rid>/active", methods=["POST"])
@roles_required(ADMIN)
def ref_active(name, rid):
    """Пометить запись недействующей или вернуть. Удаления нет: на записи ссылаются врачи, расписание, назначения."""
    cfg, flag = REFS.get(name) or abort(404), (
        1 if request.form.get("active") == "1" else 0
    )
    with transaction() as c:
        row = c.execute(
            f"SELECT {cfg['unique']} AS v FROM {name} WHERE id = ?", (rid,)
        ).fetchone() or abort(404)
        c.execute(f"UPDATE {name} SET is_active = ? WHERE id = ?", (flag, rid))
        log_op(
            g.user["id"],
            "операция",
            "справочник",
            name,
            rid,
            f"{'Возвращена в действие' if flag else 'Помечена недействующей'}: {cfg['title']}, {row['v']}",
            c,
        )
    flash_msg("M42")
    return back("admin.refs", name=name)


# ---------- S17: учётные записи ----------


def _card(con, spec, role):
    """Разобрать «doctor:3» / «patient:5»; вернуть (таблица, id) или код сообщения об ошибке."""
    kind, _, num = spec.partition(":")
    table = {"doctor": "doctors", "patient": "patients"}.get(kind)
    if table is None or not num.isdigit():
        return "M05"
    row = con.execute(f"SELECT user_id FROM {table} WHERE id = ?", (num,)).fetchone()
    if row is None:
        return "M08"
    if role != {"doctors": "врач", "patients": "пациент"}[table]:
        return "M46"
    return "M41" if row["user_id"] is not None else (table, int(num))


@bp.route("/admin/users", methods=["GET", "POST"])
@roles_required(ADMIN)
def users():
    con = get_db()
    if request.method == "POST":
        f = {
            k: request.form.get(k, "").strip()
            for k in ("login", "full_name", "role_id", "card")
        }
        password = request.form.get("password", "")
        role = con.execute(
            "SELECT name FROM roles WHERE id = ?", (f["role_id"],)
        ).fetchone()
        miss = [
            n
            for n, v in (("Логин", f["login"]), ("Пароль", password), ("Роль", role))
            if not v
        ]
        if miss:
            flash_msg("M05", поля=", ".join(miss))
        elif len(password) < MIN_PASSWORD:
            flash_msg("M43")
        elif any(
            r[0].casefold() == f["login"].casefold()
            for r in con.execute("SELECT login FROM users")
        ):
            flash_msg("M44")
        else:
            card = _card(con, f["card"], role["name"]) if f["card"] else None
            if isinstance(card, str):
                flash_msg(card)
            else:
                pw, salt = hash_password(password)
                with transaction() as c:
                    uid = c.execute(
                        "INSERT INTO users (login, password_hash, password_salt, full_name, role_id, status, failed_attempts)"
                        " VALUES (?, ?, ?, ?, ?, 'активна', 0)",
                        (f["login"], pw, salt, f["full_name"] or None, f["role_id"]),
                    ).lastrowid
                    if card:
                        c.execute(
                            f"UPDATE {card[0]} SET user_id = ? WHERE id = ?",
                            (uid, card[1]),
                        )
                    log_op(
                        g.user["id"],
                        "операция",
                        "учётная запись",
                        "users",
                        uid,
                        f"Создана учётная запись {f['login']}, роль {role['name']}"
                        + (f", карточка {f['card']}" if card else ""),
                        c,
                    )
                flash_msg("M42")
        return back("admin.users")
    rows = con.execute(
        """SELECT u.id, u.login, u.full_name, r.name AS role, u.role_id, u.status, u.failed_attempts,
        COALESCE((SELECT 'врач: ' || last_name || ' ' || first_name FROM doctors WHERE user_id = u.id),
                 (SELECT 'пациент: ' || last_name || ' ' || first_name FROM patients WHERE user_id = u.id)) AS card
        FROM users u JOIN roles r ON r.id = u.role_id ORDER BY u.id"""
    ).fetchall()
    cards = [
        ("doctor:%d" % r["id"], "врач: %s %s" % (r["last_name"], r["first_name"]))
        for r in con.execute(
            "SELECT id, last_name, first_name FROM doctors WHERE user_id IS NULL ORDER BY last_name"
        )
    ] + [
        ("patient:%d" % r["id"], "пациент: %s %s" % (r["last_name"], r["first_name"]))
        for r in con.execute(
            "SELECT id, last_name, first_name FROM patients WHERE user_id IS NULL ORDER BY last_name"
        )
    ]
    return render_template(
        "s17_users.html",
        rows=rows,
        cards=cards,
        roles=con.execute("SELECT * FROM roles ORDER BY id").fetchall(),
    )


def _user(c, uid):
    return c.execute(
        "SELECT u.*, r.name AS role FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = ?",
        (uid,),
    ).fetchone() or abort(404)


@bp.route("/admin/users/<int:uid>/<action>", methods=["POST"])
@roles_required(ADMIN)
def user_action(uid, action):
    """block, unblock, password, role."""
    if action not in ("block", "unblock", "password", "role"):
        abort(404)
    me = g.user["id"]
    msg = "M42"
    with transaction() as c:
        u = _user(c, uid)
        if action == "block" and uid == me:
            msg = "M45"
        elif action == "block":
            c.execute("UPDATE users SET status = 'заблокирована' WHERE id = ?", (uid,))
            log_op(
                me,
                "операция",
                "блокировка",
                "users",
                uid,
                f"Учётная запись {u['login']} заблокирована администратором",
                c,
            )
        elif action == "unblock":
            c.execute(
                "UPDATE users SET status = 'активна', failed_attempts = 0 WHERE id = ?",
                (uid,),
            )
            log_op(
                me,
                "операция",
                "разблокировка",
                "users",
                uid,
                f"Учётная запись {u['login']} разблокирована",
                c,
            )
        elif action == "password":
            password = request.form.get("password", "")
            if len(password) < MIN_PASSWORD:
                msg = "M43"
            else:
                pw, salt = hash_password(password)
                c.execute(
                    "UPDATE users SET password_hash = ?, password_salt = ? WHERE id = ?",
                    (pw, salt, uid),
                )
                log_op(
                    me,
                    "операция",
                    "смена пароля",
                    "users",
                    uid,
                    f"Задан новый пароль учётной записи {u['login']}",
                    c,
                )
        else:
            new = c.execute(
                "SELECT name FROM roles WHERE id = ?",
                (request.form.get("role_id", ""),),
            ).fetchone()
            linked = c.execute(
                "SELECT (SELECT count(*) FROM doctors WHERE user_id = ?), (SELECT count(*) FROM patients WHERE user_id = ?)",
                (uid, uid),
            ).fetchone()
            if new is None:
                msg = "M05"
            elif uid == me:
                msg = "M07"  # свою роль администратор не меняет: иначе систему можно оставить без администратора
            elif (linked[0] and new["name"] != "врач") or (
                linked[1] and new["name"] != "пациент"
            ):
                msg = "M46"
            else:
                c.execute(
                    "UPDATE users SET role_id = ? WHERE id = ?",
                    (request.form["role_id"], uid),
                )
                log_op(
                    me,
                    "операция",
                    "смена роли",
                    "users",
                    uid,
                    f"Роль {u['login']}: {u['role']} → {new['name']}",
                    c,
                )
    flash_msg(msg)
    return back("admin.users")


@bp.route("/admin/roles", methods=["GET", "POST"])
@roles_required(ADMIN)
def roles():
    con = get_db()
    rid = request.values.get("role_id", "")
    role = (
        con.execute("SELECT * FROM roles WHERE id = ?", (rid,)).fetchone()
        or con.execute("SELECT * FROM roles ORDER BY id").fetchone()
    )
    if request.method == "POST":
        ids = {p["id"] for p in con.execute("SELECT id FROM permissions")} & {
            int(x) for x in request.form.getlist("perm") if x.isdigit()
        }
        keep = {
            p["code"]
            for p in con.execute(
                "SELECT code FROM permissions WHERE id IN (%s)"
                % ",".join(map(str, ids or {0}))
            )
        }
        if role["name"] == ADMIN and not {"user.manage", "role.manage"} <= keep:
            flash_msg("M47")
        else:
            with transaction() as c:
                c.execute(
                    "DELETE FROM role_permissions WHERE role_id = ?", (role["id"],)
                )
                c.executemany(
                    "INSERT INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
                    [(role["id"], i) for i in sorted(ids)],
                )
                log_op(
                    g.user["id"],
                    "операция",
                    "права роли",
                    "roles",
                    role["id"],
                    f"Права роли «{role['name']}»: {', '.join(sorted(keep)) or 'нет'}",
                    c,
                )
            flash_msg("M42")
        return back("admin.roles", role_id=role["id"])
    perms = con.execute("SELECT * FROM permissions ORDER BY subsystem, id").fetchall()
    have = {
        r[0]
        for r in con.execute(
            "SELECT permission_id FROM role_permissions WHERE role_id = ?",
            (role["id"],),
        )
    }
    return render_template(
        "s17_roles.html",
        role=role,
        roles=con.execute("SELECT * FROM roles ORDER BY id").fetchall(),
        perms=perms,
        have=have,
    )
