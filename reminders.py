"""Процесс 1.6: напоминания о приёме. За сутки выбрать записи, поставить в очередь (notifications), отправить через шлюз-заглушку.
Шлюзу уходят только контакт и текст (дата, время, врач, кабинет); диагнозы и содержимое карты в уведомления и журнал не попадают.
"""

import os
from datetime import datetime, timedelta

from flask import current_app

from db import log_op, transaction

STAMP = "%Y-%m-%d %H:%M:%S"
DOC_SHORT = "d.last_name || ' ' || substr(d.first_name, 1, 1) || '.' || COALESCE(substr(d.middle_name, 1, 1) || '.', '')"
SELECT = (
    f"SELECT a.id AS appt_id, s.start_at, {DOC_SHORT} AS doctor, r.room_number AS room, "
    "COALESCE(NULLIF(p.phone, ''), NULLIF(p.email, '')) AS contact "
    "FROM appointments a JOIN schedule_slots s ON s.id = a.slot_id JOIN doctors d ON d.id = s.doctor_id "
    "JOIN rooms r ON r.id = s.room_id JOIN patients p ON p.id = a.patient_id "
)


def gateway_available():
    """Режим шлюза: config GATEWAY_MODE, иначе переменная окружения MEDZAPIS_GATEWAY; «down» (или «недоступен») - шлюз не отвечает."""
    mode = current_app.config.get("GATEWAY_MODE") or os.environ.get(
        "MEDZAPIS_GATEWAY", "ok"
    )
    return mode not in ("down", "недоступен")


def gateway_send(contact, message):
    """Имитация шлюза: True - доставлено, False - шлюз недоступен. Реальной отправки нет (N1)."""
    return bool(contact and message) and gateway_available()


def message_text(row):
    start = datetime.strptime(row["start_at"], STAMP)
    return f"Напоминание: приём {start:%d.%m.%Y} в {start:%H:%M}, {row['doctor']}, кабинет {row['room']}."


def label(status, appt_status, start_at, now):
    """Колонка «Напоминание» на S07: статус из очереди; для будущей активной записи без строки в очереди - «ожидает»."""
    if status:
        return status
    return (
        "ожидает"
        if appt_status == "активна" and start_at > now.strftime(STAMP)
        else "—"
    )


def run(now=None):
    """Один запуск рассылки: поставить в очередь записи на завтра («активна»), отправить ожидающие и ошибочные
    (повторная отправка), обновить статусы. -> {'delivered': n, 'queued': k, 'failed': e, 'new': m}.
    """
    now = now or datetime.now()
    stamp, tomorrow = now.strftime(STAMP), (now + timedelta(days=1)).strftime(
        "%Y-%m-%d"
    )
    result = {"delivered": 0, "queued": 0, "failed": 0, "new": 0}
    with transaction() as con:
        for row in con.execute(
            SELECT
            + "WHERE a.status = 'активна' AND substr(s.start_at, 1, 10) = ? AND s.start_at > ? "
            "AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.appointment_id = a.id)",
            (tomorrow, stamp),
        ).fetchall():
            if row["contact"]:  # без телефона и e-mail напоминание поставить некуда
                con.execute(
                    "INSERT INTO notifications (appointment_id, contact, message_text, scheduled_at, status) VALUES (?, ?, ?, ?, 'ожидает')",
                    (row["appt_id"], row["contact"], message_text(row), stamp),
                )
                result["new"] += 1
        for n in con.execute(
            "SELECT n.id, n.contact, n.message_text FROM notifications n JOIN appointments a ON a.id = n.appointment_id "
            "JOIN schedule_slots s ON s.id = a.slot_id WHERE n.status IN ('ожидает', 'ошибка') "
            "AND a.status = 'активна' AND s.start_at > ? ORDER BY n.id",
            (stamp,),
        ).fetchall():
            ok = gateway_send(n["contact"], n["message_text"])
            con.execute(
                "UPDATE notifications SET status = ?, status_at = ? WHERE id = ?",
                ("доставлено" if ok else "ошибка", stamp, n["id"]),
            )
            result["delivered" if ok else "failed"] += 1
            if not ok:
                log_op(
                    None,
                    "ошибка",
                    "отправка",
                    "notifications",
                    n["id"],
                    "Шлюз уведомлений недоступен, напоминание оставлено в очереди",
                    con,
                )
        result["queued"] = con.execute(
            "SELECT count(*) FROM notifications WHERE status = 'ожидает'"
        ).fetchone()[0]
        log_op(
            None,
            "операция",
            "рассылка",
            "notifications",
            None,
            f"Рассылка напоминаний: поставлено в очередь {result['new']}, доставлено {result['delivered']}, с ошибкой {result['failed']}",
            con,
        )
    return result
