"""Тесты процесса 5 (S15, S17): учётные записи, роли и права, справочники, журнал операций."""

import pytest

import db as dbmod
from messages import text
from tests.conftest import page


@pytest.fixture
def adm(client, login):
    login(client, "admin")
    return client


def logs(app, kind="операция"):
    con = dbmod.connect(app.config["DATABASE"])
    try:
        return [
            dict(r)
            for r in con.execute(
                "SELECT * FROM operation_logs WHERE event_kind = ? ORDER BY id", (kind,)
            )
        ]
    finally:
        con.close()


def post(c, url, **data):
    return c.post(url, data=data, follow_redirects=True)


def create(c, **kw):
    data = {
        "login": "nurse1",
        "password": "Nurse-2026",
        "full_name": "Тестова Нина",
        "role_id": "2",
        "card": "",
    }
    return post(c, "/admin/users", **{**data, **kw})


def test_only_admin_allowed(client, login, app):
    base = len(logs(app, "ошибка"))
    login(client, "registrar")
    for url in (
        "/admin/users",
        "/admin/roles",
        "/admin/refs/specialties",
        "/admin/refs/diagnoses",
    ):
        assert client.get(url).status_code == 403
    assert client.post("/admin/refs/specialties", data={"name": "Х"}).status_code == 403
    assert client.post("/admin/users/3/block").status_code == 403
    assert len(logs(app, "ошибка")) - base == 6


def test_create_user_hash_salt_and_login(adm, app, row, client, login):
    resp = create(adm)
    assert text("M42") in page(resp) and "nurse1" in page(resp)
    u = row("SELECT * FROM users WHERE login = 'nurse1'")
    assert u["status"] == "активна" and u["failed_attempts"] == 0 and u["role_id"] == 2
    assert (
        "Nurse-2026" not in u["password_hash"]
        and u["password_hash"].split("$")[1] == u["password_salt"]
    )
    adm.get("/logout")
    assert login(client, "nurse1", "Nurse-2026").status_code == 302
    log = logs(app)[-1]
    assert (
        log["object_name"] == "users"
        and log["object_id"] == u["id"]
        and "nurse1" in log["description"]
    )
    assert "Nurse-2026" not in log["description"]


def test_create_user_validation(adm, row):
    assert text("M05", поля="Логин, Пароль") in page(create(adm, login="", password=""))
    assert text("M43") in page(create(adm, password="short"))
    assert text("M44") in page(create(adm, login="REGISTRAR"))
    assert text("M05", поля="Роль") in page(create(adm, role_id="99"))
    assert row("SELECT count(*) AS n FROM users")["n"] == 622


def free_doctor(app):
    """В seed у всех врачей есть учётная запись: добавить карточку врача без неё."""
    con = dbmod.connect(app.config["DATABASE"])
    try:
        return {
            "id": con.execute(
                "INSERT INTO doctors (last_name, first_name, specialty_id, department_id, is_chief)"
                " VALUES ('Новый', 'Врач', 1, 1, 0)"
            ).lastrowid
        }
    finally:
        con.close()


def test_create_user_with_card(adm, app, row):
    doc = free_doctor(app)
    assert text("M46") in page(create(adm, role_id="2", card=f"doctor:{doc['id']}"))
    assert row("SELECT count(*) AS n FROM users WHERE login = 'nurse1'")["n"] == 0
    assert text("M42") in page(create(adm, role_id="3", card=f"doctor:{doc['id']}"))
    assert (
        row("SELECT user_id FROM doctors WHERE id = ?", doc["id"])["user_id"]
        == row("SELECT id FROM users WHERE login = 'nurse1'")["id"]
    )
    assert text("M41") in page(
        create(adm, login="nurse2", role_id="3", card=f"doctor:{doc['id']}")
    )
    assert text("M08") in page(
        create(adm, login="nurse3", role_id="3", card="doctor:999")
    )


def test_block_unblock(adm, app, row, client, login, passwords):
    base = len(logs(app))
    assert text("M42") in page(post(adm, "/admin/users/2/block"))
    assert row("SELECT status FROM users WHERE id = 2")["status"] == "заблокирована"
    other = app.test_client()
    resp = login(other, "registrar")
    assert text("M02") in page(resp) and "/booking" not in resp.headers.get(
        "Location", ""
    )
    post(adm, "/admin/users/2/unblock")
    u = row("SELECT status, failed_attempts FROM users WHERE id = 2")
    assert (u["status"], u["failed_attempts"]) == ("активна", 0)
    assert login(other, "registrar").status_code == 302
    assert [x["operation_type"] for x in logs(app)[base:]] == [
        "блокировка",
        "разблокировка",
    ]


