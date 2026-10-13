"""A month in review: Claude says where the money went and what stood out.

Claude gets a digest the app has already counted (each category against the
usual, places, frequent buys, budgets), so the numbers it quotes come from
here, plus the same read-only ``run_sql`` tool as app.ask to dig into
details ("which cafés?"). The result is stored per month, so the dashboard
shows it again for free; "update" asks for a fresh one.

"Usual" is the average of up to six previous months that have any spending.
For a month still in progress it is scaled to the same day: on the 10th of a
30-day month the usual is a third of a usual month.
"""

import calendar
import json
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import ask, budgets, usage
from app.models import LineItem, MonthReview, Receipt
from app.stats import (
    MONTHS_NOMINATIVE,
    category_totals,
    effective_date,
    month_bounds,
    monthly_totals,
    shift_month,
    top_items,
    top_places,
)

HISTORY_MONTHS = 6
# A product bought at least this often in the month is a habit worth a line.
FREQUENT_BUYS = 3

SYSTEM = (
    "You review one month of the user's spending, like a friend who is good with money: "
    "honest and direct, a little wry when something is plainly overdone, never preachy, "
    "no swearing. Talk to the user as «ты».\n\n"
    "You get a digest the app has already computed; its numbers are correct, use them. "
    "Use the run_sql tool only to look closer at something worth a sentence (what exactly "
    "the café money went on, which store a habit lives in). Don't re-check the digest.\n\n"
    "Write in Russian, about 120-200 words, in this shape:\n"
    "1. One or two plain sentences: how the month went overall compared with the usual.\n"
    "2. **Где ушло больше обычного** — 1-3 bullets, the biggest overspends with numbers "
    "(how much, against what usual, and what drove it if you know).\n"
    "3. **Мелочи, которые набегают** — 0-2 bullets: frequent small buys that add up. "
    "Skip the section if there is nothing notable.\n"
    "4. **Что хорошо** — 0-2 bullets: categories that came in under the usual. Skip if none.\n"
    "5. **Совет** — one concrete thing to try next month, with the money it would save.\n"
    "Each section title is its own line in bold. Bullets start with '- '. "
    "Format money like '1 234,56 €' (round to whole euros above 100). "
    "No tables, no headings with #, no SQL in the text. Rent, utilities and other fixed "
    "payments aren't overspending unless they changed. If the month is still in progress, "
    "judge by the pace so far and say so once.\n\n"
    + ask.SCHEMA
)


def _ratio(spent: float, usual: float) -> str:
    if usual <= 0:
        return "new" if spent > 0 else "-"
    return f"x{spent / usual:.2f}"


def _history_months(db: Session, year: int, mon: int) -> list[tuple[int, int]]:
    """Previous months (up to HISTORY_MONTHS) that have any spending."""
    prev_year, prev_mon = shift_month(year, mon, -1)
    months = monthly_totals(db, prev_year, prev_mon, HISTORY_MONTHS)
    return [(int(m["key"][:4]), int(m["key"][5:])) for m in months if m["total"] > 0]


def _products(db: Session, start: date, end: date) -> dict[str, tuple[int, float]]:
    rows = db.execute(
        select(LineItem.product, func.count(), func.sum(LineItem.amount))
        .join(Receipt, LineItem.receipt_id == Receipt.id)
        .where(effective_date >= start, effective_date < end, LineItem.product.is_not(None))
        .group_by(LineItem.product)
    ).all()
    return {product: (count, amount) for product, count, amount in rows}


