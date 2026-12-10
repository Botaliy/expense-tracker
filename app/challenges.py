"""Challenges: a week (or two, or a month) without cafés, or with ≤ 30 € on them.

A challenge covers one category or one product (line_items.product) and is
checked against receipts as they come in: nothing to tick off by hand. It is
lost the moment spending in it goes over the limit (with a limit of 0, at
the first purchase) and won when its last day passes without that.

"Usual" is what the same thing cost over the USUAL_DAYS before the
challenge, scaled to its length: what the challenge saves is usual − spent.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.categories import CATEGORIES
from app.models import Challenge, LineItem, Receipt
from app.stats import effective_date

DURATIONS = (7, 14, 30)
USUAL_DAYS = 90
# Categories where going without for a while is a choice, not a hardship.
OPTIONAL_CATEGORIES = ("Кафе/рестораны", "Алкоголь/табак", "Развлечения", "Одежда", "Техника", "Красота")
# A product worth suggesting: bought this often over the last 30 days...
SUGGEST_MIN_TIMES = 4
# ...or a category/product costing at least this much a week.
SUGGEST_MIN_WEEKLY = 10


def _scope(kind: str, target: str):
    """``category``, ``product``, or ``store`` (app.whatif only; "Lidl" and "LIDL " are one)."""
    if kind == "store":
        return func.lower(func.trim(Receipt.store_name)) == target.strip().lower()
    return LineItem.category == target if kind == "category" else LineItem.product == target


def purchases(db: Session, kind: str, target: str, start: date, end: date) -> list[dict]:
    """Line items for the scope from ``start`` to ``end`` inclusive, oldest first."""
    rows = db.execute(
        select(effective_date, LineItem.description, LineItem.amount, Receipt.store_name, Receipt.id)
        .join(Receipt, LineItem.receipt_id == Receipt.id)
        .where(_scope(kind, target), effective_date >= start, effective_date <= end)
        .order_by(effective_date, Receipt.id, LineItem.id)
    ).all()
    return [
        {"day": day, "description": description, "amount": amount, "store_name": store, "receipt_id": rid}
        for day, description, amount, store, rid in rows
    ]


def usual(db: Session, kind: str, target: str, days: int, before: date) -> dict:
    """What ``days`` of this usually cost, judged by the USUAL_DAYS before ``before``."""
    start = before - timedelta(days=USUAL_DAYS)
    count, amount = db.execute(
        select(func.count(), func.coalesce(func.sum(LineItem.amount), 0.0))
        .join(Receipt, LineItem.receipt_id == Receipt.id)
        .where(_scope(kind, target), effective_date >= start, effective_date < before)
    ).one()
    return {"amount": amount / USUAL_DAYS * days, "times": count / USUAL_DAYS * days}


@dataclass
class Progress:
    challenge: Challenge
    today: date
    spent: float
    usual: float
    days: list[dict] = field(default_factory=list)  # one per day: date, spent, state
    breaker: dict | None = None  # the purchase that went over the limit

    @property
    def length(self) -> int:
        return (self.challenge.end - self.challenge.start).days + 1

    @property
    def state(self) -> str:
        """``lost``, ``won``, ``active`` or ``upcoming``."""
        if self.breaker is not None:
            return "lost"
        if self.today > self.challenge.end:
            return "won"
        return "active" if self.today >= self.challenge.start else "upcoming"

    @property
    def day_number(self) -> int:
        return min(max((self.today - self.challenge.start).days + 1, 0), self.length)

    @property
    def saved(self) -> float:
        """Against the usual for the days gone by so far."""
        share = self.day_number / self.length if self.length else 1
        return self.usual * share - self.spent

    @property
    def left(self) -> float:
        return self.challenge.limit - self.spent


def progress(db: Session, challenge: Challenge, today: date | None = None) -> Progress:
    today = today or date.today()
    items = purchases(db, challenge.kind, challenge.target, challenge.start, challenge.end)
    by_day: dict[date, float] = {}
    running, breaker = 0.0, None
    for item in items:
        by_day[item["day"]] = by_day.get(item["day"], 0.0) + item["amount"]
        running += item["amount"]
        if breaker is None and running > challenge.limit + 0.005:
            breaker = item
    days = []
    for i in range((challenge.end - challenge.start).days + 1):
        day = challenge.start + timedelta(days=i)
        spent = by_day.get(day, 0.0)
        if day > today:
            state = "future"
        elif breaker is not None and day == breaker["day"]:
            state = "broken"
        elif spent > 0:
            state = "spent"
        else:
            state = "clean"
        days.append({"day": day, "spent": spent, "state": state})
    length = len(days)
    return Progress(
        challenge=challenge,
        today=today,
        spent=running,
        usual=usual(db, challenge.kind, challenge.target, length, challenge.start)["amount"],
        days=days,
        breaker=breaker,
    )


def start(db: Session, kind: str, target: str, days: int, limit: float = 0.0,
          today: date | None = None) -> Challenge:
    if kind not in ("category", "product") or days not in DURATIONS or limit < 0:
        raise ValueError("bad challenge")
    if kind == "category" and target not in CATEGORIES:
        raise ValueError("unknown category")
    today = today or date.today()
    challenge = Challenge(kind=kind, target=target, limit=limit, start=today, end=today + timedelta(days=days - 1))
    db.add(challenge)
    db.commit()
    return challenge


def delete(db: Session, challenge_id: int) -> None:
    challenge = db.get(Challenge, challenge_id)
    if challenge is not None:
        db.delete(challenge)
        db.commit()


def current_progress(db: Session, today: date | None = None) -> list[Progress]:
    """Progress of challenges not over yet, as all_progress()["current"], without the finished ones."""
    today = today or date.today()
    rows = db.scalars(
        select(Challenge)
        .where(Challenge.end >= today)
        .order_by(Challenge.start.desc(), Challenge.id.desc())
    ).all()
    return [progress(db, c, today) for c in rows]


def all_progress(db: Session, today: date | None = None) -> dict:
    today = today or date.today()
    rows = db.scalars(select(Challenge).order_by(Challenge.start.desc(), Challenge.id.desc())).all()
    items = [progress(db, c, today) for c in rows]
    # A lost challenge stays in view until its last day, showing what broke it.
    current = [p for p in items if today <= p.challenge.end]
    finished = [p for p in items if today > p.challenge.end]
    return {
        "current": current,
        "finished": finished,
        "won": sum(1 for p in finished if p.state == "won"),
        "saved": sum(max(p.saved, 0.0) for p in finished if p.state == "won"),
    }


def suggestions(db: Session, today: date | None = None, limit: int = 3, skip_busy: bool = True) -> list[dict]:
    """Things worth a week off: frequent buys and optional categories, costliest first.

    Ones with a challenge running are left out, unless ``skip_busy`` is off.
    """
    today = today or date.today()
    busy = (
        {(c.kind, c.target) for c in db.scalars(select(Challenge).where(Challenge.end >= today))}
        if skip_busy else set()
    )
    since = today - timedelta(days=30)

    candidates = []
    rows = db.execute(
        select(LineItem.product, func.count(), func.sum(LineItem.amount))
        .join(Receipt, LineItem.receipt_id == Receipt.id)
        .where(LineItem.product.is_not(None), LineItem.category.in_(OPTIONAL_CATEGORIES),
               effective_date >= since, effective_date <= today)
        .group_by(LineItem.product)
    ).all()
    for product, count, amount in rows:
        if count >= SUGGEST_MIN_TIMES and amount / 30 * 7 >= SUGGEST_MIN_WEEKLY:
            candidates.append({"kind": "product", "target": product, "times": count / 30 * 7, "weekly": amount / 30 * 7})

    rows = db.execute(
        select(LineItem.category, func.count(), func.sum(LineItem.amount))
        .join(Receipt, LineItem.receipt_id == Receipt.id)
        .where(LineItem.category.in_(OPTIONAL_CATEGORIES), effective_date >= since, effective_date <= today)
        .group_by(LineItem.category)
    ).all()
    for category, count, amount in rows:
        if amount / 30 * 7 >= SUGGEST_MIN_WEEKLY:
            candidates.append({"kind": "category", "target": category, "times": count / 30 * 7, "weekly": amount / 30 * 7})

    candidates = [c for c in candidates if (c["kind"], c["target"]) not in busy]
    return sorted(candidates, key=lambda c: -c["weekly"])[:limit]


def product_choices(db: Session, today: date | None = None, limit: int = 40) -> list[str]:
    """Products bought lately, most frequent first, for the "own challenge" form."""
    today = today or date.today()
    rows = db.execute(
        select(LineItem.product)
        .join(Receipt, LineItem.receipt_id == Receipt.id)
        .where(LineItem.product.is_not(None), effective_date >= today - timedelta(days=USUAL_DAYS))
        .group_by(LineItem.product)
        .order_by(func.count().desc(), LineItem.product)
        .limit(limit)
    ).all()
    return [product for (product,) in rows]
