from datetime import date

import pytest

from app import goals
from tests.factories import add_expense, session

TODAY = date(2026, 10, 13)


def _setup(db):
    goals.set_income(db, 3000, today=date(2026, 8, 5))
    trip = goals.add_goal(db, "Отпуск", 2000, date(2026, 12, 1), today=date(2026, 8, 5))
    laptop = goals.add_goal(db, "Ноутбук", 1500, None, saved_before=300, today=date(2026, 9, 1))
    add_expense(date(2026, 8, 10), "Lidl", 2000)
    add_expense(date(2026, 9, 10), "Lidl", 2500)
    add_expense(date(2026, 10, 2), "Lidl", 1000)
    return trip, laptop


def test_pool_fills_nearest_deadline_first(client):
    with session() as db:
        _setup(db)
        r = goals.report(db, TODAY)

    # August saved 1000, September 500; October isn't over yet.
    assert r["pool"] == 1500 and r["months_counted"] == 2
    trip, laptop = r["goals"]
    assert (trip.goal.name, trip.have, trip.months_left) == ("Отпуск", 1500, 3)
    assert trip.per_month == pytest.approx(500 / 3)  # October, November, December
    assert (laptop.goal.name, laptop.have, laptop.per_month) == ("Ноутбук", 300, None)
    assert r["allowance"] == pytest.approx(3000 - 500 / 3)
    assert r["left_this_month"] == pytest.approx(3000 - 500 / 3 - 1000)


def test_income_change_keeps_earlier_months(client):
    with session() as db:
        _setup(db)
        goals.set_income(db, 4000, today=TODAY)
        r = goals.report(db, TODAY)
    assert r["pool"] == 1500  # August and September still at 3000
    assert r["income"] == 4000


def test_reached_goal_leaves_the_pool_when_closed(client):
    with session() as db:
        _setup(db)
        bike = goals.add_goal(db, "Велосипед", 400, date(2026, 10, 1), today=TODAY)
        r = goals.report(db, TODAY)
        assert [(line.goal.name, line.have) for line in r["goals"]] == [
            ("Велосипед", 400), ("Отпуск", 1100), ("Ноутбук", 300),
        ]
        assert r["goals"][0].reached
        goals.mark_done(db, bike.id)
        r = goals.report(db, TODAY)
    assert r["pool"] == 1100
    assert [(line.goal.name, line.have) for line in r["goals"]] == [("Отпуск", 1100), ("Ноутбук", 300)]


def test_goals_page_and_dashboard(logged_in_client):
    page = logged_in_client.get("/goals").text
    assert "укажи доход в месяц" in page

    logged_in_client.post("/goals/income", data={"amount": "3 000"})
    logged_in_client.post("/goals", data={"name": "Отпуск", "target": "1 200", "deadline": f"{date.today():%Y-%m}"})
    page = logged_in_client.get("/goals").text
    assert "Отпуск" in page and "по 1 200 € в месяц" in page
    assert "1 800 €" in page  # 3000 − 1200 a month left to spend

    dashboard = logged_in_client.get("/dashboard").text
    assert 'href="/goals"' in dashboard and "можно ещё 1 800 € в этом месяце" in dashboard

    with session() as db:
        goal_id = goals.report(db)["goals"][0].goal.id
    logged_in_client.post(f"/goals/{goal_id}/delete")
    assert "из 1\u00a0200\u00a0€" not in logged_in_client.get("/goals").text
    assert logged_in_client.post("/goals", data={"name": "X", "target": "10", "deadline": "soon"}).status_code == 400
