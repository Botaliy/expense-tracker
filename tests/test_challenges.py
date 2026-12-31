from datetime import date, timedelta

import pytest

from app import challenges
from tests.factories import add_expense, session

START = date(2026, 10, 5)


def _cafe_habit(start=START):
    # 90 days before the start: a 9 € café visit every 3 days → 21 € a week.
    for i in range(1, 91, 3):
        add_expense(start - timedelta(days=i), "Costa", 9, "Кафе/рестораны", product="coffee to go")


def test_week_without_is_won_when_nothing_bought(client):
    _cafe_habit()
    add_expense(START + timedelta(days=2), "Lidl", 40, "Продукты")  # other categories don't count
    with session() as db:
        c = challenges.start(db, "category", "Кафе/рестораны", 7, today=START)
        assert challenges.progress(db, c, START + timedelta(days=3)).state == "active"
        p = challenges.progress(db, c, START + timedelta(days=7))
    assert p.state == "won" and p.spent == 0
    assert p.usual == pytest.approx(9 * 30 / 90 * 7)
    assert p.saved == pytest.approx(21)
    assert [d["state"] for d in p.days] == ["clean"] * 7


def test_first_purchase_breaks_a_week_without(client):
    with session() as db:
        c = challenges.start(db, "product", "coffee to go", 7, today=START)
        add_expense(START + timedelta(days=3), "Costa", 4.5, "Кафе/рестораны", product="coffee to go")
        p = challenges.progress(db, c, START + timedelta(days=4))
    assert p.state == "lost"
    assert p.breaker["store_name"] == "Costa" and p.breaker["amount"] == 4.5
    assert [d["state"] for d in p.days] == ["clean", "clean", "clean", "broken", "clean", "future", "future"]


def test_limit_allows_spending_up_to_it(client):
    with session() as db:
        c = challenges.start(db, "category", "Кафе/рестораны", 14, limit=30, today=START)
        add_expense(START + timedelta(days=1), "Costa", 20, "Кафе/рестораны")
        p = challenges.progress(db, c, START + timedelta(days=5))
        assert p.state == "active" and p.left == 10 and p.days[1]["state"] == "spent"
        add_expense(START + timedelta(days=6), "Wolt", 15, "Кафе/рестораны")
        p = challenges.progress(db, c, START + timedelta(days=7))
    assert p.state == "lost" and p.breaker["store_name"] == "Wolt"


def test_suggestions_skip_busy_and_necessary(client):
    _cafe_habit()
    add_expense(START - timedelta(days=2), "Lidl", 300, "Продукты", product="milk")
    with session() as db:
        found = [(s["kind"], s["target"]) for s in challenges.suggestions(db, START)]
        assert ("product", "coffee to go") in found and ("category", "Кафе/рестораны") in found
        assert ("product", "milk") not in found  # groceries aren't a habit to break
        challenges.start(db, "product", "coffee to go", 7, today=START)
        assert ("product", "coffee to go") not in [
            (s["kind"], s["target"]) for s in challenges.suggestions(db, START)
        ]


def test_challenges_page_and_dashboard(logged_in_client):
    _cafe_habit(date.today())  # the pages look at the last 30 real days
    page = logged_in_client.get("/challenges").text
    assert "Неделя без: coffee to go" in page

    assert logged_in_client.post("/challenges", data={"target": "category:Кафе/рестораны", "days": "7"}).status_code == 200
    page = logged_in_client.get("/challenges").text
    assert "Без: Кафе/рестораны" in page and "день 1 из 7" in page
    assert "Без: Кафе/рестораны" in logged_in_client.get("/dashboard").text

    assert logged_in_client.post("/challenges", data={"target": "category:Нет такой", "days": "7"}).status_code == 400
    assert logged_in_client.post("/challenges", data={"target": "category:Кафе/рестораны", "days": "5"}).status_code == 400


def test_lost_challenge_stays_current_until_its_end(client):
    with session() as db:
        c = challenges.start(db, "category", "Кафе/рестораны", 7, today=START)
        add_expense(START, "Costa", 3, "Кафе/рестораны")
        r = challenges.all_progress(db, START + timedelta(days=2))
        assert [p.state for p in r["current"]] == ["lost"] and r["finished"] == []
        r = challenges.all_progress(db, c.end + timedelta(days=1))
    assert r["current"] == [] and (r["won"], len(r["finished"])) == (0, 1)