def test_unblock_after_lockout_resets_attempts(adm, app, row, login):
    other = app.test_client()
    for _ in range(5):
        login(other, "dr_petrov", "bad-password")
    assert (
        row("SELECT status FROM users WHERE login = 'dr_petrov'")["status"]
        == "заблокирована"
    )
    post(adm, "/admin/users/4/unblock")
    assert row("SELECT failed_attempts FROM users WHERE id = 4")["failed_attempts"] == 0
    assert login(other, "dr_petrov").status_code == 302


def test_cannot_block_self(adm, row):
    assert text("M45") in page(post(adm, "/admin/users/1/block"))
    assert row("SELECT status FROM users WHERE id = 1")["status"] == "активна"


def test_unknown_user_404(adm):
    assert adm.post("/admin/users/999/block").status_code == 404
    assert adm.post("/admin/users/2/delete").status_code == 404


def test_change_password(adm, app, client, login):
    assert text("M43") in page(post(adm, "/admin/users/2/password", password="short"))
    assert text("M42") in page(
        post(adm, "/admin/users/2/password", password="New-Pass-2026")
    )
    other = app.test_client()
    assert text("M01") in page(login(other, "registrar", "Reg1strar-2026", follow=True))
    assert login(other, "registrar", "New-Pass-2026").status_code == 302
    assert "New-Pass-2026" not in logs(app)[-1]["description"]


def test_change_role(adm, app, row):
    create(adm)
    uid = row("SELECT id FROM users WHERE login = 'nurse1'")["id"]
    assert text("M42") in page(post(adm, f"/admin/users/{uid}/role", role_id="4"))
    assert row("SELECT role_id FROM users WHERE id = ?", uid)["role_id"] == 4
    assert "регистратор → пациент" in logs(app)[-1]["description"]
    assert text("M46") in page(
        post(adm, "/admin/users/3/role", role_id="2")
    )  # к врачу привязана карточка
    assert row("SELECT role_id FROM users WHERE id = 3")["role_id"] == 3
    assert text("M07") in page(
        post(adm, "/admin/users/1/role", role_id="2")
    )  # свою роль менять нельзя
    assert text("M05") in page(post(adm, f"/admin/users/{uid}/role", role_id="77"))


def test_role_rights(adm, app, row):
    before = row("SELECT count(*) AS n FROM role_permissions WHERE role_id = 2")["n"]
    resp = post(adm, "/admin/roles", role_id="2", perm=["1", "2"])
    assert text("M42") in page(resp)
    assert (
        row("SELECT count(*) AS n FROM role_permissions WHERE role_id = 2")["n"]
        == 2
        != before
    )
    assert text("M47") in page(
        post(adm, "/admin/roles", role_id="1", perm=["13"])
    )  # у админа нет user.manage/role.manage
    assert row("SELECT count(*) AS n FROM role_permissions WHERE role_id = 1")["n"] == 7
    assert "права роли" in {x["operation_type"] for x in logs(app)}
    assert "role.manage" in page(adm.get("/admin/roles?role_id=1"))


@pytest.mark.parametrize(
    "name,form",
    [
        ("specialties", {"name": "Офтальмолог"}),  # вне перечня 1.2 - новая специальность
        ("departments", {"name": "Диагностическое"}),
        ("rooms", {"room_number": "401", "department_id": "1"}),
        ("service_types", {"name": "ЭКГ с нагрузкой", "category": "исследование"}),
    ],
)
def test_ref_add(adm, app, row, name, form):
    resp = post(adm, f"/admin/refs/{name}", **form)
    assert text("M42") in page(resp) and list(form.values())[0] in page(resp)
    new = row(f"SELECT * FROM {name} ORDER BY id DESC LIMIT 1")
    assert new["is_active"] == 1 and new[list(form)[0]] == list(form.values())[0]
    log = logs(app)[-1]
    assert (log["object_name"], log["object_id"], log["event_kind"]) == (
        name,
        new["id"],
        "операция",
    )


