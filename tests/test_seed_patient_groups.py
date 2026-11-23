"""1.7/1.8: 600 пациентов, четыре группы по правилу id % 20, нормы посещений за горизонт и их ёмкость."""

import sqlite3

# (имя, остатки id % 20, посещений за горизонт от..до)
GROUPS = {
    "редко": (range(0, 5), 0, 3),
    "регулярно": (range(5, 14), 4, 10),
    "часто": (range(14, 18), 15, 25),
    "очень часто": (range(18, 20), 30, 45),
}


def group_of(pid):
    return next(name for name, (rem, _, _) in GROUPS.items() if pid % 20 in rem)


def ids(app):
    con = sqlite3.connect(app.config["DATABASE"])
    try:
        return [r[0] for r in con.execute("SELECT id FROM patients ORDER BY id")]
    finally:
        con.close()


def test_total_is_multiple_of_20_and_ids_are_continuous(app):
    all_ids = ids(app)
    assert len(all_ids) == 600 and len(all_ids) % 20 == 0 and all_ids == list(range(1, 601))


def test_group_shares_are_25_45_20_10(app):
    counts = {name: 0 for name in GROUPS}
    for pid in ids(app):
        counts[group_of(pid)] += 1
    assert counts == {"редко": 150, "регулярно": 270, "часто": 120, "очень часто": 60}
    shares = {name: n / 600 * 100 for name, n in counts.items()}
    assert shares == {"редко": 25, "регулярно": 45, "часто": 20, "очень часто": 10} and sum(shares.values()) == 100
    assert 20 <= shares["редко"] <= 30 and 40 <= shares["регулярно"] <= 50  # допустимые диапазоны из требований


def test_visit_norms_fit_into_schedule_capacity(app):
    """Месячные нормы (минимум и максимум по группам) помещаются в свободные интервалы горизонта."""
    con = sqlite3.connect(app.config["DATABASE"])
    try:
        capacity = con.execute(
            "SELECT COUNT(*) FROM schedule_slots WHERE start_at >= '2026-11-09' AND state <> 'недоступен'"
        ).fetchone()[0]
    finally:
        con.close()
    size = {name: sum(1 for pid in range(1, 601) if group_of(pid) == name) for name in GROUPS}
    low = sum(size[n] * GROUPS[n][1] for n in GROUPS)
    high = sum(size[n] * GROUPS[n][2] for n in GROUPS)
    assert (low, high) == (4680, 8850)
    assert high < capacity  # даже при максимальных нормах интервалов хватает (загрузка < 100%)
