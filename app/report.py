"""A month's report to read through or send to someone: where the money went,
what grew, what went well, and how the month sits with the savings goals.

All counted from the data, no model call. Payments marked as annual
(insurance, a yearly bill) stay in the total but are set apart, so one big
yearly bill doesn't make an ordinary month look like a bad one. They're
marked by product, so next year's payment is recognised on its own.

A share link opens one month's report read-only, without logging in, until it
expires or is revoked.
"""

import secrets
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import goals
from app.forecast import add_exclusion, exclusions, remove_exclusion
from app.models import LineItem, Receipt, ShareLink
from app.recap import FIXED_CATEGORIES, Period, period
from app.stats import (
    MONTHS_SHORT,
    category_totals,
    effective_date,
    month_bounds,
    shift_month,
)

# Stored alongside the shopping-forecast exclusions, with its own kind.
ANNUAL = "annual"
# A category's change worth a mention: at least this many euros...
MOVER_MIN = 10
# ...and, to count as growing, this much above the month before.
GROWTH_MIN = 0.2
GROWING_MAX = 2
GOOD_MAX = 4
# A product bought this often in a month is a habit worth pricing by the year.
HABIT_MIN_TIMES = 3
HABITS_MAX = 2
# Months in the "what grows" chart, this one included.
TREND_MONTHS = 4
# Purchases offered for marking as annual.
CANDIDATES = 8
SHARE_DAYS = 30


# ---------- annual payments ----------

def annual_products(db: Session) -> set[str]:
    return exclusions(db).get(ANNUAL, set())


def set_annual(db: Session, product: str, annual: bool) -> None:
    if annual:
        add_exclusion(db, ANNUAL, product)
    else:
        remove_exclusion(db, ANNUAL, product)


def _items(db: Session, start: date, end: date) -> list[dict]:
    rows = db.execute(
        select(
            LineItem.description, LineItem.amount, LineItem.category, LineItem.product,
            Receipt.id, Receipt.store_name, effective_date,
        )
        .join(Receipt, LineItem.receipt_id == Receipt.id)
        .where(effective_date >= start, effective_date < end)
    ).all()
    return [
        {"description": d, "amount": a, "category": c, "product": p, "receipt_id": rid, "store": s, "day": day}
        for d, a, c, p, rid, s, day in rows
    ]


# ---------- the report ----------

def month_period(key: str | None, today: date | None = None) -> Period:
    """``YYYY-MM``; without one (or a bad one), the last finished month."""
    return period("month", key, today)


