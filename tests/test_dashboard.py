import io
from unittest.mock import patch

from app.schemas import ExtractedLineItem, ExtractedReceipt


def test_dashboard_aggregates_by_category(logged_in_client):
    extraction = ExtractedReceipt(
        store_name="Магазин",
        purchase_date="2026-08-05",
        currency="EUR",
        total_amount=150.0,
        items=[
            ExtractedLineItem(description="Молоко", amount=100.0, category="Продукты"),
            ExtractedLineItem(description="Такси", amount=50.0, category="Транспорт"),
        ],
    )
    with patch("app.receipts.extract_receipt_data", return_value=extraction):
        logged_in_client.post(
            "/receipts",
            files={"file": ("r.jpg", io.BytesIO(b"x"), "image/jpeg")},
        )

    resp = logged_in_client.get("/dashboard", params={"month": "2026-08"})
    assert resp.status_code == 200
    assert "Продукты" in resp.text
    assert "Транспорт" in resp.text
    assert "150\u00a0€" in resp.text


def test_dashboard_empty_month(logged_in_client):
    resp = logged_in_client.get("/dashboard", params={"month": "2020-01"})
    assert resp.status_code == 200
    assert "Нет данных" in resp.text


def test_dashboard_includes_expense_without_purchase_date(logged_in_client):
    from datetime import date

    logged_in_client.post(
        "/expenses",
        data={"description": "Без даты", "amount": "77", "category": "Прочее"},
    )
    resp = logged_in_client.get(
        "/dashboard", params={"month": date.today().strftime("%Y-%m")}
    )
    assert "Без даты" in resp.text
    assert "77\u00a0€" in resp.text


def test_dashboard_invalid_month_falls_back(logged_in_client):
    for bad in ("abc", "2026-13", "2026"):
        resp = logged_in_client.get("/dashboard", params={"month": bad})
        assert resp.status_code == 200


def _add(client, amount, category, day, description="Трата"):
    client.post(
        "/expenses",
        data={
            "description": description,
            "amount": amount,
            "category": category,
            "purchase_date": day.isoformat(),
        },
    )


def test_dashboard_months_chart_and_category_deltas(logged_in_client):
    from datetime import date

    _add(logged_in_client, "1000", "Продукты", date(2026, 7, 5))
    _add(logged_in_client, "3000", "Продукты", date(2026, 8, 5))
    _add(logged_in_client, "500", "Кафе/рестораны", date(2026, 8, 6))
    _add(logged_in_client, "2000", "Продукты", date(2026, 9, 5))
    _add(logged_in_client, "700", "Кафе/рестораны", date(2026, 9, 6))
    _add(logged_in_client, "300", "Техника", date(2026, 9, 7))

    page = logged_in_client.get("/dashboard", params={"month": "2026-09"}).text

    # Six columns ending with the selected month, which is marked current.
    for short in ("апр", "май", "июн", "июл", "авг", "сен"):
        assert f">{short}<" in page
    assert 'aria-label="Август 2026: 3 500 €"' in page  # striptags normalises spaces
    assert 'aria-current="page"' in page
    # Per-category change vs the usual (average of July and August).
    assert "как обычно" in page  # Продукты: 2000 against (1000 + 3000) / 2
    assert "↑ +450\u00a0€ к обычному" in page  # Кафе: 700 against 500 / 2
    assert "обычно не бывает" in page  # Техника
    assert page.count('class="usual"') == 2
    assert '<details class="cat hot">' in page  # Кафе is well above usual
    # Where the month went, as one strip under the total.
    assert 'aria-label="Продукты 67%, Кафе/рестораны 23%, Техника 10%"' in page


def test_dashboard_flags_category_above_usual(logged_in_client):
    from datetime import date

    from tests.factories import add_expense, months_back

    today = date.today()
    for n in (1, 2):
        y, m = months_back(today, n)
        add_expense(date(y, m, 1), "Wolt", 40, "Кафе/рестораны")
    add_expense(today.replace(day=1), "Wolt", 200, "Кафе/рестораны")

    page = logged_in_client.get("/dashboard").text
    assert "Обрати внимание" in page and "при обычных" in page


def test_monthly_totals_and_ticks():
    from app.stats import nice_ticks
    from app.templating import compact_number

    assert nice_ticks(0) == [0]
    assert nice_ticks(10805.4) == [0, 5000, 10000, 15000]
    assert nice_ticks(870) == [0, 250, 500, 750, 1000]
    assert [compact_number(t) for t in (0, 750, 2500, 20000)] == ["0", "750", "2,5\u00a0тыс", "20\u00a0тыс"]


