"""1.3: состав врачей начального набора (20 врачей, все 16 специальностей, у каждого своя учётная запись, у новых нет интервалов и записей; кабинеты - 1.4)."""

import db as dbmod
from tests.test_seed_refs import STRUCTURE, q


def test_twenty_doctors(app):
    assert q(app, "SELECT COUNT(*) FROM doctors")[0][0] == 20


def test_original_doctors_and_accounts_kept(app):
    rows = q(app, "SELECT d.id, u.login FROM doctors d JOIN users u ON u.id = d.user_id WHERE d.id <= 6 ORDER BY d.id")
    assert len(rows) == 6 and all(login.startswith("dr_") for _, login in rows)
    assert [r[1] for r in rows][:2] == ["dr_ivanova", "dr_petrov"]


def test_every_doctor_has_own_doctor_account(app):
    rows = q(app, "SELECT d.id, u.login, r.name, u.status FROM doctors d JOIN users u ON u.id = d.user_id "
                  "JOIN roles r ON r.id = u.role_id")
    assert len(rows) == 20 and len({r[1] for r in rows}) == 20
    assert all(r[1].startswith("dr_") and r[2] == "врач" and r[3] == "активна" for r in rows)
    assert q(app, "SELECT COUNT(*) FROM users")[0][0] == 622


def test_doctor_accounts_listed_and_can_login(app, passwords):
    for _, login in q(app, "SELECT d.id, u.login FROM doctors d JOIN users u ON u.id = d.user_id"):
        assert login in passwords
    client = app.test_client()
    for login in ("dr_krylova", "dr_lapteva"):
        resp = client.post("/login", data={"login": login, "password": passwords[login]})
        assert resp.status_code == 302, login
        client.get("/logout")


def test_all_specialties_covered(app):
    total = q(app, "SELECT COUNT(*) FROM specialties")[0][0]
    covered = q(app, "SELECT COUNT(DISTINCT specialty_id) FROM doctors")[0][0]
    assert total == 16 and covered == 16


def test_department_specialty_pairs_valid(app):
    rows = q(app, "SELECT dep.name, s.name FROM doctors d JOIN departments dep ON dep.id = d.department_id "
                  "JOIN specialties s ON s.id = d.specialty_id")
    assert len(rows) == 20
    for dep, spec in rows:
        assert spec in STRUCTURE[dep], (dep, spec)


def test_unique_fio_and_one_chief(app):
    assert q(app, "SELECT COUNT(*) FROM (SELECT DISTINCT last_name, first_name, middle_name FROM doctors)")[0][0] == 20
    assert q(app, "SELECT COUNT(*) FROM doctors WHERE is_chief = 1")[0][0] == 1


def test_new_doctors_have_no_chief_flag_or_history(app):
    """Новые врачи (7-20): не начальники, прошлых приёмов нет (интервалы только от опорной даты; записи на будущее создаёт 1.8)."""
    assert q(app, "SELECT COUNT(*) FROM doctors WHERE id > 6 AND is_chief = 1")[0][0] == 0
    assert q(app, "SELECT COUNT(*) FROM schedule_slots WHERE doctor_id > 6 AND start_at < '2026-11-09'")[0][0] == 0
    assert q(app, "SELECT COUNT(*) FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id WHERE s.doctor_id > 6 AND s.start_at < '2026-11-09'")[0][0] == 0
    assert q(app, "SELECT COUNT(*) FROM medical_records m JOIN appointments a ON a.id = m.appointment_id JOIN schedule_slots s ON s.id = a.slot_id WHERE s.doctor_id > 6")[0][0] == 0


def test_load_groups_split_without_rounding(app):
    n = q(app, "SELECT COUNT(*) FROM doctors")[0][0]
    assert (n * 60 // 100, n * 25 // 100, n * 15 // 100) == (12, 5, 3)
    assert n % 20 == 0


def test_foreign_keys_clean(app):
    con = dbmod.connect(app.config["DATABASE"])
    try:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        con.close()
