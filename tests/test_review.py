from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app import review
from tests.factories import add_expense, session


def _response(content, stop_reason):
    return SimpleNamespace(
        content=content, stop_reason=stop_reason, model="claude-sonnet-5",
        usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_creation_input_tokens=0, cache_read_input_tokens=0),
    )


def _history(client):
    # Cafés: 50 € a month in June and July, then 150 € in August.
    for mon in (6, 7):
        add_expense(date(2026, mon, 10), "Wolt", 50, "Кафе/рестораны")
        add_expense(date(2026, mon, 12), "Lidl", 200, "Продукты")
    for day in (3, 5, 9, 15):
        add_expense(date(2026, 8, day), "Costa", 37.5, "Кафе/рестораны", product="coffee to go")
    add_expense(date(2026, 8, 12), "Lidl", 180, "Продукты")


def test_digest_compares_with_usual(client):
    _history(client)
    with session() as db:
        text = review.digest(db, 2026, 8, today=date(2026, 10, 1))
    assert "previous 2 month(s)" in text
    assert "- Кафе/рестораны: 150.00 | 50.00 | x3.00" in text
    assert "- Продукты: 180.00 | 200.00 | x0.90" in text
    assert "- coffee to go: 4x, 150.00 | 0.0x, 0.00" in text
    assert "In progress" not in text


def test_digest_compares_month_in_progress_with_same_days(client):
    _history(client)
    with session() as db:
        # On the 11th, June's and July's cafés (the 10th) count, their groceries (the 12th) don't yet.
        text = review.digest(db, 2026, 8, today=date(2026, 8, 11))
    assert "In progress: day 11 of 31" in text
    assert "- Кафе/рестораны: 112.50 | 50.00 | x2.25" in text
    assert "- Продукты: 0.00 | 200.00" not in text and "| 0.00 | -" not in text


def test_review_button_generates_and_stores(logged_in_client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    get_settings.cache_clear()
    _history(logged_in_client)

    page = logged_in_client.get("/dashboard", params={"month": "2026-08"}).text
    assert "Разобрать месяц" in page

    final = SimpleNamespace(type="text", text="Кафе втрое дороже обычного.\n**Совет**\n- Варить кофе дома: ~100 €")
    claude = MagicMock()
    claude.messages.create.return_value = _response([final], "end_turn")
    with patch("app.ask.Anthropic", return_value=claude):
        part = logged_in_client.post("/dashboard/review", params={"month": "2026-08"}).text

    assert "<p>Кафе втрое дороже обычного.</p>" in part and "<li>Варить кофе дома: ~100 €</li>" in part
    prompt = claude.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "Кафе/рестораны: 150.00 | 50.00" in prompt

    # Shown again without another call, and flagged once the month's receipts change.
    page = logged_in_client.get("/dashboard", params={"month": "2026-08"}).text
    assert "Кафе втрое дороже обычного." in page and "Обновить" in page
    assert "после разбора чеки менялись" not in page
    add_expense(date(2026, 8, 20), "Wolt", 20, "Кафе/рестораны")
    assert "после разбора чеки менялись" in logged_in_client.get("/dashboard", params={"month": "2026-08"}).text
    assert claude.messages.create.call_count == 1

    from app.models import ApiCall

    with session() as db:
        assert [c.purpose for c in db.query(ApiCall)] == ["review"]


def test_review_error_keeps_old_text(logged_in_client):
    _history(logged_in_client)
    part = logged_in_client.post("/dashboard/review", params={"month": "2026-08"}).text
    assert "ANTHROPIC_API_KEY" in part and "Разобрать месяц" in part
