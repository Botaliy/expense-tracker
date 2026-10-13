"""Recap of a month, quarter or year: the period's records, Wrapped-style.

All counted from the data, no model call. A period still in progress is
recapped up to today, and compared with the same number of days at the
start of the previous period, so 13 days of October meet 13 of September.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.challenges import progress
from app.models import Challenge, Goal, LineItem, Receipt
from app.stats import MONTHS_NOMINATIVE, category_totals, effective_date, shift_month, top_items

KINDS = ("month", "quarter", "year")
WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
WEEKDAYS_SHORT = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
# Rent and phone bills land on fixed days and would win every "biggest" card;
# the records are about choices, so these sit them out (the total keeps them).
FIXED_CATEGORIES = ("Жильё/коммуналка", "Связь/интернет")
# A category's change worth a card: at least this many euros either way.
MOVER_MIN = 10


@dataclass
class Period:
    kind: str
    key: str  # 2026-10, 2026-Q3, 2026
    start: date
    end: date  # exclusive

    @property
    def title(self) -> str:
        if self.kind == "month":
            return f"{MONTHS_NOMINATIVE[self.start.month - 1]} {self.start.year}"
        if self.kind == "quarter":
            last = MONTHS_NOMINATIVE[self.start.month + 1].lower()
            return f"{MONTHS_NOMINATIVE[self.start.month - 1]} — {last} {self.start.year}"
        return str(self.start.year)

    def shifted(self, delta: int) -> "Period":
        if self.kind == "year":
            return period("year", str(self.start.year + delta))
        step = 3 if self.kind == "quarter" else 1
        y, m = shift_month(self.start.year, self.start.month, step * delta)
        return period(self.kind, f"{y:04d}-Q{(m - 1) // 3 + 1}" if self.kind == "quarter" else f"{y:04d}-{m:02d}")


def period(kind: str, key: str | None = None, today: date | None = None) -> Period:
    """Parse ``key`` for ``kind``. Without one (or with a bad one): the last
    finished month or quarter, the year so far."""
    today = today or date.today()
    kind = kind if kind in KINDS else "month"
    try:
        if kind == "month":
            y, m = (int(part) for part in (key or "").split("-"))
            start = date(y, m, 1)
            ny, nm = shift_month(y, m, 1)
            return Period(kind, f"{y:04d}-{m:02d}", start, date(ny, nm, 1))
        if kind == "quarter":
            y, q = (key or "").split("-Q")
            y, q = int(y), int(q)
            if not 1 <= q <= 4:
                raise ValueError
            start = date(y, 3 * q - 2, 1)
            ny, nm = shift_month(y, 3 * q - 2, 3)
            return Period(kind, f"{y:04d}-Q{q}", start, date(ny, nm, 1))
        y = int(key or "")
        return Period(kind, str(y), date(y, 1, 1), date(y + 1, 1, 1))
    except (ValueError, TypeError):
        return current(kind, today) if kind == "year" else current(kind, today).shifted(-1)


def current(kind: str, today: date | None = None) -> Period:
    today = today or date.today()
    if kind == "year":
        return period("year", str(today.year), today)
    if kind == "quarter":
        return period("quarter", f"{today.year}-Q{(today.month - 1) // 3 + 1}", today)
    return period("month", f"{today.year:04d}-{today.month:02d}", today)


def _spending(start: date, end: date):
    return (
        select()
        .select_from(LineItem)
        .join(Receipt, LineItem.receipt_id == Receipt.id)
        .where(effective_date >= start, effective_date < end)
    )


def recap(db: Session, p: Period, today: date | None = None) -> dict:
    today = today or date.today()
    end = min(p.end, today + timedelta(days=1))
    in_progress = end < p.end
    days = max((end - p.start).days, 0)

    prev = p.shifted(-1)
    prev_end = min(prev.end, prev.start + timedelta(days=days)) if in_progress else prev.end

    by_cat = category_totals(db, p.start, end)
    total = sum(amount for _, amount in by_cat)
    prev_by_cat = dict(category_totals(db, prev.start, prev_end))
    prev_total = sum(prev_by_cat.values())
    if not total:
        return {"total": 0, "in_progress": in_progress, "days": days}

    receipts, stores = db.execute(
        _spending(p.start, end).with_only_columns(
            func.count(func.distinct(Receipt.id)),
            func.count(func.distinct(func.lower(func.trim(Receipt.store_name)))),
        )
    ).one()

    # Place of the period: most visits, then most money.
    place_rows = db.execute(
        _spending(p.start, end)
        .where(Receipt.store_name.is_not(None))
        .with_only_columns(
            func.min(func.trim(Receipt.store_name)),
            func.count(func.distinct(Receipt.id)),
            func.sum(LineItem.amount),
        )
        .group_by(func.lower(func.trim(Receipt.store_name)))
        .order_by(func.count(func.distinct(Receipt.id)).desc(), func.sum(LineItem.amount).desc())
        .limit(1)
    ).first()
    place = {"name": place_rows[0], "visits": place_rows[1], "amount": place_rows[2]} if place_rows else None

    product_row = db.execute(
        _spending(p.start, end)
        .where(LineItem.product.is_not(None))
        .with_only_columns(LineItem.product, func.count(), func.sum(LineItem.amount))
        .group_by(LineItem.product)
        .order_by(func.count().desc(), func.sum(LineItem.amount).desc())
        .limit(1)
    ).first()
    product = {"name": product_row[0], "times": product_row[1], "amount": product_row[2]} if product_row else None

    per_day: dict[date, float] = {}
    chosen_per_day: dict[date, float] = {}  # without FIXED_CATEGORIES
    for day, category, amount in db.execute(
        _spending(p.start, end)
        .with_only_columns(effective_date, LineItem.category, func.sum(LineItem.amount))
        .group_by(effective_date, LineItem.category)
    ).all():
        per_day[day] = per_day.get(day, 0.0) + amount
        if category not in FIXED_CATEGORIES:
            chosen_per_day[day] = chosen_per_day.get(day, 0.0) + amount
    top_day, top_day_amount = max((chosen_per_day or per_day).items(), key=lambda kv: kv[1])
    top_day_store = db.execute(
        _spending(top_day, top_day + timedelta(days=1))
        .with_only_columns(func.min(func.trim(Receipt.store_name)))
        .where(Receipt.store_name.is_not(None), LineItem.category.not_in(FIXED_CATEGORIES))
        .group_by(Receipt.id)
        .order_by(func.sum(LineItem.amount).desc())
        .limit(1)
    ).scalar()

    # Average per weekday: each weekday's spending over how many of it the period had.
    weekday_sum = [0.0] * 7
    weekday_count = [0] * 7
    streak = best_streak = 0
    best_streak_end = None
    for i in range(days):
        day = p.start + timedelta(days=i)
        weekday_count[day.weekday()] += 1
        weekday_sum[day.weekday()] += chosen_per_day.get(day, 0.0)
        streak = streak + 1 if per_day.get(day, 0.0) <= 0 else 0
        if streak > best_streak:
            best_streak, best_streak_end = streak, day
    weekday_avg = [s / c if c else 0.0 for s, c in zip(weekday_sum, weekday_count)]
    top_weekday = max(range(7), key=lambda d: weekday_avg[d])

    changes = sorted(
        ((cat, amount - prev_by_cat.get(cat, 0.0)) for cat, amount in
         {**{c: 0.0 for c in prev_by_cat}, **dict(by_cat)}.items() if cat not in FIXED_CATEGORIES),
        key=lambda kv: kv[1],
    )
    grew = changes[-1] if changes and changes[-1][1] >= MOVER_MIN else None
    shrank = changes[0] if changes and changes[0][1] <= -MOVER_MIN else None

    biggest = [it for it in top_items(db, p.start, end, limit=20) if it["category"] not in FIXED_CATEGORIES]
    chosen = [(cat, amount) for cat, amount in by_cat if cat not in FIXED_CATEGORIES and amount > 0]

    period_start_dt = datetime.combine(p.start, time())
    period_end_dt = datetime.combine(end, time())
    challenges = db.scalars(
        select(Challenge).where(Challenge.end >= p.start, Challenge.end < end)
    ).all()
    won = [c for c in challenges if progress(db, c, today).state == "won"]
    goals_done = db.scalars(
        select(Goal).where(Goal.done_at >= period_start_dt, Goal.done_at < period_end_dt)
    ).all()

    return {
        "total": total,
        "prev_total": prev_total,
        "prev_title": prev.title,
        "delta_pct": round((total / prev_total - 1) * 100) if prev_total else None,
        "in_progress": in_progress,
        "days": days,
        "per_day": total / days if days else total,
        "receipts": receipts,
        "stores": stores,
        "categories": by_cat,
        "top_category": chosen[0] if chosen else by_cat[0],
        "place": place,
        "product": product,
        "top_day": {"day": top_day, "amount": top_day_amount, "store": top_day_store},
        "biggest": biggest[0] if biggest else None,
        "weekday": {
            "name": WEEKDAYS[top_weekday],
            "avg": weekday_avg[top_weekday],
            "overall": sum(chosen_per_day.values()) / days if days else 0,
            "bars": [{"short": WEEKDAYS_SHORT[d], "avg": weekday_avg[d]} for d in range(7)],
        },
        "streak": {"days": best_streak, "end": best_streak_end},
        "grew": grew,
        "shrank": shrank,
        "won": won,
        "goals_done": goals_done,
        "days_in_period": (p.end - p.start).days,
    }


def nav(p: Period, today: date | None = None) -> dict:
    """Keys for ‹ ›; no "next" past the period that holds today."""
    today = today or date.today()
    nxt = p.shifted(1)
    return {"prev": p.shifted(-1).key, "next": nxt.key if nxt.start <= today else None}