def test_ref_validation(adm, row):
    assert text("M05", поля="Название") in page(
        post(adm, "/admin/refs/specialties", name="  ")
    )
    assert text("M40") in page(post(adm, "/admin/refs/specialties", name="терапевт"))
    assert text("M40") in page(
        post(
            adm,
            "/admin/refs/rooms",
            room_number=row("SELECT room_number FROM rooms LIMIT 1")[0],
            department_id="1",
        )
    )
    assert text("M05", поля="Отделение") in page(
        post(adm, "/admin/refs/rooms", room_number="999", department_id="77")
    )
    assert text("M05", поля="Категория") in page(
        post(adm, "/admin/refs/service_types", name="Х", category="прочее")
    )
    assert adm.get("/admin/refs/nothing").status_code == 404


def test_ref_edit(adm, app, row):
    sid = row("SELECT id FROM specialties WHERE name = 'Хирург'")["id"]
    assert text("M42") in page(
        post(adm, f"/admin/refs/specialties/{sid}", name="Хирург-травматолог")
    )
    assert (
        row("SELECT name FROM specialties WHERE id = ?", sid)["name"]
        == "Хирург-травматолог"
    )
    assert text("M40") in page(
        post(adm, f"/admin/refs/specialties/{sid}", name="Терапевт")
    )
    assert (
        post(
            adm, f"/admin/refs/specialties/{sid}", name="Хирург-травматолог"
        ).status_code
        == 200
    )  # своё имя - не дубль
    assert (
        adm.post("/admin/refs/specialties/9999", data={"name": "Х"}).status_code == 404
    )
    room = row("SELECT id, department_id FROM rooms LIMIT 1")
    other = row("SELECT id FROM departments WHERE id != ?", room["department_id"])["id"]
    post(
        adm,
        f"/admin/refs/rooms/{room['id']}",
        room_number="777",
        department_id=str(other),
    )
    r = row("SELECT room_number, department_id FROM rooms WHERE id = ?", room["id"])
    assert (r["room_number"], r["department_id"]) == ("777", other)


def test_ref_deactivate_used_not_deleted(adm, app, row):
    sid = row("SELECT specialty_id FROM doctors LIMIT 1")["specialty_id"]
    n = row("SELECT count(*) AS n FROM doctors WHERE specialty_id = ?", sid)["n"]
    assert text("M42") in page(
        post(adm, f"/admin/refs/specialties/{sid}/active", active="0")
    )
    assert row("SELECT is_active FROM specialties WHERE id = ?", sid)["is_active"] == 0
    assert (
        row("SELECT count(*) AS n FROM doctors WHERE specialty_id = ?", sid)["n"] == n
    )
    assert "Помечена недействующей" in logs(app)[-1]["description"]
    assert "Вернуть в действие" in page(adm.get("/admin/refs/specialties"))
    post(adm, f"/admin/refs/specialties/{sid}/active", active="1")
    assert row("SELECT is_active FROM specialties WHERE id = ?", sid)["is_active"] == 1
    assert "Возвращена в действие" in logs(app)[-1]["description"]
    assert (
        adm.post(
            "/admin/refs/specialties/9999/active", data={"active": "0"}
        ).status_code
        == 404
    )


def test_ref_no_delete_in_ui_and_db(adm, app):
    for method in (adm.delete, adm.post):
        assert method("/admin/refs/specialties/1/delete").status_code in (404, 405)
    assert adm.delete("/admin/refs/specialties/1").status_code == 405
    con = dbmod.connect(app.config["DATABASE"])
    try:
        with pytest.raises(Exception):
            con.execute(
                "DELETE FROM specialties WHERE id = 1"
            )  # на специальность ссылаются врачи: RESTRICT
    finally:
        con.close()


def test_diagnoses_view_only(adm):
    body = page(adm.get("/admin/refs/diagnoses"))
    assert "G54" in body and "Добавить" not in body
    found = page(adm.get("/admin/refs/diagnoses?q=g54"))
    assert "G54" in found and "Поражения нервных" in found
    assert adm.post("/admin/refs/diagnoses", data={"name": "X"}).status_code == 405


def test_every_change_is_logged(adm, app):
    before = len(logs(app))
    create(adm)
    post(adm, "/admin/users/2/block")
    post(adm, "/admin/refs/departments", name="Новое")
    post(
        adm, "/admin/refs/departments", name="Новое"
    )  # ошибка валидации: в журнал не пишется
    assert len(logs(app)) - before == 3
    assert all(x["user_id"] == 1 for x in logs(app)[-3:])
