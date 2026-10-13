from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app import goals
from app.auth import get_current_user
from app.database import get_db
from app.routers.receipts import _parse_amount
from app.templating import templates

router = APIRouter(dependencies=[Depends(get_current_user)])


def _amount(value: str, required: bool = True) -> float:
    if not value.strip():
        if required:
            raise HTTPException(status_code=400, detail="Amount required")
        return 0.0
    amount = _parse_amount(value)
    if amount is None or amount < 0:
        raise HTTPException(status_code=400, detail="Bad amount")
    return amount


@router.get("/goals", response_class=HTMLResponse)
def goals_page(request: Request, db: Session = Depends(get_db)):
    today = date.today()
    return templates.TemplateResponse(
        request, "goals.html", {"r": goals.report(db, today), "this_month": f"{today:%Y-%m}"}
    )


@router.post("/goals/income")
def save_income(amount: str = Form(...), db: Session = Depends(get_db)):
    goals.set_income(db, _amount(amount))
    return RedirectResponse(url="/goals", status_code=303)


@router.post("/goals")
def add_goal(
    name: str = Form(...),
    target: str = Form(...),
    deadline: str = Form(default=""),  # YYYY-MM from <input type="month">
    saved_before: str = Form(default=""),
    db: Session = Depends(get_db),
):
    if not name.strip():
        raise HTTPException(status_code=400, detail="Name required")
    by = None
    if deadline.strip():
        try:
            year, mon = (int(part) for part in deadline.split("-"))
            by = date(year, mon, 1)
        except ValueError:
            raise HTTPException(status_code=400, detail="Bad deadline") from None
    goals.add_goal(db, name, _amount(target), by, _amount(saved_before, required=False))
    return RedirectResponse(url="/goals", status_code=303)


@router.post("/goals/{goal_id}/done")
def goal_done(goal_id: int, db: Session = Depends(get_db)):
    goals.mark_done(db, goal_id)
    return RedirectResponse(url="/goals", status_code=303)


@router.post("/goals/{goal_id}/delete")
def goal_delete(goal_id: int, db: Session = Depends(get_db)):
    goals.delete_goal(db, goal_id)
    return RedirectResponse(url="/goals", status_code=303)