def build(db: Session, p: Period, today: date | None = None) -> dict:
    today = today or date.today()
    end = min(p.end, today + timedelta(days=1))
    in_progress = end < p.end
    days = max((end - p.start).days, 0)
    prev = p.shifted(-1)
    prev_end = min(prev.end, prev.start + timedelta(days=days)) if in_progress else prev.end

    by_cat = dict(category_totals(db, p.start, end))
    total = sum(by_cat.values())
    if not total:
        return {"total": 0, "in_progress": in_progress, "days": days}
    prev_by_cat = dict(category_totals(db, prev.start, prev_end))
    prev_total = sum(prev_by_cat.values())

    marked = annual_products(db)
    items = _items(db, p.start, end)
    annual_items = sorted(
        (it for it in items if it["product"] in marked and it["amount"] > 0), key=lambda it: -it["amount"]
    )
    annual_total = sum(it["amount"] for it in annual_items)
    annual_by_cat: dict[str, float] = {}
    for it in annual_items:
        annual_by_cat[it["category"]] = annual_by_cat.get(it["category"], 0.0) + it["amount"]
    prev_marked = [it for it in _items(db, prev.start, prev_end) if it["product"] in marked]
    prev_annual_by_cat: dict[str, float] = {}
    for it in prev_marked:
        prev_annual_by_cat[it["category"]] = prev_annual_by_cat.get(it["category"], 0.0) + it["amount"]

    regular = total - annual_total
    fixed = sum(by_cat.get(c, 0.0) - annual_by_cat.get(c, 0.0) for c in FIXED_CATEGORIES)

    categories = [
        {"category": c, "amount": a, "prev": prev_by_cat.get(c, 0.0)}
        for c, a in sorted(by_cat.items(), key=lambda kv: -kv[1]) if a > 0
    ]

    # Changes in what's chosen month to month: fixed costs and annual payments sit out.
    def chosen(cats: dict[str, float], annual: dict[str, float]) -> dict[str, float]:
        return {c: a - annual.get(c, 0.0) for c, a in cats.items() if c not in FIXED_CATEGORIES}

    now_chosen = chosen(by_cat, annual_by_cat)
    prev_chosen = chosen(prev_by_cat, prev_annual_by_cat)
    moves = [
        {"category": c, "amount": now_chosen.get(c, 0.0), "prev": prev_chosen.get(c, 0.0),
         "delta": now_chosen.get(c, 0.0) - prev_chosen.get(c, 0.0)}
        for c in set(now_chosen) | set(prev_chosen)
    ]
    growing = sorted(
        (m for m in moves if m["delta"] >= MOVER_MIN and m["amount"] >= m["prev"] * (1 + GROWTH_MIN)),
        key=lambda m: -m["delta"],
    )[:GROWING_MAX]
    good = sorted((m for m in moves if m["delta"] <= -MOVER_MIN), key=lambda m: m["delta"])[:GOOD_MAX]

    # The growing categories over the last few months.
    trend = []
    if growing:
        names = [m["category"] for m in growing]
        for i in range(TREND_MONTHS - 1, -1, -1):
            y, m = shift_month(p.start.year, p.start.month, -i)
            start, stop = month_bounds(y, m)
            if i == 0:
                stop = end
            cats = dict(category_totals(db, start, stop))
            trend.append({"short": MONTHS_SHORT[m - 1], "values": [cats.get(n, 0.0) for n in names]})
    trend_max = max((v for t in trend for v in t["values"]), default=0.0)

    # Habits: a product bought again and again, priced by the year.
    per_product: dict[str, list[float]] = {}
    for it in items:
        if it["product"] and it["amount"] > 0 and it["category"] not in FIXED_CATEGORIES and it["product"] not in marked:
            per_product.setdefault(it["product"], []).append(it["amount"])
    habits = sorted(
        ({"product": prod, "times": len(a), "amount": sum(a)} for prod, a in per_product.items()
         if len(a) >= HABIT_MIN_TIMES),
        key=lambda h: -h["amount"],
    )[:HABITS_MAX]

    # Mark-as-annual candidates: the month's biggest purchases that have a product.
    candidates = sorted(
        (it for it in items if it["product"] and it["amount"] > 0), key=lambda it: -it["amount"]
    )[:CANDIDATES]

    plan = goals.report(db, today)
    goal = None
    if plan["goals"] and plan["allowance"] is not None:
        goal = {
            "names": [line.goal.name for line in plan["goals"]],
            "need": plan["need"],
            "income": plan["income"],
            "allowance": plan["allowance"],
            "over": regular - plan["allowance"],
        }

    return {
        "total": total,
        "prev_total": prev_total,
        "prev_title": prev.title,
        "delta_pct": round((total / prev_total - 1) * 100) if prev_total else None,
        "in_progress": in_progress,
        "days": days,
        "annual": annual_items,
        "annual_total": annual_total,
        "annual_per_month": annual_total / 12,
        "regular": regular,
        "fixed": fixed,
        "everyday": regular - fixed,
        "categories": categories,
        "bar_max": max(max(c["amount"], c["prev"]) for c in categories),
        "growing": growing,
        "trend": trend,
        "trend_max": trend_max,
        "good": good,
        "habits": habits,
        "candidates": candidates,
        "marked": marked,
        "goal": goal,
    }


# ---------- share links ----------

def create_link(db: Session, month: str, now: datetime | None = None) -> ShareLink:
    now = now or datetime.now(UTC).replace(tzinfo=None)
    link = ShareLink(
        token=secrets.token_urlsafe(18), month=month,
        created_at=now, expires_at=now + timedelta(days=SHARE_DAYS),
    )
    db.add(link)
    db.commit()
    return link


def links(db: Session, month: str, now: datetime | None = None) -> list[ShareLink]:
    now = now or datetime.now(UTC).replace(tzinfo=None)
    return list(db.scalars(
        select(ShareLink).where(ShareLink.month == month, ShareLink.expires_at > now)
        .order_by(ShareLink.created_at.desc())
    ))


def revoke(db: Session, link_id: int) -> None:
    link = db.get(ShareLink, link_id)
    if link is not None:
        db.delete(link)
        db.commit()


def find(db: Session, token: str, now: datetime | None = None) -> ShareLink | None:
    """The live link with this token, or None."""
    now = now or datetime.now(UTC).replace(tzinfo=None)
    link = db.scalar(select(ShareLink).where(ShareLink.token == token))
    if link is None or link.expires_at <= now:
        return None
    return link
