from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app import challenges
from app.auth import get_current_user
from app.categories import CATEGORIES
from app.database import get_db
from app.routers.receipts import _parse_amount
from app.templating import templates

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.get("/challenges", response_class=HTMLResponse)
def challenges_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(
        request,
        "challenges.html",
        {
            "r": challenges.all_progress(db),
            "suggestions": challenges.suggestions(db),
            "categories": CATEGORIES,
            "products": challenges.product_choices(db),
            "durations": challenges.DURATIONS,
        },
    )


@router.post("/challenges")
def start_challenge(
    target: str = Form(...),  # "category:Кафе/рестораны" or "product:coffee to go"
    days: int = Form(...),
    limit: str = Form(default=""),
    db: Session = Depends(get_db),
):
    kind, _, name = target.partition(":")
    amount = _parse_amount(limit) if limit.strip() else 0.0
    try:
        challenges.start(db, kind, name, days, amount)
    except ValueError:
        raise HTTPException(status_code=400, detail="Bad challenge") from None
    return RedirectResponse(url="/challenges", status_code=303)


@router.post("/challenges/{challenge_id}/delete")
def delete_challenge(challenge_id: int, db: Session = Depends(get_db)):
    challenges.delete(db, challenge_id)
    return RedirectResponse(url="/challenges", status_code=303)
