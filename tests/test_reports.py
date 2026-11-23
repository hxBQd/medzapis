"""Тесты 7г: три отчёта (приёмы, заболеваемость, неявки), CSV, печатная форма; числа проверены на seed-данных."""

import csv
import io
from datetime import datetime

import blueprints.reports as rep
import db as dbmod
from messages import text
from tests.conftest import page

NOV = "date_from=2026-11-01&date_to=2026-11-30"


def cells(resp):
    """Строки таблицы отчёта как списки текстов (последняя строка - «Всего»)."""
    html = page(resp)
    table = html.split('<table id="report">')[1].split("</table>")[0]
    out = []
    for tr in table.split("<tr>")[1:]:
        out.append(
            [
                c.split(">", 1)[1].split("<", 1)[0]
                for c in tr.replace("</th>", "</td>").split("</td>")[:-1]
                for c in [c.replace("<th", "<td", 1)]
            ]
        )
    return out


def get(client, login, user, path, follow=True):
    login(client, user)
    return client.get(path, follow_redirects=follow)


def test_access_by_role(client, login):
    assert client.get("/reports/visits").status_code == 302
    for user in ("registrar", "admin", "dr_petrov", "dr_ivanova"):
        c = client.application.test_client()
        login(c, user)
        for kind in ("visits", "morbidity", "noshow"):
            assert c.get(f"/reports/{kind}?{NOV}").status_code == 200, (user, kind)
    c = client.application.test_client()
    login(c, "patient_sidorov")
    assert c.get("/reports/visits").status_code == 403


def test_visits_by_doctors_seed_numbers(client, login):
    rows = cells(get(client, login, "admin", f"/reports/visits?{NOV}"))
    assert rows[0] == ["Врач", "Отделение", "Приёмов"]
    got = {r[0].split()[0]: (r[1], r[2]) for r in rows[1:-1]}
    assert got == {
        "Иванова": ("Терапевтическое отделение", "2"),
        "Петров": ("Терапевтическое отделение", "1"),
        "Смирнов": ("Хирургическое отделение", "1"),
        "Лебедева": ("Хирургическое отделение", "1"),
        "Орлов": ("Неврологическое отделение", "1"),  # 1.8: прежняя запись 9 («явился» в прошлом) закрыта как «состоялась»
        "Козлова": ("Терапевтическое отделение", "1"),
    }
    assert rows[-1] == ["Всего", "", "7"]


def test_visits_by_departments_and_filters(client, login):
    rows = cells(get(client, login, "admin", f"/reports/visits?{NOV}&group=dept"))
    assert rows[1:] == [
        ["Неврологическое отделение", "1"],
        ["Терапевтическое отделение", "4"],
        ["Хирургическое отделение", "2"],
        ["Всего", "7"],
    ]
    rows = cells(get(client, login, "admin", f"/reports/visits?{NOV}&department_id=2"))
    assert rows[-1] == ["Всего", "", "2"] and len(rows) == 4
    rows = cells(get(client, login, "admin", f"/reports/visits?{NOV}&doctor_id=1"))
    assert rows[-1] == ["Всего", "", "2"] and len(rows) == 3


def test_visits_period_limits_by_slot_date(client, login):
    rows = cells(
        get(
            client,
            login,
            "admin",
            "/reports/visits?date_from=2026-11-05&date_to=2026-11-05",
        )
    )
    assert rows[-1] == ["Всего", "", "3"]  # приёмы 3, 4, 5
    rows = cells(
        get(
            client,
            login,
            "admin",
            "/reports/visits?date_from=04.11.2026&date_to=04.11.2026",
        )
    )  # формат дд.мм.гггг
    assert rows[-1] == ["Всего", "", "2"]


def test_doctor_sees_only_own_and_chief_all(client, login):
    rows = cells(
        get(client, login, "dr_petrov", f"/reports/visits?{NOV}&doctor_id=1")
    )  # чужой врач в запросе игнорируется
    assert [r[0].split()[0] for r in rows[1:-1]] == ["Петров"] and rows[-1][-1] == "1"
    html = page(client.get(f"/reports/visits?{NOV}"))
    assert "Выгрузить CSV" not in html and 'name="doctor_id"' not in html
    c = client.application.test_client()
    rows = cells(get(c, login, "dr_ivanova", f"/reports/visits?{NOV}"))
    assert rows[-1][-1] == "7"
    assert "Выгрузить CSV" in page(c.get(f"/reports/visits?{NOV}"))


