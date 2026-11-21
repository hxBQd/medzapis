"""Снимки экранов по shots.json (Playwright, Chromium, 1280x800).

Запуск:  python make_screenshots.py [--out shots] [--port 5055]
Сервер поднимается сам: чистая база во временной папке, «сегодня» = 2026-11-09 08:00 (как в scope_mvp.md, раздел 6).
Снимки лежат в shots/ под именами из shots.json. Если шаг не удался, об этом пишется предупреждение,
снимок всё равно делается. Нужен Chromium: python -m playwright install chromium
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TODAY = "2026-11-09"


def serve(port, db_path):
    """Режим сервера: приложение с зафиксированным временем (для воспроизводимых снимков)."""
    from datetime import datetime

    os.environ["MEDZAPIS_DB"] = db_path
    sys.path.insert(0, str(ROOT))
    from blueprints import booking, reports, schedule

    fixed = lambda: datetime(2026, 11, 9, 8, 0)  # noqa: E731
    booking.now_dt = reports.now_dt = schedule.now_dt = fixed
    import db
    from app import create_app

    db.init_db(db_path, today=TODAY)  # база с опорной датой seed = «сегодня» снимков
    create_app().run(port=port, use_reloader=False)


def passwords():
    text = (ROOT / "seed_accounts.md").read_text(encoding="utf-8")
    return dict(re.findall(r"^\| (\w+) \| (\S+) \| [^|]+ \| [^|]+ \|$", text, re.M))


def click(page, label, nth=0):
    page.locator(f"button:has-text('{label}'), a:has-text('{label}')").nth(nth).click()
    page.wait_for_load_state("networkidle")


def goto(page, base, url):
    page.goto(base + url)
    page.wait_for_load_state("networkidle")


# Шаги по снимкам (ключ - имя файла из shots.json). Адреса отчётов и дат заданы в URL: это те же поля формы.
def s01(page, base):
    goto(page, base, "/booking/search")
    page.select_option("select[name=doctor_id]", "1")  # Иванова А. С.
    page.fill("input[name=date_from]", TODAY)
    page.fill("input[name=date_to]", TODAY)
    click(page, "Найти")


def s02(page, base):
    goto(page, base, "/my")
    click(page, "Перенести")
    page.locator("input[name=slot_id]").first.check()
    page.fill("input[name=reason]", "Изменились планы")
    click(page, "Перенести сюда")  # открывается блок подтверждения переноса (S03)


def s03(page, base):
    goto(page, base, "/booking/day")
    click(page, "Показать")
    click(page, "Отменить запись")


def s04(page, base):
    goto(page, base, "/my")
    click(page, "Талон")


def s05(page, base):
    goto(page, base, "/admin/state")
    click(page, "Проверить состояние")
    click(page, "Запустить рассылку напоминаний")


def s06(page, base):
    goto(page, base, "/patients")
    page.fill("input[name=q]", "Сидоров")
    click(page, "Найти")


def s07(page, base):
    goto(page, base, "/my")


def s08(page, base):
    goto(page, base, f"/emr/today?date={TODAY}")
    click(page, "Приём")
    page.fill("textarea[name=complaints]", "кашель, температура 37,5")
    page.fill("input[name=diagnosis]", "I10")
    page.fill(
        "textarea[name=recommendations]", "обильное питьё, повторный приём через 7 дней"
    )
    click(page, "Сохранить запись")
    page.select_option("select[name=service_type_id]", index=0)
    page.fill("input[name=comment]", "натощак")
    click(page, "Добавить назначение")
    page.fill("input[name=result_date]", TODAY)
    page.fill("textarea[name=result_text]", "Показатели в норме")
    click(page, "Внести результат")


def s09(page, base):
    goto(page, base, "/schedule/doctors")


def s10(page, base):
    goto(page, base, "/admin/refs/specialties")
    click(page, "Диагнозы МКБ-10")
    click(page, "Найти")


def s11(page, base):
    goto(page, base, "/schedule")
    click(page, "Изменить расписание")


def s12(page, base):
    goto(page, base, "/schedule")
    click(page, "Показать")


def report(kind, extra=""):
    def step(page, base):
        goto(
            page,
            base,
            f"/reports/{kind}?date_from=2026-11-01&date_to=2026-11-30{extra}",
        )

    return step


def s16(page, base):
    goto(page, base, "/admin/users")


STEPS = {
    "01_s02_search.png": s01,
    "02_s03_reschedule.png": s02,
    "03_s04_cancel_confirm.png": s03,
    "04_s05_ticket.png": s04,
    "05_s18_system.png": s05,
    "06_s06_patients.png": s06,
    "07_s07_my.png": s07,
    "08_s11_visit.png": s08,
    "09_s14_doctors.png": s09,
    "10_s15_refs.png": s10,
    "11_s13_manage.png": s11,
    "12_s12_schedule.png": s12,
    "13_s16_visits.png": report("visits"),
    "14_s16_morbidity.png": report("morbidity", "&level=block"),
    "15_s16_noshow.png": report("noshow"),
    "16_s17_users.png": s16,
}


def wait_server(base):
    for _ in range(50):
        try:
            urllib.request.urlopen(base + "/login", timeout=1)
            return
        except Exception:
            time.sleep(0.2)
    sys.exit("Сервер не запустился")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="shots")
    ap.add_argument("--port", type=int, default=5055)
    args = ap.parse_args()
    from playwright.sync_api import sync_playwright

    shots, pw_map = (
        json.loads((ROOT / "shots.json").read_text(encoding="utf-8")),
        passwords(),
    )
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    base = f"http://127.0.0.1:{args.port}"
    with tempfile.TemporaryDirectory() as tmp:
        server = subprocess.Popen(
            [
                sys.executable,
                __file__,
                "--serve",
                str(args.port),
                str(Path(tmp) / "shots.db"),
            ]
        )
        try:
            wait_server(base)
            with sync_playwright() as p:
                browser = p.chromium.launch()
                for s in shots:
                    name = Path(s["file"]).name
                    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                    page = ctx.new_page()
                    try:
                        goto(page, base, "/login")
                        page.fill("input[name=login]", s["login"])
                        page.fill("input[name=password]", pw_map[s["login"]])
                        click(page, "Войти")
                        STEPS[name](page, base)
                    except Exception as exc:  # снимок делается в любом случае
                        print(f"! {name}: {str(exc).splitlines()[0]}")
                    page.screenshot(path=str(out / name), full_page=False)
                    print("снимок", out / name)
                    ctx.close()
                browser.close()
        finally:
            server.terminate()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--serve":
        serve(int(sys.argv[2]), sys.argv[3])
    else:
        main()
