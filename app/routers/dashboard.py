from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ask, budgets, challenges, goals, recurring, review
from app.auth import get_current_user
from app.database import get_db
from app.forecast import predict, upcoming
from app.models import LineItem, Receipt
from app.stats import (
    effective_date,
    month_bounds,
    month_forecast,
    month_nav,
    month_summary,
    monthly_totals,
    nice_ticks,
    parse_month,
    top_items,
    top_places,
    above_usual,
    usual_by_category,
)
from app.templating import templates

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(
    request: Request,
    month: str | None = Query(default=None, description="YYYY-MM"),
    db: Session = Depends(get_db),
):
    year, mon = parse_month(month)
    start, end = month_bounds(year, mon)
    summary = month_summary(db, year, mon)

    detail_rows = db.execute(
        select(
            LineItem.category,
            LineItem.description,
            LineItem.amount,
            LineItem.quantity,
            Receipt.id,
            Receipt.store_name,
            effective_date,
        )
        .join(Receipt, LineItem.receipt_id == Receipt.id)
        .where(effective_date >= start, effective_date < end)
        .order_by(effective_date.desc())
    ).all()

    items_by_category: dict[str, list[dict]] = {}
    for category, description, amount, quantity, receipt_id, store_name, purchase_date in detail_rows:
        items_by_category.setdefault(category, []).append(
            {
                "description": description,
                "amount": amount,
                "quantity": quantity,
                "receipt_id": receipt_id,
                "store_name": store_name,
                "purchase_date": purchase_date,
            }
        )

    # The shopping forecast, budgets and regular payments are about now, not
    # about the month being viewed.
    shopping = upcoming(predict(db)) if summary["is_current"] else None
    budget_alerts = budgets.report(db)["alerts"] if summary["is_current"] else []
    goal_report = goals.report(db) if summary["is_current"] else None
    current_challenges = challenges.all_progress(db)["current"] if summary["is_current"] else []
    payment_reminders = recurring.reminders(recurring.detect(db)) if summary["is_current"] else []

    usual = usual_by_category(db, year, mon)
    unusual = [
        {"category": cat, "amount": amount, "usual": usual[cat]}
        for cat, amount in summary["by_category"]
        if above_usual(amount, usual.get(cat, 0.0))
    ]
    saved_review = review.get(db, year, mon)

    months = monthly_totals(db, year, mon)
    ticks = nice_ticks(max(m["total"] for m in months))
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "month": f"{year:04d}-{mon:02d}",
            "summary": summary,
            "forecast": month_forecast(db, year, mon, summary["total"]),
            "shopping": shopping,
            "budget_alerts": budget_alerts,
            "payment_reminders": payment_reminders,
            "top_items": top_items(db, start, end),
            "top_places": top_places(db, start, end),
            "months": months,
            "ticks": ticks,
            "axis_max": ticks[-1] or 1,
            "items_by_category": items_by_category,
            "nav": month_nav(year, mon),
            "goals": goal_report if goal_report and goal_report["goals"] else None,
            "challenges": current_challenges,
            "usual": usual,
            "unusual": unusual,
            # Over-budget categories are already in the alerts; don't say it twice.
            "unusual_alerts": [
                u for u in unusual if u["category"] not in {b.category for b in budget_alerts}
            ] if summary["is_current"] else [],
            "review": saved_review,
            "review_stale": saved_review is not None and review.is_stale(saved_review, summary["total"]),
        },
    )


# Plain ``def``: the model call blocks, FastAPI runs it in a threadpool.
@router.post("/dashboard/review", response_class=HTMLResponse)
def month_review(
    request: Request,
    month: str | None = Query(default=None, description="YYYY-MM"),
    db: Session = Depends(get_db),
):
    year, mon = parse_month(month)
    result, error = review.get(db, year, mon), None
    try:
        result = review.generate(db, year, mon)
    except ask.AskError as exc:
        error = str(exc)
    return templates.TemplateResponse(
        request,
        "_review.html",
        {
            "month": f"{year:04d}-{mon:02d}",
            "review": result,
            "review_stale": result is not None and review.is_stale(result, review.month_spent(db, year, mon)),
            "review_error": error,
        },
    )
