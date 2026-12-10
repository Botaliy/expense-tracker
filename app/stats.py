"""Month-level queries shared by the home feed and the dashboard."""

import calendar
import math
from datetime import date, timedelta

from sqlalchemy import Date, event, func, select
from sqlalchemy.orm import Session

from app.models import LineItem, Receipt

MONTHS_NOMINATIVE = [
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
]
MONTHS_GENITIVE = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]
MONTHS_SHORT = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
MONTHS_DATIVE = [
    "январю", "февралю", "марту", "апрелю", "маю", "июню",
    "июлю", "августу", "сентябрю", "октябрю", "ноябрю", "декабрю",
]

# Receipts where the date couldn't be read (or was left blank) still count,
# attributed to the day they were uploaded.
effective_date = func.coalesce(
    Receipt.purchase_date, func.date(Receipt.uploaded_at), type_=Date
)


def parse_month(value: str | None) -> tuple[int, int]:
    """``YYYY-MM`` → (year, month); anything invalid falls back to this month."""
    today = date.today()
    if value:
        try:
            year, mon = (int(part) for part in value.split("-"))
            date(year, mon, 1)
            return year, mon
        except ValueError:
            pass
    return today.year, today.month


def shift_month(year: int, mon: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (mon - 1) + delta
    return index // 12, index % 12 + 1


def month_nav(year: int, mon: int) -> dict:
    """``YYYY-MM`` keys for the ‹ › arrows; no "next" past the current month."""
    today = date.today()
    prev_year, prev_mon = shift_month(year, mon, -1)
    next_year, next_mon = shift_month(year, mon, 1)
    return {
        "prev": f"{prev_year:04d}-{prev_mon:02d}",
        "next": (
            f"{next_year:04d}-{next_mon:02d}"
            if date(next_year, next_mon, 1) <= today
            else None
        ),
    }


def month_bounds(year: int, mon: int) -> tuple[date, date]:
    """Half-open range [first day, first day of next month)."""
    next_year, next_mon = shift_month(year, mon, 1)
    return date(year, mon, 1), date(next_year, next_mon, 1)


# ---------- per-session memo ----------
# One dashboard asks for the same totals many times over (the month, the
# forecast, budgets, goals and the "usual" each go through the same months).
# Within a session they're computed once; any write in it starts afresh.

_MEMO = "stats_memo"


def _memo(db: Session, key: tuple, compute):
    cache = db.info.setdefault(_MEMO, {})
    if key not in cache:
        cache[key] = compute()
    return cache[key]


def _forget(session: Session, *_args) -> None:
    session.info.pop(_MEMO, None)


for _name in ("after_flush", "after_commit", "after_rollback"):
    event.listen(Session, _name, _forget)


@event.listens_for(Session, "do_orm_execute")
def _forget_on_write(state) -> None:
    if not state.is_select:
        _forget(state.session)


def category_totals(db: Session, start: date, end: date) -> list[tuple[str, float]]:
    return list(_memo(db, ("category_totals", start, end), lambda: _category_totals(db, start, end)))


def _category_totals(db: Session, start: date, end: date) -> list[tuple[str, float]]:
    return [
        (category, amount)
        for category, amount in db.execute(
            select(LineItem.category, func.sum(LineItem.amount))
            .join(Receipt, LineItem.receipt_id == Receipt.id)
            .where(effective_date >= start, effective_date < end)
            .group_by(LineItem.category)
            .order_by(func.sum(LineItem.amount).desc())
        ).all()
    ]


def month_summary(db: Session, year: int, mon: int) -> dict:
    """Total, per-category split and comparison with the previous month.

    For the current month the comparison is "to date": September 1–28 against
    August 1–28, otherwise a half-finished month always looks cheaper.
    """
    today = date.today()
    start, end = month_bounds(year, mon)
    by_category = category_totals(db, start, end)
    total = sum(amount for _, amount in by_category)

    is_current = (year, mon) == (today.year, today.month)
    prev_year, prev_mon = shift_month(year, mon, -1)
    prev_start, prev_end = month_bounds(prev_year, prev_mon)
    if is_current:
        cutoff = min(today.day, calendar.monthrange(prev_year, prev_mon)[1])
        prev_end = date(prev_year, prev_mon, cutoff) + timedelta(days=1)
    prev_by_category = dict(category_totals(db, prev_start, prev_end))
    prev_total = sum(prev_by_category.values())

    days_counted = today.day if is_current else calendar.monthrange(year, mon)[1]
    delta_pct = round((total / prev_total - 1) * 100) if prev_total else None

    return {
        "total": total,
        "by_category": by_category,
        "prev_by_category": prev_by_category,
        "per_day": total / days_counted,
        "is_current": is_current,
        "today": today,
        "delta_pct": delta_pct,
        "month_genitive": MONTHS_GENITIVE[mon - 1],
        "prev_month_dative": MONTHS_DATIVE[prev_mon - 1],
        "title": f"{MONTHS_NOMINATIVE[mon - 1]} {year}",
    }


def monthly_totals(db: Session, year: int, mon: int, count: int = 6) -> list[dict]:
    """Totals for ``count`` months ending with (year, mon), oldest first."""
    months = _memo(db, ("monthly_totals", year, mon, count), lambda: _monthly_totals(db, year, mon, count))
    return [dict(m) for m in months]


def _monthly_totals(db: Session, year: int, mon: int, count: int) -> list[dict]:
    first_year, first_mon = shift_month(year, mon, -(count - 1))
    start, _ = month_bounds(first_year, first_mon)
    _, end = month_bounds(year, mon)
    month_key = func.strftime("%Y-%m", effective_date)
    rows = db.execute(
        select(month_key, LineItem.category, func.sum(LineItem.amount))
        .join(Receipt, LineItem.receipt_id == Receipt.id)
        .where(effective_date >= start, effective_date < end)
        .group_by(month_key, LineItem.category)
    ).all()
    by_month: dict[str, dict[str, float]] = {}
    for key, category, amount in rows:
        by_month.setdefault(key, {})[category] = amount

    months = []
    for i in range(count):
        y, m = shift_month(first_year, first_mon, i)
        key = f"{y:04d}-{m:02d}"
        cats = by_month.get(key, {})
        top = max(cats.items(), key=lambda c: c[1], default=None)
        months.append({
            "key": key,
            "short": MONTHS_SHORT[m - 1],
            "name": f"{MONTHS_NOMINATIVE[m - 1]} {y}",
            "total": sum(cats.values()),
            "top_category": top[0] if top else None,
            "top_amount": top[1] if top else 0,
        })
    return months


def nice_ticks(max_value: float, count: int = 4) -> list[float]:
    """Round axis ticks from 0 that cover ``max_value``: 0, 5 000, 10 000, 15 000."""
    if max_value <= 0:
        return [0]
    raw_step = max_value / count
    magnitude = 10 ** math.floor(math.log10(raw_step))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw_step)
    ticks = [0.0]
    while ticks[-1] < max_value:
        ticks.append(ticks[-1] + step)
    return ticks


