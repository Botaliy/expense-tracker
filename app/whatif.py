"""What if: spend less on one thing, and see what it adds up to.

The baseline is what the category, product or store cost over the last
USUAL_DAYS (see app.challenges.usual), as a month. Cutting it by a share
saves that share every month; with income set (app.goals), the page also
says how much sooner each goal would be reached, putting aside what income
leaves over usual spending, goals filled in turn.
"""

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import challenges, goals
from app.models import LineItem, Receipt
from app.stats import effective_date

# Share cut, in percent → how it reads.
CUTS = {100: "совсем без", 50: "вдвое меньше", 25: "на четверть меньше"}
DAYS_IN_MONTH = 365 / 12
KINDS = ("category", "product", "store")


def baseline(db: Session, kind: str, target: str, today: date | None = None) -> dict:
    """A usual month of it: money and times bought."""
    today = today or date.today()
    usual = challenges.usual(db, kind, target, DAYS_IN_MONTH, today + timedelta(days=1))
    return {"monthly": usual["amount"], "times": usual["times"]}


def months_to(left: float, per_month: float) -> int | None:
    """Whole months to put ``left`` aside at ``per_month``; None if it never gets there."""
    if left <= 0:
        return 0
    if per_month <= 0:
        return None
    return -int(-left // per_month)  # ceiling


def scenario(db: Session, kind: str, target: str, cut: int, today: date | None = None) -> dict:
    today = today or date.today()
    base = baseline(db, kind, target, today)
    saved = base["monthly"] * cut / 100

    effect = []
    report = goals.report(db, today)
    if report["income"] is not None and report["usual_spend"] is not None:
        rate = report["income"] - report["usual_spend"]
        # Goals fill in turn (app.goals), so each waits for the ones before it.
        queued = 0.0
        for line in report["goals"]:
            if line.reached:
                continue
            queued += line.left
            effect.append({
                "name": line.goal.name,
                "now": months_to(queued, rate),
                "then": months_to(queued, rate + saved),
            })
    return {
        "kind": kind,
        "target": target,
        "cut": cut,
        "cut_label": CUTS[cut],
        "base": base,
        "monthly": saved,
        "yearly": saved * 12,
        "five_years": saved * 60,
        "goals": effect,
    }


def ideas(db: Session, today: date | None = None, limit: int = 4) -> list[dict]:
    """Frequent buys and optional categories, with what quitting or halving them saves.

    Picked from the last month (see challenges.suggestions), but priced on the
    same baseline as scenario(), so the figures match when one is opened.
    """
    today = today or date.today()
    found = challenges.suggestions(db, today, limit=limit, skip_busy=False)
    result = []
    for s in found:
        monthly = baseline(db, s["kind"], s["target"], today)["monthly"]
        result.append({"kind": s["kind"], "target": s["target"], "monthly": monthly, "yearly": monthly * 12})
    return sorted(result, key=lambda i: -i["monthly"])


def stores(db: Session, today: date | None = None, limit: int = 20) -> list[str]:
    """Places visited lately, most visits first, for the form."""
    today = today or date.today()
    rows = db.execute(
        select(func.min(func.trim(Receipt.store_name)))
        .join(LineItem, LineItem.receipt_id == Receipt.id)
        .where(Receipt.store_name.is_not(None), effective_date >= today - timedelta(days=challenges.USUAL_DAYS))
        .group_by(func.lower(func.trim(Receipt.store_name)))
        .order_by(func.count(func.distinct(Receipt.id)).desc())
        .limit(limit)
    ).all()
    return [name for (name,) in rows]
