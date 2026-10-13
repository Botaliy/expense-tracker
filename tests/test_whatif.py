from datetime import date, timedelta

import pytest

from app import goals, whatif
from tests.factories import add_expense, session

TODAY = date(2026, 10, 13)


def _coffee():
    # 90 days to today: 6 € coffee every 3 days → 180 € in 90 days, 2 € a day.
    for i in range(0, 90, 3):
        add_expense(TODAY - timedelta(days=i), "Costa", 6, "Кафе/рестораны", product="coffee to go")


def test_scenario_sums_up_the_cut(client):
    _coffee()
    with session() as db:
        full = whatif.scenario(db, "product", "coffee to go", 100, TODAY)
        half = whatif.scenario(db, "store", "costa ", 50, TODAY)  # store names match loosely
    assert full["base"]["monthly"] == pytest.approx(2 * 365 / 12)
    assert full["yearly"] == pytest.approx(2 * 365)
    assert full["five_years"] == pytest.approx(2 * 365 * 5)
    assert half["yearly"] == pytest.approx(365)
    assert full["goals"] == []  # no income set: nothing to say about goals


def test_scenario_brings_goals_closer(client):
    _coffee()
    with session() as db:
        # Usual months: 2000 spent of 2100 income → 100 a month put aside.
        for mon in (7, 8, 9):
            add_expense(date(2026, mon, 15), "Landlord", 2000 - 60, "Жильё/коммуналка")
        goals.set_income(db, 2100, today=date(2026, 7, 1))
        goals.add_goal(db, "Велосипед", 1300, None, saved_before=0, today=TODAY)
        r = whatif.scenario(db, "product", "coffee to go", 100, TODAY)
    (bike,) = r["goals"]
    assert bike["name"] == "Велосипед"
    assert bike["now"] > bike["then"] > 0


def test_months_to():
    assert whatif.months_to(0, 100) == 0
    assert whatif.months_to(250, 100) == 3
    assert whatif.months_to(250, 0) is None


def test_whatif_page(logged_in_client):
    # The page counts back from the real today.
    for i in range(0, 90, 3):
        add_expense(date.today() - timedelta(days=i), "Costa", 6, "Кафе/рестораны", product="coffee to go")
    page = logged_in_client.get("/whatif").text
    assert "Где больше всего набегает" in page and "coffee to go" in page
    page = logged_in_client.get("/whatif", params={"target": "product:coffee to go", "cut": "50"}).text
    assert "Вдвое меньше: coffee to go" in page and "в год" in page
    # Bad input: just the form, no result.
    assert "в год</div>" not in logged_in_client.get("/whatif", params={"target": "nope", "cut": "7"}).text


def test_goals_wait_for_the_ones_before_them(client):
    with session() as db:
        for mon in (7, 8, 9):
            add_expense(date(2026, mon, 15), "Landlord", 1900, "Жильё/коммуналка")
        goals.set_income(db, 2000, today=date(2026, 7, 1))  # 100 a month aside
        goals.add_goal(db, "Первая", 300, date(2027, 1, 1), today=TODAY)
        goals.add_goal(db, "Вторая", 200, None, today=TODAY)
        r = whatif.scenario(db, "category", "Кафе/рестораны", 100, TODAY)
    assert [(g["name"], g["now"]) for g in r["goals"]] == [("Первая", 3), ("Вторая", 5)]
