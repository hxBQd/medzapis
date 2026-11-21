"""Тесты врача (7а): чужая карта запрещена, версии записи, диагноз только уровня «код», список на дату."""

import pytest

from messages import text
from tests.conftest import page

# seed: запись 10 – Сидоров (карта 000101) к Ивановой (врач 1), 2026-11-09, «активна»;
# запись 12 – Белова к Петрову; запись 11 – Кузнецова к Козловой; запись 14 – «отменена» у Смирнова.
OWN, OTHER, CANCELLED = 10, 12, 14


@pytest.fixture
def ivanova(client, login):
    login(client, "dr_ivanova")
    return client


def save(c, aid=OWN, **kw):
    data = {"complaints": "кашель", "diagnosis": "J06", "recommendations": "питьё"} | kw
    return c.post(f"/emr/appointment/{aid}", data=data, follow_redirects=True)


def versions(row, aid=OWN):
    return row("SELECT count(*) FROM medical_records WHERE appointment_id = ?", aid)[0]


def test_foreign_card_forbidden(ivanova, row):
    resp = ivanova.get("/emr/patient/10")  # Белова записана к Петрову
    assert resp.status_code == 403 and text("M27") in page(resp)
    resp = ivanova.get(f"/emr/appointment/{OTHER}")
    assert resp.status_code == 403 and text("M28") in page(resp)
    assert save(ivanova, OTHER).status_code == 403 and versions(row, OTHER) == 0
    assert (
        row(
            "SELECT count(*) FROM operation_logs WHERE event_kind = 'ошибка' AND operation_type = 'доступ'"
        )[0]
        == 3
    )
    assert ivanova.get("/emr/patient/1").status_code == 200  # свой пациент открывается
    assert ivanova.get("/emr/patient/999").status_code == 403


def test_version_2_created_version_1_kept(ivanova, row):
    assert text("M32", номер=1) in page(save(ivanova))
    assert row("SELECT status FROM appointments WHERE id = ?", OWN)[0] == "состоялась"
    resp = save(
        ivanova, diagnosis="I10"
    )  # другой диагноз: сначала подтверждение, версии нет
    assert text(
        "M31",
        прежний="J06 Острые инфекции верхних дыхательных путей множественной локализации",
        новый="I10 Эссенциальная (первичная) гипертензия",
    ) in page(resp)
    assert "Да, изменить диагноз" in page(resp) and versions(row) == 1
    resp = save(ivanova, diagnosis="I10", confirm="1", complaints="кашель, одышка")
    assert text("M32", номер=2) in page(resp) and versions(row) == 2
    v1, v2 = [
        row(
            "SELECT complaints, diagnosis_id FROM medical_records WHERE appointment_id = ? AND version_no = ?",
            OWN,
            n,
        )
        for n in (1, 2)
    ]
    assert tuple(v1) == ("кашель", 12) and tuple(v2) == ("кашель, одышка", 3)
    assert (
        versions(row) == 2
        and save(ivanova, diagnosis="I10", complaints="кашель, одышка")
        and versions(row) == 2
    )  # без изменений версии нет
    save(
        ivanova, diagnosis="I10", recommendations="покой"
    )  # диагноз прежний: без подтверждения
    assert versions(row) == 3
    assert "версия 3" in row(
        "SELECT description FROM operation_logs WHERE operation_type = 'исправление' ORDER BY id DESC"
    ).__getitem__(0)
    page_v, page_last = page(ivanova.get("/emr/patient/1?versions=1")), page(
        ivanova.get("/emr/patient/1")
    )
    assert (
        "<td>кашель, одышка</td>" in page_v
        and "<td>кашель, одышка</td>" not in page_last
    )  # версия 2 только в списке версий
    assert (
        page_v.count("<tr>") >= page_last.count("<tr>") + 2
        and "/emr/appointment/10" in page_v
    )


@pytest.mark.parametrize(
    "bad", ["IX", "I10-I15", "Z99.9", "Болезни системы кровообращения"]
)
def test_non_code_diagnosis_rejected(ivanova, row, bad):
    resp = save(ivanova, diagnosis=bad)
    assert text("M30") in page(resp) and versions(row) == 0
    assert row("SELECT status FROM appointments WHERE id = ?", OWN)[0] == "активна"


def test_required_fields_and_status_rules(ivanova, client, login, row):
    assert (
        text("M05", поля="Жалобы, Диагноз")
        in page(save(ivanova, complaints="", diagnosis=""))
        and versions(row) == 0
    )
    client.get("/logout")
    login(client, "dr_smirnov")
    resp = client.get(f"/emr/appointment/{CANCELLED}")
    assert resp.status_code == 409 and text("M29") in page(resp)
    assert save(client, CANCELLED).status_code == 409 and versions(row, CANCELLED) == 0


def test_list_for_date_and_roles(ivanova, client, login):
    body = page(ivanova.get("/emr/today?date=2026-11-09"))
    assert (
        "Сидоров" in body
        and "000101" in body
        and "Кузнецова" not in body
        and "Белова" not in body
    )
    assert "Сидоров" not in page(ivanova.get("/emr/today?date=2026-11-10"))
    assert text("M05", поля="Дата") in page(ivanova.get("/emr/today?date=вчера"))
    client.get("/logout")
    login(client, "patient_sidorov")
    assert (
        client.get("/emr/today").status_code == 403
        and client.get("/emr/patient/1").status_code == 403
    )
