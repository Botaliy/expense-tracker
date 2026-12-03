import re
from datetime import date, datetime, timedelta

from app import report
from tests.factories import add_expense, session

TODAY = date(2026, 12, 3)


def _two_months():
    # October
    add_expense(date(2026, 10, 1), "Landlord", 1000, "Жильё/коммуналка", product="rent")
    add_expense(date(2026, 10, 5), "Lidl", 300, "Продукты")
    add_expense(date(2026, 10, 6), "Costa", 100, "Кафе/рестораны")
    add_expense(date(2026, 10, 9), "MediaMarkt", 400, "Техника", product="laptop")
    # November
    add_expense(date(2026, 11, 1), "Landlord", 1000, "Жильё/коммуналка", product="rent")
    add_expense(date(2026, 11, 3), "Insurer", 600, "Авто", product="insurance")
    add_expense(date(2026, 11, 5), "Lidl", 200, "Продукты")
    for day in (2, 9, 16, 23):
        add_expense(date(2026, 11, day), "Costa", 75, "Кафе/рестораны", product="coffee to go")


def test_month_report_sets_annual_payments_apart(client):
    _two_months()
    with session() as db:
        p = report.month_period("2026-11", TODAY)
        plain = report.build(db, p, TODAY)
        report.set_annual(db, "insurance", True)
        r = report.build(db, p, TODAY)

    assert plain["annual_total"] == 0 and plain["regular"] == plain["total"]
    # Insurance counted in Авто as growth until it's marked annual.
    assert "Авто" in [g["category"] for g in plain["growing"]]

    assert r["total"] == 1000 + 600 + 200 + 300
    assert r["delta_pct"] == round((2100 / 1800 - 1) * 100)
    assert r["annual_total"] == 600 and r["annual_per_month"] == 50
    assert r["regular"] == 1500 and r["fixed"] == 1000 and r["everyday"] == 500
    assert [g["category"] for g in r["growing"]] == ["Кафе/рестораны"]
    assert (r["growing"][0]["prev"], r["growing"][0]["amount"]) == (100, 300)
    assert [t["values"] for t in r["trend"]][-2:] == [[100], [300]]
    assert [(g["category"], g["amount"]) for g in r["good"]] == [("Техника", 0), ("Продукты", 200)]
    assert r["habits"] == [{"product": "coffee to go", "times": 4, "amount": 300}]
    assert r["categories"][0] == {"category": "Жильё/коммуналка", "amount": 1000, "prev": 1000}
    assert r["goal"] is None  # no goals set


def test_empty_month(client):
    with session() as db:
        r = report.build(db, report.month_period("2026-11", TODAY), TODAY)
    assert r["total"] == 0


def test_share_links_expire_and_revoke(client):
    now = datetime(2026, 12, 3, 12, 0)
    with session() as db:
        link = report.create_link(db, "2026-11", now)
        assert report.find(db, link.token, now) is not None
        assert report.find(db, link.token, now + timedelta(days=report.SHARE_DAYS)) is None
        assert report.find(db, "nope", now) is None
        assert [lk.id for lk in report.links(db, "2026-11", now)] == [link.id]
        report.revoke(db, link.id)
        assert report.find(db, link.token, now) is None


def test_report_page_and_public_link(logged_in_client, client):
    _two_months()
    page = logged_in_client.get("/report", params={"month": "2026-11"})
    assert page.status_code == 200 and "Ноябрь 2026" in page.text and "Годовые платежи" in page.text

    logged_in_client.post("/report/annual", data={"month": "2026-11", "product": "insurance", "annual": "true"})
    assert "✓ годовой" in logged_in_client.get("/report", params={"month": "2026-11"}).text

    logged_in_client.post("/report/share", data={"month": "2026-11"})
    page = logged_in_client.get("/report", params={"month": "2026-11"}).text
    token = re.search(r'data-path="/r/([^"]+)"', page).group(1)

    logged_in_client.post("/logout")
    public = client.get(f"/r/{token}")
    assert public.status_code == 200
    assert public.headers["x-robots-tag"] == "noindex, nofollow"
    assert "Отчёт о тратах" in public.text and "Ноябрь 2026" in public.text
    assert "/report/annual" not in public.text and "Поделиться" not in public.text
    assert '<div class="tabbar">' not in public.text
    assert client.get("/r/wrong-token").status_code == 404
    assert client.get("/report", follow_redirects=False).status_code == 303


def test_revoked_link_stops_working(logged_in_client):
    logged_in_client.post("/report/share", data={"month": "2026-11"})
    with session() as db:
        link = report.links(db, "2026-11")[0]
    logged_in_client.post(f"/report/share/{link.id}/delete", data={"month": "2026-11"})
    assert logged_in_client.get(f"/r/{link.token}").status_code == 404
