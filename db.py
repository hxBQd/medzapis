"""Работа с SQLite: соединение, создание базы, журнал операций."""

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, time
from pathlib import Path

from flask import current_app, g

import seed_appointments

DB_DIR = Path(__file__).resolve().parent / "db"


def connect(path):
    """Новое соединение: автокоммит (транзакции явные), внешние ключи включены."""
    con = sqlite3.connect(str(path), isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


@contextmanager
def transaction():
    """BEGIN IMMEDIATE ... COMMIT; при исключении ROLLBACK (одно изменение - одна транзакция)."""
    con = get_db()
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


def init_db(path, today=None, now=None):
    """Создать базу из db/schema.sql и db/seed.sql, если в файле ещё нет таблиц, и записи пациентов (seed_appointments, 1.8).

    today - опорная дата начальных данных (ГГГГ-ММ-ДД, строка или date). По умолчанию None: текущий день СУБД
    (date('now', 'localtime') - тот же локальный день, что и datetime.now() приложения); он вычисляется один раз
    и используется и в seed.sql, и в генерации записей. Явная дата нужна только тестам и демонстрационным сборкам.
    now - момент сборки (datetime или 'ГГГГ-ММ-ДД ЧЧ:ММ:СС'): записи, чьё время уже наступило, закрываются как
    состоялась/неявка. По умолчанию текущее время СУБД; при явной today без now - 08:00 этого дня (время, которое подменяют тесты).
    """
    if today is not None:
        today = (today if isinstance(today, date) else date.fromisoformat(today)).isoformat()
    if now is not None and not isinstance(now, datetime):
        now = datetime.strptime(now, "%Y-%m-%d %H:%M:%S")
    con = connect(path)
    try:
        if (
            con.execute(
                "SELECT count(*) FROM sqlite_master WHERE type = 'table'"
            ).fetchone()[0]
            == 0
        ):
            con.executescript((DB_DIR / "schema.sql").read_text(encoding="utf-8"))
            if now is None:
                if today is None:
                    now = datetime.strptime(
                        con.execute("SELECT datetime('now', 'localtime')").fetchone()[0],
                        "%Y-%m-%d %H:%M:%S",
                    )
                else:
                    now = datetime.combine(date.fromisoformat(today), time(8, 0))
            if today is None:
                today = now.date().isoformat()
            # seed.sql создаёт seed_ctx сам (CREATE ... IF NOT EXISTS); готовая таблица задаёт единое «сегодня» seed и записей.
            con.execute("CREATE TEMP TABLE seed_ctx (today TEXT NOT NULL)")
            con.execute("INSERT INTO seed_ctx (today) VALUES (?)", (today,))
            con.executescript((DB_DIR / "seed.sql").read_text(encoding="utf-8"))
            seed_appointments.generate(con, today, now)
            con.execute("PRAGMA foreign_keys = ON")
            if con.execute("PRAGMA foreign_key_check").fetchall():
                raise RuntimeError(
                    "foreign_key_check: нарушены внешние ключи после seed"
                )
    finally:
        con.close()


def log_op(
    user_id,
    event_kind,
    operation_type,
    object_name=None,
    object_id=None,
    description="",
    con=None,
):
    """Строка в operation_logs (event_kind: операция, событие, ошибка). Журнал неизменяем (триггеры схемы)."""
    (con or get_db()).execute(
        "INSERT INTO operation_logs (user_id, logged_at, event_kind, operation_type, object_name, object_id, description)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            user_id,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            event_kind,
            operation_type,
            object_name,
            object_id,
            description,
        ),
    )
