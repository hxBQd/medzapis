"""Работа с SQLite: соединение, создание базы, журнал операций."""

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from flask import current_app, g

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


def init_db(path, today=None):
    """Создать базу из db/schema.sql и db/seed.sql, если в файле ещё нет таблиц.

    today - опорная дата начальных данных (ГГГГ-ММ-ДД, строка или date). По умолчанию None: seed.sql сам берёт
    текущий день СУБД (date('now', 'localtime')). Явная дата нужна только тестам и демонстрационным сборкам.
    """
    if today is not None:
        today = (today if isinstance(today, date) else date.fromisoformat(today)).isoformat()
    con = connect(path)
    try:
        if (
            con.execute(
                "SELECT count(*) FROM sqlite_master WHERE type = 'table'"
            ).fetchone()[0]
            == 0
        ):
            con.executescript((DB_DIR / "schema.sql").read_text(encoding="utf-8"))
            if today is not None:
                # seed.sql создаёт seed_ctx сам (CREATE ... IF NOT EXISTS); готовая таблица подменяет «сегодня».
                con.execute("CREATE TEMP TABLE seed_ctx (today TEXT NOT NULL)")
                con.execute("INSERT INTO seed_ctx (today) VALUES (?)", (today,))
            con.executescript((DB_DIR / "seed.sql").read_text(encoding="utf-8"))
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