# Before this, a single purchase swings the pace too much to be worth showing.
FORECAST_FROM_DAY = 5


def month_forecast(db: Session, year: int, mon: int, total: float) -> dict | None:
    """End-of-month projection (see category_projections), for the current month only.

    Compared with the average of the previous three months that have any
    spending, rather than just last month, which may have been unusual.
    """
    today = date.today()
    if (year, mon) != (today.year, today.month) or total <= 0:
        return None
    projections = category_projections(db, today)
    if projections is None:
        return None
    days_in_month = calendar.monthrange(year, mon)[1]
    prev_year, prev_mon = shift_month(year, mon, -1)
    history = [m["total"] for m in monthly_totals(db, prev_year, prev_mon, 3) if m["total"] > 0]
    return {
        "projected": sum(projections.values()),
        "average": sum(history) / len(history) if history else None,
        "months_averaged": len(history),
        "last_day": days_in_month,
    }


def top_items(db: Session, start: date, end: date, limit: int = 5) -> list[dict]:
    """The month's most expensive line items."""
    rows = db.execute(
        select(
            LineItem.description,
            LineItem.amount,
            LineItem.category,
            Receipt.id,
            Receipt.store_name,
            Receipt.currency,
            effective_date,
        )
        .join(Receipt, LineItem.receipt_id == Receipt.id)
        .where(effective_date >= start, effective_date < end, LineItem.amount > 0)
        .order_by(LineItem.amount.desc())
        .limit(limit)
    ).all()
    return [
        {
            "description": description,
            "amount": amount,
            "category": category,
            "receipt_id": receipt_id,
            "store_name": store_name,
            "currency": currency,
            "day": day,
        }
        for description, amount, category, receipt_id, store_name, currency, day in rows
    ]


def top_places(db: Session, start: date, end: date, limit: int = 5) -> list[dict]:
    """Stores by money spent. "LIDL" and "Lidl " count as one place."""
    place_key = func.lower(func.trim(Receipt.store_name))
    receipt_totals = (
        select(Receipt.id.label("receipt_id"), func.sum(LineItem.amount).label("amount"))
        .join(LineItem, LineItem.receipt_id == Receipt.id)
        .where(effective_date >= start, effective_date < end, Receipt.store_name.is_not(None))
        .group_by(Receipt.id)
        .subquery()
    )
    rows = db.execute(
        select(
            func.min(func.trim(Receipt.store_name)),
            func.count(),
            func.sum(receipt_totals.c.amount),
        )
        .join(receipt_totals, receipt_totals.c.receipt_id == Receipt.id)
        .group_by(place_key)
        .order_by(func.sum(receipt_totals.c.amount).desc())
        .limit(limit)
    ).all()
    return [{"name": name, "visits": visits, "amount": amount} for name, visits, amount in rows]


