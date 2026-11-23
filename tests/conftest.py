"""Общие фикстуры: свежая копия базы из schema.sql + seed.sql на каждый тест, вход под любой учётной записью."""

import html
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db as dbmod  # noqa: E402
from app import create_app  # noqa: E402

# Тестовое «сегодня»: опорная дата seed.sql (все даты событий считаются от неё) и время, подменяемое в тестах
# (booking/schedule/reports.now_dt = 2026-11-09 08:00). В обычном запуске приложения опорная дата - текущий день.
SEED_TODAY = "2026-11-09"

# Интервалы врача 1 на 2026-11-10 (09:00, 09:20, 10:20), которые тесты используют как заведомо свободные («занять»/«перенести»).
# Начальные данные теперь содержат записи пациентов на весь горизонт (1.8), поэтому в копии базы теста эти интервалы освобождаются:
# сгенерированные записи на них удаляются (на них нет медкарт, назначений и уведомлений), интервал становится «свободен».
TEST_FREE_SLOTS = (505, 506, 510)


@pytest.fixture(scope="session")
def template_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("tpl") / "template.db"
    dbmod.init_db(path, today=SEED_TODAY)
    return path


@pytest.fixture(scope="session")
def passwords():
    """логин -> пароль из seed_accounts.md (открытые пароли хранятся только там)."""
    text = (ROOT / "seed_accounts.md").read_text(encoding="utf-8")
    return dict(re.findall(r"^\| (\w+) \| (\S+) \| [^|]+ \| [^|]+ \|$", text, re.M))


@pytest.fixture
def app(template_db, tmp_path):
    path = tmp_path / "test.db"
    shutil.copy(template_db, path)
    con = dbmod.connect(path)
    try:
        marks = ",".join("?" * len(TEST_FREE_SLOTS))
        con.execute(f"DELETE FROM appointments WHERE slot_id IN ({marks})", TEST_FREE_SLOTS)
        con.execute(f"UPDATE schedule_slots SET state = 'свободен' WHERE id IN ({marks})", TEST_FREE_SLOTS)
    finally:
        con.close()
    return create_app({"TESTING": True, "DATABASE": str(path), "SECRET_KEY": "test"})


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def login(passwords):
    def do(client, name, password=None, follow=False):
        return client.post(
            "/login",
            data={"login": name, "password": password or passwords[name]},
            follow_redirects=follow,
        )

    return do


@pytest.fixture
def row(app):
    """Выполнить SELECT к базе теста и вернуть первую строку."""

    def do(sql, *args):
        con = dbmod.connect(app.config["DATABASE"])
        try:
            return con.execute(sql, args).fetchone()
        finally:
            con.close()

    return do


def page(resp):
    """Текст страницы без HTML-экранирования (для сравнения с текстами сообщений)."""
    return html.unescape(resp.get_data(as_text=True))
