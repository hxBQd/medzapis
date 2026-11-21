"""Тесты S04 (список записей дня, явка, отмена) и кнопки рассылки на S18."""

from datetime import datetime

import pytest

from blueprints import booking
from messages import text
from tests.conftest import page


@pytest.fixture
def clock(monkeypatch):
    t = [datetime(2026, 11, 9, 8, 0)]
    monkeypatch.setattr(booking, "now_dt", lambda: t[0])
    return t


def test_day_list_filters_and_buttons(client, login, clock):
    login(client, "registrar")
    body = page(client.get("/booking/day"))  # по умолчанию «сегодня» = 2026-11-09
    assert (
        "Сидоров" in body
        and "Кузнецова" in body
        and "Отменить запись" in body
        and "Пришёл" in body
    )
    only = page(client.get("/booking/day?doctor_id=1"))
    assert "Сидоров" in only and "Кузнецова" not in only
    cancelled = page(client.get("/booking/day?status=отменена"))
    assert (
        "Попова" in cancelled
        and "Сидоров" not in cancelled
        and "Пришёл" not in cancelled
    )


def test_day_roles(client, login):
    assert client.get("/booking/day").status_code == 302
    login(client, "patient_sidorov")
    assert client.get("/booking/day").status_code == 403


def test_day_attendance_and_cancel(client, login, clock, row):
    login(client, "registrar")
    resp = client.post(
        "/booking/10/attendance", data={"result": "present"}, follow_redirects=True
    )
    assert row("SELECT status FROM appointments WHERE id = 10")[0] == "явился"
    assert "явился" in page(client.get("/booking/day"))
    ask = page(client.post("/booking/11/cancel"))
    assert "Да, отменить запись" in ask
    client.post("/booking/11/cancel", data={"confirm": "yes"})
    assert row("SELECT status FROM appointments WHERE id = 11")[0] == "отменена"


def test_reminders_button(client, login, clock, row, app):
    login(client, "admin")
    assert "Запустить рассылку напоминаний" in page(client.get("/admin/state"))
    body = page(client.post("/admin/reminders", follow_redirects=True))
    assert "Рассылка выполнена: доставлено – " in body
    assert row("SELECT status FROM notifications WHERE id = 6")[0] == "доставлено"
    app.config["GATEWAY_MODE"] = "down"
    row("SELECT 1")
    body = page(client.post("/admin/reminders", follow_redirects=True))
    assert text("M49") in body
    client.get("/logout")
    login(client, "registrar")
    assert client.post("/admin/reminders").status_code == 403
