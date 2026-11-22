"""1.6: у каждого пациента начального датасета своя учётная запись (роль «пациент»), пароли - только хеши."""

import sqlite3

from werkzeug.security import check_password_hash

from tests.conftest import ROOT, page


def q(app, sql, *args):
    con = sqlite3.connect(app.config["DATABASE"])
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def test_every_patient_has_own_patient_account(app):
    rows = q(
        app,
        "SELECT p.id, p.user_id, u.login, r.name, u.status FROM patients p"
        " JOIN users u ON u.id = p.user_id JOIN roles r ON r.id = u.role_id",
    )
    total = q(app, "SELECT COUNT(*) FROM patients")[0][0]
    assert total == 10 and len(rows) == total  # ни одного пациента без аккаунта
    assert len({r[1] for r in rows}) == total and len({r[2] for r in rows}) == total  # аккаунты и логины уникальны
    assert all(r[2].startswith("patient_") and r[3] == "пациент" and r[4] == "активна" for r in rows)


def test_patient_accounts_are_not_shared_or_orphaned(app):
    """Аккаунт с ролью «пациент» привязан ровно к одной карточке; аккаунты врачей и персонала к пациентам не привязаны."""
    assert q(
        app,
        "SELECT COUNT(*) FROM users u JOIN roles r ON r.id = u.role_id WHERE r.name = 'пациент'"
        " AND (SELECT COUNT(*) FROM patients WHERE user_id = u.id) <> 1",
    )[0][0] == 0
    assert q(
        app,
        "SELECT COUNT(*) FROM patients p JOIN users u ON u.id = p.user_id JOIN roles r ON r.id = u.role_id"
        " WHERE r.name <> 'пациент'",
    )[0][0] == 0


def test_passwords_stored_only_as_hashes(app, passwords):
    seed = (ROOT / "db" / "seed.sql").read_text(encoding="utf-8")
    for login, password in q(app, "SELECT u.login, '' FROM patients p JOIN users u ON u.id = p.user_id"):
        plain = passwords[login]  # открытые пароли хранятся только в seed_accounts.md
        assert plain not in seed
        h, salt = q(app, "SELECT password_hash, password_salt FROM users WHERE login = ?", login)[0]
        assert h.startswith("pbkdf2:sha256:") and f"${salt}$" in h and check_password_hash(h, plain)


def test_every_patient_logs_in_and_sees_only_own_data(app, passwords):
    cards = q(app, "SELECT p.last_name, p.card_number, u.login FROM patients p JOIN users u ON u.id = p.user_id")
    for last_name, card, login in cards:
        client = app.test_client()
        resp = client.post("/login", data={"login": login, "password": passwords[login]})
        assert resp.status_code == 302, login
        body = page(client.get("/my"))
        assert last_name in body and card in body, login
        for other_name, other_card, _ in cards:
            if other_card != card:
                assert other_card not in body and other_name not in body, (login, other_name)
