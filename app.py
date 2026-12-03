"""Фабрика приложения АИС «МедЗапись»: create_app, подключение модулей, команда init-db."""

import importlib
import os
from datetime import timedelta
from pathlib import Path

import click
from flask import Flask

import auth
import db

ROOT = Path(__file__).resolve().parent
# Модули с экранами; каждый отдаёт Blueprint bp (и, по желанию, init_app(app) для команд CLI).
# Отсутствующий модуль пропускается, чтобы ядро работало до готовности остальных.
# blueprints.emr_orders (назначения и результаты) здесь намеренно не указан: файл существует, но его Blueprint
# регистрирует blueprints.emr через init_app(app). Добавлять его в этот список нельзя: повторная регистрация
# даст ValueError («The name 'emr_orders' is already registered»).
BLUEPRINT_MODULES = [
    "blueprints.booking",
    "blueprints.changes",
    "blueprints.patient_area",
    "blueprints.emr",
    "blueprints.schedule",
    "blueprints.reports",
    "blueprints.admin",
    "blueprints.system",
    "blueprints.day",
]


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        DATABASE=os.environ.get("MEDZAPIS_DB", str(ROOT / "instance" / "medzapis.db")),
        SESSION_TIMEOUT=15 * 60,  # 15 * 60 # 5 не удалять - для теста так делаю
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("MEDZAPIS_SECURE_COOKIE") == "1",
    )
    app.config.update(config or {})
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    db.init_db(app.config["DATABASE"])
    app.teardown_appcontext(db.close_db)
    app.register_blueprint(auth.bp)
    for name in BLUEPRINT_MODULES:
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name not in (name, name.split(".")[0]):
                raise
            continue
        app.register_blueprint(module.bp)
        if hasattr(module, "init_app"):
            module.init_app(app)

    @app.cli.command("init-db")
    @click.option(
        "--force", is_flag=True, help="удалить существующую базу и создать заново"
    )
    @click.option(
        "--today",
        help="опорная дата начальных данных ГГГГ-ММ-ДД (для демонстрации; по умолчанию - текущий день)",
    )
    def init_db_command(force, today):
        path = Path(app.config["DATABASE"])
        if force and path.exists():
            path.unlink()
        try:
            db.init_db(path, today=today)
        except ValueError:
            raise click.BadParameter("ожидается дата ГГГГ-ММ-ДД", param_hint="--today")
        click.echo(f"База готова: {path}")

    return app