def test_morbidity_by_class_seed_numbers(client, login, row):
    rows = cells(get(client, login, "admin", f"/reports/morbidity?{NOV}"))
    assert rows[0] == ["Код", "Наименование", "Случаев", "Доля, %"]
    # последние версии: J06 (карта 1, v2), I10, I20, K25 (карта 4, v2), M54; без диагноза - карты 6 и 9
    by_code = {r[0]: r[2] for r in rows[1:-1]}
    expect = {}
    for code in ("J06", "I10", "I20", "K25", "M54"):
        parent = row(
            "SELECT p.code FROM diagnoses d JOIN diagnoses b ON b.id = d.parent_id JOIN diagnoses p ON p.id = b.parent_id WHERE d.code = ?",
            code,
        )[0]
        expect[parent] = expect.get(parent, 0) + 1
    assert {k: int(v) for k, v in by_code.items()} == expect and sum(
        expect.values()
    ) == 5
    assert by_code["IX"] == "2" and rows[1][0] == "IX" and rows[1][3] == "40,0"
    assert rows[-1] == ["Всего", "", "5", "100,0"]


def test_morbidity_by_block_and_latest_version(client, login, row):
    rows = cells(get(client, login, "admin", f"/reports/morbidity?{NOV}&level=block"))
    blocks = {r[0]: r[2] for r in rows[1:-1]}
    assert (
        blocks["J00-J06"] == "1"
        and blocks["I10-I15"] == "1"
        and blocks["I20-I25"] == "1"
        and blocks["K20-K31"] == "1"
    )
    assert rows[-1][2] == "5"
    # новая версия карты 3 с другим диагнозом: считается только она
    con = dbmod.connect(client.application.config["DATABASE"])
    con.execute(
        "INSERT INTO medical_records (appointment_id, version_no, diagnosis_id, author_user_id, created_at)"
        " SELECT 3, 2, id, 4, '2026-11-06 10:00:00' FROM diagnoses WHERE code = 'J00'"
    )
    con.close()
    blocks = {
        r[0]: r[2]
        for r in cells(client.get(f"/reports/morbidity?{NOV}&level=block"))[1:-1]
    }
    assert blocks["J00-J06"] == "2" and "I20-I25" not in blocks


def test_morbidity_scoped_to_own_doctor(client, login):
    rows = cells(
        get(client, login, "dr_ivanova", f"/reports/morbidity?{NOV}")
    )  # главный врач: всё
    assert rows[-1][2] == "5"
    c = client.application.test_client()
    rows = cells(
        get(c, login, "dr_smirnov", f"/reports/morbidity?{NOV}")
    )  # карта 5 (M54) - у Смирнова
    assert rows[-1][2] == "1" and rows[1][2] == "1"


def test_noshow_seed_numbers_and_threshold(client, login):
    rows = cells(get(client, login, "admin", f"/reports/noshow?{NOV}"))
    assert rows[0] == ["Врач", "Пациент", "Номер карты", "Неявок", "Отмен", "Всего"]
    body = rows[1:-1]
    assert sorted((r[3], r[4], r[5]) for r in body) == [
        ("0", "1", "1"),
        ("1", "0", "1"),
        ("1", "1", "2"),
    ]
    assert body[0][5] == "2" and body[0][0].startswith(
        "Иванова"
    )  # пациент с неявкой и отменой у Ивановой - первый
    assert rows[-1] == ["Всего", "", "", "2", "2", "4"]
    rows = cells(client.get(f"/reports/noshow?{NOV}&threshold=2"))
    assert (
        len(rows) == 3
        and rows[1][5] == "2"
        and rows[-1] == ["Всего", "", "", "1", "1", "2"]
    )
    assert text("M48") in page(
        client.get(f"/reports/noshow?{NOV}&threshold=3")
    )  # порог не достигнут никем
    assert (
        len(cells(client.get(f"/reports/noshow?{NOV}&threshold=0"))) == 5
    )  # неверный порог - 1