# ---------- "usual": what a month normally costs ----------

USUAL_MONTHS = 6
# A category is "well above usual" past both: half as much again, and enough
# money to matter (a 3 € category going to 6 € isn't news).
ABOVE_USUAL_RATIO = 1.5
ABOVE_USUAL_MIN = 30


def usual_months(db: Session, year: int, mon: int) -> list[tuple[int, int]]:
    """Up to USUAL_MONTHS months before (year, mon) that have any spending."""
    prev_year, prev_mon = shift_month(year, mon, -1)
    months = monthly_totals(db, prev_year, prev_mon, USUAL_MONTHS)
    return [(int(m["key"][:4]), int(m["key"][5:])) for m in months if m["total"] > 0]


def usual_bounds(y: int, m: int, year: int, mon: int, today: date | None = None) -> tuple[date, date]:
    """The part of history month (y, m) to compare with (year, mon).

    The whole month for a finished one. For the month in progress, the same
    days so far: on the 13th, the 1st-13th of each earlier month. Rent paid on
    the 1st then counts as usual on the 13th, which a straight 13/31 share of
    the month wouldn't (one big payment isn't spread over the month).
    """
    today = today or date.today()
    start, end = month_bounds(y, m)
    if (year, mon) == (today.year, today.month):
        cutoff = min(today.day, calendar.monthrange(y, m)[1])
        end = date(y, m, cutoff) + timedelta(days=1)
    return start, end


def usual_by_category(db: Session, year: int, mon: int, today: date | None = None) -> dict[str, float]:
    """Average spending per category over usual_months(), to the same day (see usual_bounds)."""
    history = usual_months(db, year, mon)
    usual: dict[str, float] = {}
    for y, m in history:
        for category, amount in category_totals(db, *usual_bounds(y, m, year, mon, today)):
            usual[category] = usual.get(category, 0.0) + amount / len(history)
    return usual


def above_usual(spent: float, usual: float) -> bool:
    return usual > 0 and spent > usual * ABOVE_USUAL_RATIO and spent - usual >= ABOVE_USUAL_MIN


# ---------- where this month will end ----------

# How far this month's pace can stretch or shrink the usual rest of the month:
# one big purchase early on shouldn't double the forecast for weeks.
PACE_MIN, PACE_MAX = 0.5, 2.0
# Below this, a category's usual-so-far is too small to measure a pace against.
PACE_MIN_USUAL = 10


def category_projections(db: Session, today: date | None = None) -> dict[str, float] | None:
    """End-of-month spending per category for the current month.

    Spent so far, plus what the rest of the month usually costs, scaled by how
    this month compares with the usual so far. Rent paid on the 1st then isn't
    stretched over the month: its rest of the month is usually zero. A category
    running at twice the usual is expected to keep that up.

    Without earlier months to go by, a straight line from the pace so far.
    None when it's too early in the month for either.
    """
    today = today or date.today()
    year, mon = today.year, today.month
    start, end = month_bounds(year, mon)
    spent = dict(category_totals(db, start, end))
    history = usual_months(db, year, mon)

    if not history:
        if today.day < FORECAST_FROM_DAY:
            return None
        days_in_month = calendar.monthrange(year, mon)[1]
        return {cat: amount / today.day * days_in_month for cat, amount in spent.items()}

    so_far: dict[str, float] = {}
    whole: dict[str, float] = {}
    for y, m in history:
        for cat, amount in category_totals(db, *usual_bounds(y, m, year, mon, today)):
            so_far[cat] = so_far.get(cat, 0.0) + amount / len(history)
        for cat, amount in category_totals(db, *month_bounds(y, m)):
            whole[cat] = whole.get(cat, 0.0) + amount / len(history)

    projections = {}
    for cat in set(spent) | set(whole):
        amount, usual_so_far = spent.get(cat, 0.0), so_far.get(cat, 0.0)
        rest = max(whole.get(cat, 0.0) - usual_so_far, 0.0)
        pace = 1.0
        if today.day >= FORECAST_FROM_DAY and usual_so_far >= PACE_MIN_USUAL:
            pace = min(max(amount / usual_so_far, PACE_MIN), PACE_MAX)
        projections[cat] = amount + rest * pace
    return projections