def digest(db: Session, year: int, mon: int, today: date | None = None) -> str:
    """What the app knows about the month, as plain text for the prompt."""
    today = today or date.today()
    start, end = month_bounds(year, mon)
    days_in_month = calendar.monthrange(year, mon)[1]
    in_progress = (year, mon) == (today.year, today.month)
    share = today.day / days_in_month if in_progress else 1.0
    if in_progress:
        end = min(end, date.fromordinal(today.toordinal() + 1))

    history = _history_months(db, year, mon)
    n = len(history)
    usual_by_cat: dict[str, float] = {}
    usual_products: dict[str, tuple[float, float]] = {}
    for y, m in history:
        h_start, h_end = month_bounds(y, m)
        for cat, amount in category_totals(db, h_start, h_end):
            usual_by_cat[cat] = usual_by_cat.get(cat, 0.0) + amount / n * share
        for product, (count, amount) in _products(db, h_start, h_end).items():
            c, a = usual_products.get(product, (0.0, 0.0))
            usual_products[product] = (c + count / n * share, a + amount / n * share)

    by_cat = dict(category_totals(db, start, end))
    total = sum(by_cat.values())
    usual_total = sum(usual_by_cat.values())

    title = f"{MONTHS_NOMINATIVE[mon - 1]} {year}"
    lines = [f"Month: {title} ({year:04d}-{mon:02d})."]
    if in_progress:
        lines.append(
            f"In progress: day {today.day} of {days_in_month}. "
            "'Usual' figures below are scaled to the same day of the month."
        )
    if n:
        lines.append(f"'Usual' = average of the previous {n} month(s) with spending.")
    else:
        lines.append("No earlier months to compare with: this is the first month with data.")
    lines.append(f"Total: {total:.2f} EUR; usual {usual_total:.2f} EUR ({_ratio(total, usual_total)}).")

    lines.append("\nCategories (this month | usual | ratio):")
    for cat in sorted(set(by_cat) | set(usual_by_cat), key=lambda c: -max(by_cat.get(c, 0), usual_by_cat.get(c, 0))):
        spent, usual_amount = by_cat.get(cat, 0.0), usual_by_cat.get(cat, 0.0)
        if spent < 1 and usual_amount < 1:
            continue
        lines.append(f"- {cat}: {spent:.2f} | {usual_amount:.2f} | {_ratio(spent, usual_amount)}")

    places = top_places(db, start, end, limit=8)
    if places:
        lines.append("\nPlaces by money (visits, amount):")
        lines += [f"- {p['name']}: {p['visits']} receipts, {p['amount']:.2f}" for p in places]

    frequent = sorted(
        ((p, c, a) for p, (c, a) in _products(db, start, end).items() if c >= FREQUENT_BUYS),
        key=lambda row: -row[2],
    )[:10]
    if frequent:
        lines.append("\nFrequent buys (times this month, amount | usual times, usual amount):")
        for product, count, amount in frequent:
            uc, ua = usual_products.get(product, (0.0, 0.0))
            lines.append(f"- {product}: {count}x, {amount:.2f} | {uc:.1f}x, {ua:.2f}")

    biggest = top_items(db, start, end, limit=5)
    if biggest:
        lines.append("\nBiggest single items:")
        lines += [
            f"- {it['description']} ({it['category']}, {it['store_name'] or 'no store'}, {it['day']}): {it['amount']:.2f}"
            for it in biggest
        ]

    limits = budgets.limits(db)
    if limits:
        lines.append("\nMonthly budgets set by the user (limit | spent):")
        lines += [f"- {cat}: {limit:.2f} | {by_cat.get(cat, 0.0):.2f}" for cat, limit in limits.items()]

    return "\n".join(lines)


def month_spent(db: Session, year: int, mon: int) -> float:
    start, end = month_bounds(year, mon)
    return sum(amount for _, amount in category_totals(db, start, end))


def get(db: Session, year: int, mon: int) -> MonthReview | None:
    return db.scalar(select(MonthReview).where(MonthReview.month == f"{year:04d}-{mon:02d}"))


def generate(db: Session, year: int, mon: int, today: date | None = None) -> MonthReview:
    """Ask Claude for a fresh review and store it, replacing the old one. Raises ask.AskError."""
    today = today or date.today()
    prompt = (
        f"{ask.today_line(today)}\n\nReview this month.\n\n"
        f"{digest(db, year, mon, today)}"
    )
    answer = ask.run_agent(SYSTEM, prompt, usage.REVIEW)

    review = get(db, year, mon) or MonthReview(month=f"{year:04d}-{mon:02d}")
    review.text = answer.text
    review.queries = json.dumps(answer.queries, ensure_ascii=False)
    review.created_at = datetime.now(UTC)
    review.spent = month_spent(db, year, mon)
    db.add(review)
    db.commit()
    return review


def is_stale(review: MonthReview, spent: float) -> bool:
    """Receipts were added or changed since the review was written."""
    return abs(review.spent - spent) >= 0.01