def test_noshow_scoped_for_doctor(client, login):
    rows = cells(get(client, login, "dr_smirnov", f"/reports/noshow?{NOV}"))
    assert len(rows) == 3 and rows[1][0].startswith("Смирнов") and rows[1][4] == "1"


def test_period_errors_and_empty(client, login):
    login(client, "admin")
    for kind in ("visits", "morbidity", "noshow"):
        r = client.get(f"/reports/{kind}?date_from=2026-11-30&date_to=2026-11-01")
        assert r.status_code == 400 and text("M06") in page(r), kind
        r = client.get(f"/reports/{kind}?date_from=2026-12-01&date_to=2026-12-31")
        assert (
            r.status_code == 200
            and text("M48") in page(r)
            and '<table id="report">' not in page(r)
        ), kind


def test_default_period_is_current_month(client, login, monkeypatch):
    monkeypatch.setattr(rep, "now_dt", lambda: datetime(2026, 2, 17, 9, 0))
    login(client, "admin")
    body = page(client.get("/reports/visits"))
    assert 'value="2026-02-01"' in body and 'value="2026-02-28"' in body


def test_select_report_redirects_with_params(client, login):
    login(client, "admin")
    r = client.get(f"/reports?report=noshow&{NOV}&threshold=2")
    assert (
        r.status_code == 302
        and r.headers["Location"].startswith("/reports/noshow?")
        and "threshold=2" in r.headers["Location"]
    )
    assert (
        client.get("/reports?report=ерунда")
        .headers["Location"]
        .startswith("/reports/visits")
    )


def test_csv_admin_and_chief(client, login, row):
    login(client, "admin")
    r = client.get(f"/reports/visits?{NOV}&format=csv", follow_redirects=True)
    assert (
        r.status_code == 200
        and r.mimetype == "text/csv"
        and "attachment" in r.headers["Content-Disposition"]
    )
    raw = r.get_data(as_text=True)
    assert raw.startswith("\ufeff")
    rows = list(csv.reader(io.StringIO(raw.lstrip("\ufeff")), delimiter=";"))
    assert (
        rows[0][0] == "Приёмы по врачам и отделениям"
        and rows[0][1] == "01.11.2026 - 30.11.2026"
    )
    assert (
        rows[1] == ["Врач", "Отделение", "Приёмов"]
        and rows[-1] == ["Всего", "", "7"]
        and len(rows) == 9
    )
    r = client.get(
        f"/reports?report=noshow&{NOV}&format=csv"
    )  # выгрузка через выбор отчёта на экране
    assert r.status_code == 302
    rows = list(
        csv.reader(
            io.StringIO(
                client.get(r.headers["Location"])
                .get_data(as_text=True)
                .lstrip("\ufeff")
            ),
            delimiter=";",
        )
    )
    assert rows[-1] == ["Всего", "", "", "2", "2", "4"]
    assert (
        row("SELECT count(*) FROM operation_logs WHERE operation_type = 'выгрузка'")[0]
        == 2
    )
    c = client.application.test_client()
    login(c, "dr_ivanova")
    assert c.get(f"/reports/morbidity?{NOV}&format=csv").status_code == 200


def test_csv_forbidden_for_others(client, login, row):
    for user in ("registrar", "dr_petrov"):
        c = client.application.test_client()
        login(c, user)
        assert c.get(f"/reports/visits?{NOV}&format=csv").status_code == 403, user
    assert (
        row(
            "SELECT count(*) FROM operation_logs WHERE event_kind = 'ошибка' AND description LIKE '%выгрузка CSV%'"
        )[0]
        == 2
    )
    assert (
        row("SELECT count(*) FROM operation_logs WHERE operation_type = 'выгрузка'")[0]
        == 0
    )


def test_csv_empty_has_no_total(client, login):
    login(client, "admin")
    raw = client.get(
        "/reports/noshow?date_from=2026-12-01&date_to=2026-12-31&format=csv"
    ).get_data(as_text=True)
    assert len(raw.strip().splitlines()) == 2


def test_print_form_present(client, login):
    body = page(get(client, login, "admin", f"/reports/noshow?{NOV}"))
    assert (
        "window.print()" in body
        and 'class="print-only"' in body
        and "Сформировано:" in body
        and "01.11.2026 – 30.11.2026" in body
    )
    assert "Соколов Виктор Андреевич" in body