def test_forecast_against_three_month_average(logged_in_client):
    from datetime import date
    from unittest.mock import patch

    from app.database import SessionLocal
    from app.stats import month_forecast

    _add(logged_in_client, "300", "Продукты", date(2026, 9, 3))
    for day in (date(2026, 6, 5), date(2026, 7, 5), date(2026, 8, 5)):
        _add(logged_in_client, "600", "Продукты", day)

    with patch("app.stats.date") as fake_date, SessionLocal() as db:
        fake_date.today.return_value = date(2026, 9, 10)
        fake_date.side_effect = lambda *a, **kw: date(*a, **kw)
        fc = month_forecast(db, 2026, 9, 300)
        other_month = month_forecast(db, 2026, 8, 600)

    # The usual 600 lands on the 5th: nothing usually follows, so 300 it stays.
    assert fc["projected"] == 300
    assert fc["average"] == 600
    assert fc["months_averaged"] == 3
    assert other_month is None  # past months have no forecast


def test_projection_keeps_one_off_payments_and_follows_pace(client):
    from datetime import date

    from app.stats import category_projections
    from tests.factories import add_expense, session

    for mon in (7, 8, 9):
        add_expense(date(2026, mon, 1), "Landlord", 900, "Жильё/коммуналка")
        for day in range(2, 31, 4):  # ~8 café visits a month, 20 € each
            add_expense(date(2026, mon, day), "Costa", 20, "Кафе/рестораны")
    add_expense(date(2026, 10, 1), "Landlord", 900, "Жильё/коммуналка")
    for day in (2, 4, 6, 8, 10, 12):  # twice the usual pace so far
        add_expense(date(2026, 10, day), "Costa", 20, "Кафе/рестораны")

    with session() as db:
        p = category_projections(db, date(2026, 10, 13))

    assert p["Жильё/коммуналка"] == 900  # not 900 / 13 × 31
    # Usual: 60 by the 13th (2nd, 6th, 10th), 160 in all; this month 120 so far → pace 2.
    assert p["Кафе/рестораны"] == 120 + (160 - 60) * 2


def test_projection_without_history_is_a_straight_line(client):
    from datetime import date

    from app.stats import category_projections
    from tests.factories import add_expense, session

    add_expense(date(2026, 10, 2), "Lidl", 100, "Продукты")
    with session() as db:
        assert category_projections(db, date(2026, 10, 10)) == {"Продукты": 100 / 10 * 31}
        assert category_projections(db, date(2026, 10, 3)) is None  # too early to tell


def test_top_items_and_places(logged_in_client):
    from datetime import date

    from app.database import SessionLocal
    from app.stats import month_bounds, top_items, top_places

    for amount, store in (("80", "Lidl"), ("20", "LIDL "), ("300", "MediaMarkt"), ("5", "Café")):
        logged_in_client.post(
            "/expenses",
            data={
                "description": f"Покупка {amount}",
                "amount": amount,
                "category": "Прочее",
                "purchase_date": date(2026, 9, 5).isoformat(),
                "store_name": store,
            },
        )
    start, end = month_bounds(2026, 9)
    with SessionLocal() as db:
        items = top_items(db, start, end, limit=2)
        places = top_places(db, start, end)

    assert [i["amount"] for i in items] == [300, 80]
    assert [(p["name"].lower(), p["visits"], p["amount"]) for p in places] == [
        ("mediamarkt", 1, 300),
        ("lidl", 2, 100),  # different spelling, one place
        ("café", 1, 5),
    ]

    page = logged_in_client.get("/dashboard", params={"month": "2026-09"}).text
    assert "Самые крупные покупки" in page
    assert "Где тратил больше всего" in page
    assert "2 чека" in page


def test_dashboard_kept_until_something_is_written(logged_in_client):
    from datetime import date

    from app import page_cache

    month = date.today().strftime("%Y-%m")
    first = logged_in_client.get("/dashboard", params={"month": month})
    with patch("app.routers.dashboard._render") as render:
        again = logged_in_client.get("/dashboard", params={"month": month})
    render.assert_not_called()
    assert again.text == first.text

    version = page_cache.version()
    logged_in_client.post(
        "/expenses",
        data={"description": "После кэша", "amount": "12", "category": "Прочее"},
    )
    assert page_cache.version() > version
    assert "После кэша" in logged_in_client.get("/dashboard", params={"month": month}).text


def test_page_built_during_a_write_is_not_kept():
    from app import page_cache

    before = page_cache.version()
    page_cache._bump()
    page_cache.put("key", before, b"old")
    assert page_cache.get("key") is None
