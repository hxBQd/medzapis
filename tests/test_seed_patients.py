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
    assert total == 600 and len(rows) == total  # ни одного пациента без аккаунта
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


def pw(passwords, login):
    """Пароль учётной записи: у пациентов 011-600 общий пароль (строка patient_011 в seed_accounts.md)."""
    return passwords.get(login) or passwords["patient_011"]


def test_passwords_stored_only_as_hashes(app, passwords):
    seed = (ROOT / "db" / "seed.sql").read_text(encoding="utf-8")
    hashes = {}
    for login, h, salt in q(
        app, "SELECT u.login, u.password_hash, u.password_salt FROM patients p JOIN users u ON u.id = p.user_id"
    ):
        plain = pw(passwords, login)  # открытые пароли хранятся только в seed_accounts.md
        assert plain not in seed
        assert h.startswith("pbkdf2:sha256:") and f"${salt}$" in h
        hashes.setdefault((h, plain), login)  # общий хеш проверяем один раз (1 000 000 итераций)
    assert len(hashes) == 11  # 10 прежних пациентов со своими паролями + один общий хеш пациентов 011-600
    for (h, plain), _ in hashes.items():
        assert check_password_hash(h, plain)


def test_generated_patients_have_sequential_logins(app):
    rows = q(app, "SELECT p.id, u.login FROM patients p JOIN users u ON u.id = p.user_id WHERE p.id > 10 ORDER BY p.id")
    assert len(rows) == 590 and all(login == f"patient_{pid:03d}" for pid, login in rows)


def test_patients_log_in_and_see_only_own_data(app, passwords):
    """Все 10 прежних пациентов и выборка сгенерированных входят и видят в /my только свою карточку."""
    cards = q(app, "SELECT p.last_name, p.card_number, u.login FROM patients p JOIN users u ON u.id = p.user_id")
    sample = cards[:10] + [c for c in cards[10:] if int(c[2][-3:]) in (11, 250, 400, 600)]
    for last_name, card, login in sample:
        client = app.test_client()
        resp = client.post("/login", data={"login": login, "password": pw(passwords, login)})
        assert resp.status_code == 302, login
        body = page(client.get("/my"))
        assert last_name in body and card in body, login
        for other_name, other_card, _ in sample:
            if other_card != card:
                assert other_card not in body and other_name not in body, (login, other_name)
