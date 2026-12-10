"""Saving up: goals with a target and a month to have it by.

The app only sees spending, so what got saved is income minus spending.
Income is entered by hand, as "from this month on" rows, so a raise doesn't
rewrite the months before it.

Savings are one pool: every finished month since the first goal was added
puts income − spending in (a month spent over income takes it out). The pool
fills goals in order of deadline, nearest first, "some day" goals last. A
goal marked as reached takes what it needed out of the pool for good.

The month in progress isn't in the pool yet; it is where the plan meets the
day-to-day: the dashboard says how much can still be spent this month for
every goal to stay on schedule.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Goal, Income
from app.stats import (
    category_totals,
    month_bounds,
    month_forecast,
    monthly_totals,
    shift_month,
)


def month_key(year: int, mon: int) -> str:
    return f"{year:04d}-{mon:02d}"


def months_between(start: str, end: str) -> int:
    """Whole months from ``start`` to ``end`` (YYYY-MM): 2026-10 → 2026-12 is 2."""
    return (int(end[:4]) * 12 + int(end[5:])) - (int(start[:4]) * 12 + int(start[5:]))


# ---------- income ----------

def incomes(db: Session) -> list[Income]:
    return list(db.scalars(select(Income).order_by(Income.month)))


def income_for(rows: list[Income], key: str) -> float | None:
    """The income in effect in month ``key``; before the first row, the first row's."""
    if not rows:
        return None
    amount = rows[0].amount
    for row in rows:
        if row.month <= key:
            amount = row.amount
    return amount


def set_income(db: Session, amount: float, today: date | None = None) -> None:
    """Income from this month on. Earlier months keep what they had."""
    today = today or date.today()
    key = month_key(today.year, today.month)
    row = db.scalar(select(Income).where(Income.month == key))
    if row is None:
        db.add(Income(month=key, amount=amount))
    else:
        row.amount = amount
    db.commit()


# ---------- goals ----------

def add_goal(db: Session, name: str, target: float, deadline: date | None,
             saved_before: float = 0.0, today: date | None = None) -> Goal:
    today = today or date.today()
    goal = Goal(
        name=name.strip(), target=target, deadline=deadline, saved_before=saved_before,
        start_month=month_key(today.year, today.month),
    )
    db.add(goal)
    db.commit()
    return goal


def mark_done(db: Session, goal_id: int) -> None:
    goal = db.get(Goal, goal_id)
    if goal is not None and goal.done_at is None:
        goal.done_at = datetime.now(UTC)
        db.commit()


def delete_goal(db: Session, goal_id: int) -> None:
    goal = db.get(Goal, goal_id)
    if goal is not None:
        db.delete(goal)
        db.commit()


@dataclass
class GoalLine:
    goal: Goal
    have: float  # saved_before + its share of the pool
    months_left: int | None  # this month included; None without a deadline; 0 when overdue

    @property
    def left(self) -> float:
        return max(self.goal.target - self.have, 0.0)

    @property
    def share(self) -> float:
        return min(self.have / self.goal.target, 1.0) if self.goal.target else 1.0

    @property
    def reached(self) -> bool:
        return self.left < 0.01

    @property
    def per_month(self) -> float | None:
        """What to put aside each month, this one included, to make it in time."""
        if self.months_left is None or self.reached:
            return None if self.months_left is None else 0.0
        return self.left / max(self.months_left, 1)


def report(db: Session, today: date | None = None) -> dict:
    today = today or date.today()
    this_month = month_key(today.year, today.month)
    income_rows = incomes(db)
    all_goals = list(db.scalars(select(Goal)))
    active = [g for g in all_goals if g.done_at is None]

    # The pool: income − spending for each finished month since the first goal.
    saved = 0.0
    months_counted = 0
    history: list[dict] = []
    if all_goals and income_rows:
        start = min(g.start_month for g in all_goals)
        y, m = int(start[:4]), int(start[5:])
        # Every finished month since then, in one query.
        finished = months_between(start, this_month)
        spent_by_month = {
            mt["key"]: mt["total"]
            for mt in monthly_totals(db, *shift_month(today.year, today.month, -1), finished)
        } if finished > 0 else {}
        while month_key(y, m) < this_month:
            key = month_key(y, m)
            spent = spent_by_month.get(key, 0.0)
            income = income_for(income_rows, key) or 0.0
            saved += income - spent
            months_counted += 1
            history.append({"key": key, "income": income, "spent": spent, "saved": income - spent})
            y, m = shift_month(y, m, 1)
    used = sum(max(g.target - g.saved_before, 0.0) for g in all_goals if g.done_at is not None)
    pool = saved - used

    # Fill goals from the pool, nearest deadline first.
    order = sorted(active, key=lambda g: (g.deadline is None, g.deadline or date.max, g.id))
    remaining = max(pool, 0.0)
    lines = []
    for goal in order:
        take = min(remaining, max(goal.target - goal.saved_before, 0.0))
        remaining -= take
        months_left = None
        if goal.deadline is not None:
            months_left = max(months_between(this_month, month_key(goal.deadline.year, goal.deadline.month)) + 1, 0)
        lines.append(GoalLine(goal=goal, have=goal.saved_before + take, months_left=months_left))

    income_now = income_for(income_rows, this_month)
    need = sum(line.per_month or 0.0 for line in lines)
    spent_now = sum(amount for _, amount in category_totals(db, *month_bounds(today.year, today.month)))
    forecast = month_forecast(db, today.year, today.month, spent_now)
    projected = forecast["projected"] if forecast else None

    # What a month usually costs, for "can you keep this up".
    usual = [
        mt["total"] for mt in monthly_totals(db, *shift_month(today.year, today.month, -1), 6)
        if mt["total"] > 0
    ]
    usual_spend = sum(usual) / len(usual) if usual else None

    allowance = income_now - need if income_now is not None else None
    return {
        "goals": lines,
        "done": [g for g in all_goals if g.done_at is not None],
        "income": income_now,
        "incomes": income_rows,
        "pool": pool,
        "spare": remaining,  # saved beyond what the goals need
        "months_counted": months_counted,
        "history": history,
        "need": need,
        # Spending per month that leaves enough for every goal with a deadline.
        "allowance": allowance,
        "left_this_month": allowance - spent_now if allowance is not None else None,
        "spent_now": spent_now,
        "projected": projected,
        "usual_spend": usual_spend,
        "on_track": (
            allowance is not None and (projected if projected is not None else usual_spend or 0) <= allowance
        ),
    }
