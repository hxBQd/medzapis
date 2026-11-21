"""Тесты ядра: вход, неверный пароль, блокировка на 5-й попытке, таймаут сеанса, запрет по роли."""

import re

import pytest
from flask import g

import auth
import db as dbmod
from messages import MESSAGES, text
from tests.conftest import ROOT, page

M01, M02, M03, M04 = text("M01"), text("M02"), text("M03"), text("M04")


def test_login_ok_each_role(client, login):
    for name, role in [
        ("admin", "администратор системы"),
        ("registrar", "регистратор"),
        ("dr_ivanova", "врач"),
        ("patient_sidorov", "пациент"),
    ]:
        resp = login(client, name, follow=True)
        body = page(resp)
        assert resp.status_code == 200 and "Выйти" in body and role in body, name
        client.get("/logout")


def test_name_from_card_and_menu_by_role(client, login):
    body = page(login(client, "dr_ivanova", follow=True))
    assert "Иванова Анна Сергеевна" in body
    for item in ("Мои пациенты", "Поиск времени", "Расписание", "Отчёты"):
        assert item in body
    assert "Пользователи" not in body
    client.get("/logout")
    body = page(login(client, "admin", follow=True))
    for item in ("Журнал и состояние", "Врачи", "Справочники", "Пользователи"):
        assert item in body


def test_wrong_password(client, login, row):
    resp = login(client, "patient_sidorov", "неверный", follow=True)
    assert M01 in page(resp) and "Выйти" not in page(resp)
    assert row(
        "SELECT failed_attempts, status FROM users WHERE login='patient_sidorov'"
    )[:] == (1, "активна")
    assert client.get("/").status_code == 302  # сеанса нет


def test_unknown_login_same_message(client, login):
    resp = login(client, "nobody", "x", follow=True)
    assert M01 in page(resp) and M02 not in page(resp)


def test_lock_on_fifth_attempt(client, login, row):
    for n in range(1, 5):
        assert M01 in page(login(client, "patient_morozov", f"bad{n}", follow=True))
        assert (
            row("SELECT failed_attempts FROM users WHERE login='patient_morozov'")[0]
            == n
        )
    resp = login(client, "patient_morozov", "bad5", follow=True)
    assert M02 in page(resp) and M01 not in page(resp)
    assert row(
        "SELECT status, failed_attempts FROM users WHERE login='patient_morozov'"
    )[:] == ("заблокирована", 5)
    # верный пароль после блокировки не помогает
    resp = login(client, "patient_morozov", follow=True)
    assert M02 in page(resp) and "Выйти" not in page(resp)
    assert (
        row("SELECT count(*) FROM operation_logs WHERE operation_type='блокировка'")[0]
        == 1
    )


def test_success_resets_counter(client, login, row):
    login(client, "registrar", "bad1")
    login(client, "registrar", "bad2")
    assert row("SELECT failed_attempts FROM users WHERE login='registrar'")[0] == 2
    login(client, "registrar")
    assert row("SELECT failed_attempts FROM users WHERE login='registrar'")[0] == 0


def test_session_timeout(client, login, monkeypatch):
    t = [1_000_000.0]
    monkeypatch.setattr(auth, "now", lambda: t[0])
    login(client, "admin")
    t[0] += 10 * 60
    assert client.get("/").status_code == 200  # 10 минут: сеанс жив и продлевается
    t[0] += 14 * 60
    assert client.get("/").status_code == 200  # 14 минут с последнего запроса
    t[0] += 16 * 60
    resp = client.get("/", follow_redirects=True)  # 16 минут бездействия
    assert M03 in page(resp) and "Выйти" not in page(resp)
    assert client.get("/").status_code == 302


def test_logout(client, login):
    login(client, "admin")
    assert M04 in page(client.get("/logout", follow_redirects=True))
    assert client.get("/").status_code == 302


def test_blocked_user_loses_session(client, login, app):
    login(client, "patient_sidorov")
    assert client.get("/").status_code == 200
    con = dbmod.connect(app.config["DATABASE"])
    con.execute("UPDATE users SET status='заблокирована' WHERE login='patient_sidorov'")
    con.close()
    assert M02 in page(client.get("/", follow_redirects=True))


@pytest.fixture
def guarded(app):
    @app.route("/_only_admin")
    @auth.roles_required(auth.ADMIN)
    def only_admin():
        return "секрет" + g.user["login"]

    @app.route("/_staff")
    @auth.roles_required(auth.ADMIN, auth.REGISTRAR)
    def staff():
        return "персонал"


def test_roles_required(client, login, guarded, row):
    assert client.get("/_only_admin").status_code == 302  # без входа: на S01
    login(client, "patient_sidorov")
    resp = client.get("/_only_admin")
    assert resp.status_code == 403 and text("M07") in page(resp)
    entry = row(
        "SELECT event_kind, operation_type, user_id FROM operation_logs ORDER BY id DESC LIMIT 1"
    )
    assert entry[:] == ("ошибка", "доступ", 9)
    assert client.get("/_staff").status_code == 403
    client.get("/logout")
    login(client, "registrar")
    assert (
        client.get("/_staff").status_code == 200
        and client.get("/_only_admin").status_code == 403
    )
    client.get("/logout")
    login(client, "admin")
    assert "секретadmin" in page(client.get("/_only_admin"))


def test_404_message(client, login):
    login(client, "admin")
    resp = client.get("/net-takoy-stranitsy")
    assert resp.status_code == 404 and text("M08") in page(resp)


def test_cookie_flags_and_hash_storage(client, login, row):
    cookie = login(client, "admin").headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    h, salt = row("SELECT password_hash, password_salt FROM users WHERE login='admin'")[
        :
    ]
    assert h.startswith("pbkdf2:sha256:") and salt in h and "Adm1n-2026" not in h


def test_foreign_keys_on_and_log_op(app):
    with app.app_context():
        con = dbmod.get_db()
        assert con.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        dbmod.log_op(1, "операция", "проверка", "users", 1, "тест", con)
        with pytest.raises(Exception):
            with dbmod.transaction() as c:
                dbmod.log_op(
                    1, "операция", "откат", None, None, "не должно сохраниться", c
                )
                raise RuntimeError("сбой")
        ops = [
            r[0]
            for r in con.execute("SELECT operation_type FROM operation_logs").fetchall()
        ]
        assert "проверка" in ops and "откат" not in ops


def test_messages_verbatim_from_scope():
    scope = (ROOT / "scope_mvp.md").read_text(encoding="utf-8")
    table = dict(re.findall(r"^\| (M\d\d) \| [^|]+ \| ([^|]+) \|", scope, re.M))
    assert len(table) == len(MESSAGES) == 50
    assert all(MESSAGES[c][1] == t.strip() for c, t in table.items())
