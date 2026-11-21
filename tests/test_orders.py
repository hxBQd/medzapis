"""Тесты 7б: назначение из справочника, результат, отмена статусом без удаления, чужие и закрытые записи."""

import pytest

from messages import text
from tests.conftest import page

# seed: запись 10 – Сидоров к Ивановой, «активна»; назначение 4 – у записи 4 (врач Петров), «назначено»;
# назначение 1 – «выполнено» (запись 2, врач Иванова); запись 12 – Белова к Петрову; запись 14 – «отменена» (Смирнов).
OWN, OTHER, CANCELLED = 10, 12, 14


@pytest.fixture
def ivanova(client, login):
    login(client, "dr_ivanova")
    return client


def rx_count(row, aid=OWN):
    return row("SELECT count(*) FROM prescriptions WHERE appointment_id = ?", aid)[0]


def add_rx(c, aid=OWN, service=1, comment="натощак"):
    return c.post(
        f"/emr/appointment/{aid}/rx",
        data={"service_type_id": service, "comment": comment},
        follow_redirects=True,
    )


def new_rx(c, row):
    add_rx(c)
    return row("SELECT max(id) FROM prescriptions")[0]


def result(c, rid, day="2026-11-10", body="гемоглобин 140 г/л"):
    return c.post(
        f"/emr/rx/{rid}/result",
        data={"result_date": day, "result_text": body},
        follow_redirects=True,
    )


def test_add_prescription(ivanova, row):
    body = page(add_rx(ivanova))
    assert text("M33") in body and "Общий анализ крови" in body and "натощак" in body
    assert tuple(
        row(
            "SELECT service_type_id, status, comment FROM prescriptions ORDER BY id DESC"
        )
    ) == (1, "назначено", "натощак")
    assert (
        "Создано назначение"
        in row(
            "SELECT description FROM operation_logs WHERE object_name = 'prescriptions'"
        )[0]
    )
    assert "Внести результат" in body and "Отменить назначение" in body
    for bad in ("999", "abc", ""):  # вида услуги нет в справочнике
        assert text("M05", поля="Вид услуги") in page(add_rx(ivanova, service=bad))
    assert rx_count(row) == 1


def test_result_completes_prescription_once(ivanova, row):
    rid = new_rx(ivanova, row)
    assert text("M05", поля="Дата результата") in page(
        result(ivanova, rid, day="вчера")
    )
    assert text("M05", поля="Текст результата") in page(result(ivanova, rid, body=" "))
    assert row("SELECT status FROM prescriptions WHERE id = ?", rid)[0] == "назначено"
    assert text("M34") in page(result(ivanova, rid))
    assert row("SELECT status FROM prescriptions WHERE id = ?", rid)[0] == "выполнено"
    assert tuple(
        row(
            "SELECT result_date, result_text FROM examination_results WHERE prescription_id = ?",
            rid,
        )
    ) == ("2026-11-10", "гемоглобин 140 г/л")
    assert text("M35") in page(
        result(ivanova, rid, body="повтор")
    )  # второй результат не создаётся
    assert (
        row("SELECT count(*) FROM examination_results WHERE prescription_id = ?", rid)[
            0
        ]
        == 1
    )
    assert "2026-11-10: гемоглобин 140 г/л" in page(
        ivanova.get(f"/emr/appointment/{OWN}")
    )


def test_cancel_by_status_no_delete(ivanova, row):
    rid = new_rx(ivanova, row)
    assert text("M42") in page(
        ivanova.post(f"/emr/rx/{rid}/cancel", follow_redirects=True)
    )
    assert (
        row("SELECT status FROM prescriptions WHERE id = ?", rid)[0] == "отменено"
        and rx_count(row) == 1
    )
    assert text("M35") in page(
        result(ivanova, rid)
    )  # по отменённому результат не вносится
    assert (
        row("SELECT count(*) FROM examination_results WHERE prescription_id = ?", rid)[
            0
        ]
        == 0
    )
    assert (
        "Статус назначения: отменено"
        in row(
            "SELECT description FROM operation_logs WHERE object_id = ? AND description LIKE '%отменено'",
            rid,
        )[0]
    )
    assert text("M19", статус="отменено") in page(
        ivanova.post(f"/emr/rx/{rid}/cancel", follow_redirects=True)
    )
    done = new_rx(ivanova, row)
    result(ivanova, done)
    assert text("M19", статус="выполнено") in page(
        ivanova.post(f"/emr/rx/{done}/cancel", follow_redirects=True)
    )
    assert row("SELECT status FROM prescriptions WHERE id = ?", done)[0] == "выполнено"


def test_foreign_and_closed_appointments(ivanova, client, login, row):
    before = row("SELECT count(*) FROM examination_results")[0]
    resp = add_rx(ivanova, OTHER)  # запись другого врача
    assert (
        resp.status_code == 403
        and text("M28") in page(resp)
        and rx_count(row, OTHER) == 0
    )
    for url in ("/emr/rx/4/result", "/emr/rx/4/cancel"):  # назначение Петрова
        assert (
            ivanova.post(
                url, data={"result_date": "2026-11-10", "result_text": "x"}
            ).status_code
            == 403
        )
    assert tuple(row("SELECT status FROM prescriptions WHERE id = 4")) == ("назначено",)
    assert row("SELECT count(*) FROM examination_results")[0] == before
    assert ivanova.post("/emr/rx/9999/cancel").status_code == 404
    client.get("/logout")
    login(client, "dr_smirnov")
    resp = add_rx(client, CANCELLED)
    assert (
        resp.status_code == 409
        and text("M29") in page(resp)
        and rx_count(row, CANCELLED) == 0
    )
    client.get("/logout")
    login(client, "patient_sidorov")
    assert (
        add_rx(client).status_code == 403
        and client.post("/emr/rx/1/cancel").status_code == 403
    )
