from datetime import date

from app import recap
from tests.factories import add_expense, session

TODAY = date(2026, 10, 13)


def test_periods():
    assert recap.period("month", None, TODAY).key == "2026-09"  # last finished
    assert recap.period("quarter", None, TODAY).key == "2026-Q3"
    assert recap.period("year", None, TODAY).key == "2026"  # the year so far
    q = recap.period("quarter", "2026-Q1", TODAY)
    assert (q.start, q.end, q.title) == (date(2026, 1, 1), date(2026, 4, 1), "Январь — март 2026")
    assert q.shifted(-1).key == "2025-Q4"
    assert recap.period("quarter", "2026-Q7", TODAY).key == "2026-Q3"
    assert recap.nav(recap.period("month", "2026-10", TODAY), TODAY) == {"prev": "2026-09", "next": None}


def _september():
    add_expense(date(2026, 9, 1), "Landlord", 900, "Жильё/коммуналка")  # Tuesday
    for day in (5, 12, 19, 26):  # Saturdays
        add_expense(date(2026, 9, day), "Costa", 6, "Кафе/рестораны", product="coffee to go")
        add_expense(date(2026, 9, day), "Lidl", 60, "Продукты")
    add_expense(date(2026, 9, 12), "MediaMarkt", 250, "Техника")
    add_expense(date(2026, 8, 10), "Lidl", 100, "Продукты")


def test_recap_records_leave_fixed_costs_out(client):
    _september()
    with session() as db:
        r = recap.recap(db, recap.period("month", "2026-09", TODAY), TODAY)
    assert r["total"] == 900 + 4 * 66 + 250
    assert r["top_category"] == ("Техника", 250)  # rent is bigger, but not a choice
    assert r["place"]["name"] in ("Costa", "Lidl") and r["place"]["visits"] == 4
    assert r["product"] == {"name": "coffee to go", "times": 4, "amount": 24}
    assert r["top_day"]["day"] == date(2026, 9, 12) and r["top_day"]["store"] == "MediaMarkt"
    assert r["biggest"]["description"] == "MediaMarkt"
    assert r["weekday"]["name"] == "суббота"
    assert r["streak"] == {"days": 6, "end": date(2026, 9, 11)}  # 6th-11th, the first of three
    assert r["grew"] == ("Техника", 250) and r["shrank"] is None  # Продукты 240 vs 100: grew less


def test_month_in_progress_compares_same_days(client):
    add_expense(date(2026, 9, 5), "Lidl", 100, "Продукты")
    add_expense(date(2026, 9, 20), "Lidl", 500, "Продукты")  # after the 13th: not compared
    add_expense(date(2026, 10, 3), "Lidl", 150, "Продукты")
    with session() as db:
        r = recap.recap(db, recap.period("month", "2026-10", TODAY), TODAY)
    assert r["in_progress"] and r["days"] == 13
    assert r["prev_total"] == 100 and r["delta_pct"] == 50


def test_recap_page(logged_in_client):
    _september()
    page = logged_in_client.get("/recap", params={"period": "month", "key": "2026-09"}).text
    assert "Сентябрь 2026" in page and "Главная категория (кроме жилья и связи)" in page
    assert "Суббота" in page and "coffee to go" in page
    assert "трат нет" in logged_in_client.get("/recap", params={"period": "year", "key": "2020"}).text
    assert logged_in_client.get("/recap", params={"period": "quarter", "key": "junk"}).status_code == 200
